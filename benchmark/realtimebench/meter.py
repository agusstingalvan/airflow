from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import TIMEOUT_MAX, Condition, Thread

import httpx

from .billing import MICRODOLLARS, Attempt, flush_attempts
from .ledger import Ledger
from .receipts import DRAIN_SECONDS, NANOSECONDS_PER_MILLISECOND, Receipt
from .tariffs import authorize

STOP_STATUSES = (401, 402, 403)
MAXIMUM_PENDING_JUDGES = 4


def _collect_judge(send: Callable[[], Receipt], deadline: float, reply: Future[httpx.Response]) -> None:
    try:
        reply.set_result(send().judge_reply(deadline))
    except Exception as error:  # noqa: BLE001 - every worker failure must reach the waiter
        reply.set_exception(error)


def _ask_judge(request: httpx.Request, send: Callable[[], Receipt]) -> httpx.Response:
    timeouts = request.extensions["timeout"]
    decision_deadline = time.monotonic() + timeouts["read"]
    request.extensions["timeout"] = {**timeouts, "read": timeouts["read"] + DRAIN_SECONDS}
    reply: Future[httpx.Response] = Future()
    arguments = (send, decision_deadline + DRAIN_SECONDS, reply)
    Thread(target=_collect_judge, args=arguments, name="airflow-judge-receipt", daemon=True).start()

    try:
        response = reply.result(timeout=max(0, decision_deadline - time.monotonic()))
    except TimeoutError:
        raise httpx.ReadTimeout("Judge decision timed out") from None

    if time.monotonic() > decision_deadline:
        raise httpx.ReadTimeout("Judge decision timed out")

    return response


class Meter(httpx.BaseTransport):
    def __init__(self, client: httpx.Client, ledger: Ledger, stop: Callable[[], None]) -> None:
        self._client = client
        self._ledger = ledger
        self._stop = stop
        self._lock = Condition()
        self._attempts: list[Attempt] = []
        self._receipts: dict[int, Receipt] = {}
        self._pending = 0
        self._pending_judges = 0
        self._stopped = False

    def _halt(self) -> None:
        self._stopped = True
        self._stop()

    def _reserve(self, request: httpx.Request) -> tuple[httpx.Request, Attempt, int]:
        if self._stopped:
            raise ValueError("Inference stopped")

        outgoing, quote = authorize(request, self._ledger.fingerprint)
        if not quote.streaming:
            timeout = outgoing.extensions.get("timeout", {}).get("read")
            if type(timeout) not in (int, float) or not 0 < timeout < TIMEOUT_MAX:
                raise ValueError("A finite judge timeout is required")
            if self._pending_judges >= MAXIMUM_PENDING_JUDGES:
                raise httpx.PoolTimeout("Judge receipt workers busy")

        reservation = self._ledger.reserve(quote.microdollars)
        role = "planner" if quote.streaming else "judge"
        attempt = Attempt(len(self._attempts) + 1, role, quote.model, quote.priority,
                          time.monotonic_ns(), quote.microdollars / MICRODOLLARS)
        self._attempts.append(attempt)
        self._pending += 1
        if role == "judge":
            self._pending_judges += 1
        return outgoing, attempt, reservation

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Reserve each wire attempt, retaining funds if an HTTP request ends without usage."""
        try:
            with self._lock:
                outgoing, attempt, reservation = self._reserve(request)
        except (OSError, ValueError, RecursionError):
            self._halt()
            raise httpx.RequestError("Inference refused by campaign spending policy") from None

        send = partial(self._exchange, outgoing, attempt, reservation)
        if attempt.role == "judge":
            return _ask_judge(outgoing, send)

        return send().planner_reply()

    def _exchange(self, outgoing: httpx.Request, attempt: Attempt, reservation: int) -> Receipt:
        try:
            response = self._client.send(outgoing, stream=True, follow_redirects=False)
        except (httpx.HTTPError, OSError, RuntimeError):
            elapsed = (time.monotonic_ns() - attempt.started_monotonic_ns) // NANOSECONDS_PER_MILLISECOND
            self._finish(reservation, replace(attempt, elapsed_ms=elapsed))
            raise

        if response.status_code in STOP_STATUSES:
            self._halt()

        with self._lock:
            stream = Receipt(response, attempt, partial(self._finish, reservation))
            self._receipts[attempt.attempt] = stream

        return stream

    def _finish(self, reservation: int, attempt: Attempt) -> None:
        try:
            with self._lock:
                self._attempts[attempt.attempt - 1] = attempt
                self._receipts.pop(attempt.attempt, None)
                self._pending -= 1
                if attempt.role == "judge":
                    self._pending_judges -= 1
                self._lock.notify_all()
                if attempt.cost_usd is not None:
                    self._ledger.settle(reservation, attempt.cost_usd)
        except (OSError, ValueError, OverflowError):
            self._halt()
            raise httpx.RequestError("Cannot reconcile campaign spending") from None

    def save(self, folder: Path) -> None:
        """Close admissions and snapshot every attempt, including unfinished ones."""
        with self._lock:
            self._stopped = True
            flush_attempts(folder, self._snapshot, self._wait)

    def _wait(self) -> None:
        self._lock.wait_for(lambda: not self._pending, timeout=DRAIN_SECONDS)

    def _snapshot(self) -> list[Attempt]:
        attempts = self._attempts.copy()
        for number, receipt in self._receipts.items():
            attempts[number - 1] = receipt.attempt
        return attempts

    def close(self) -> None:
        """Release the provider client's connection pool."""
        self._client.close()
