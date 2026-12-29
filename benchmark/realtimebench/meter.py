from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Condition

import httpx

from .billing import MICRODOLLARS, Attempt, flush_attempts
from .ledger import Ledger
from .receipts import DRAIN_SECONDS, NANOSECONDS_PER_MILLISECOND, Receipt
from .tariffs import authorize

STOP_STATUSES = (401, 402, 403)


class Meter(httpx.BaseTransport):
    def __init__(self, client: httpx.Client, ledger: Ledger, stop: Callable[[], None]) -> None:
        self._client = client
        self._ledger = ledger
        self._stop = stop
        self._lock = Condition()
        self._attempts: list[Attempt] = []
        self._receipts: dict[int, Receipt] = {}
        self._pending = 0
        self._stopped = False

    def _halt(self) -> None:
        self._stopped = True
        self._stop()

    def _reserve(self, request: httpx.Request) -> tuple[httpx.Request, Attempt, int]:
        if self._stopped:
            raise ValueError("Inference stopped")

        outgoing, quote = authorize(request, self._ledger.fingerprint)
        reservation = self._ledger.reserve(quote.microdollars)
        role = "planner" if quote.streaming else "judge"
        attempt = Attempt(len(self._attempts) + 1, role, quote.model, quote.priority,
                          time.monotonic_ns(), quote.microdollars / MICRODOLLARS)
        self._attempts.append(attempt)
        self._pending += 1
        return outgoing, attempt, reservation

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Reserve each wire attempt, retaining funds if an HTTP request ends without usage."""
        try:
            with self._lock:
                outgoing, attempt, reservation = self._reserve(request)
        except (OSError, ValueError, RecursionError):
            self._halt()
            raise httpx.RequestError("Inference refused by campaign spending policy") from None

        try:
            response = self._client.send(outgoing, stream=True, follow_redirects=False)
        except httpx.HTTPError:
            elapsed = (time.monotonic_ns() - attempt.started_monotonic_ns) // NANOSECONDS_PER_MILLISECOND
            self._finish(reservation, replace(attempt, elapsed_ms=elapsed))
            raise

        if response.status_code in STOP_STATUSES:
            self._halt()

        with self._lock:
            stream = Receipt(response, attempt, partial(self._finish, reservation))
            self._receipts[attempt.attempt] = stream
        headers = response.headers.copy()
        headers.pop("Content-Encoding", None)
        headers.pop("Content-Length", None)
        return httpx.Response(response.status_code, headers=headers, stream=stream)

    def _finish(self, reservation: int, attempt: Attempt) -> None:
        try:
            with self._lock:
                self._attempts[attempt.attempt - 1] = attempt
                self._receipts.pop(attempt.attempt, None)
                self._pending -= 1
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
