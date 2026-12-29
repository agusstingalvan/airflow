from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from threading import Event

import httpx
import pytest

from benchmark.realtimebench.billing import ATTEMPTS, Attempt, read_attempts
from benchmark.realtimebench.budget import fingerprint
from benchmark.realtimebench.ledger import LEDGER, Ledger
from benchmark.realtimebench.meter import MAXIMUM_PENDING_JUDGES, Meter
from benchmark.realtimebench.receipts import DRAIN_SECONDS, MAXIMUM_QUEUED_BYTES, MAXIMUM_RECORD_BYTES, Receipt
from benchmark.realtimebench.routing import FLASH, SOL, SONNET
from benchmark.realtimebench.tariffs import COMPLETIONS, ENDPOINT
from runtime.judge.client import ChatEndpoint, chat_completer
from runtime.judge.schema import JudgeError

HEADERS = {"Authorization": "Bearer private"}
POST = {"model": FLASH, "stream": True, "messages": [{"role": "user", "content": "sensitive"}], "max_tokens": 700}
IMAGE = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "private"}}]}]
USAGE = {"cost": 0.00025, "prompt_tokens": 87, "completion_tokens": 9,
         "prompt_tokens_details": {"cached_tokens": 40}, "completion_tokens_details": {"reasoning_tokens": 4}}
FIRST = b'data: {"choices":[{"delta":{"content":"wait"}}]}\n\n'
LAST = b"data: " + json.dumps({"usage": USAGE}).encode() + b"\r\n\r\ndata: [DONE]\n\n"


class Vendor:
    def __init__(self, folder: Path, balance: float = 10) -> None:
        self.requests: list[httpx.Request] = []
        self.stopped = Event()
        self.ledger = Ledger(folder / LEDGER, "diagnostic", fingerprint("private"))
        self.ledger.initialize(balance)
        upstream = httpx.Client(transport=httpx.MockTransport(self.respond))
        self.meter = Meter(upstream, self.ledger, self.stopped.set)
        self.finished = False
        self.interrupted = False
        self.overflow = False
        self.hold = Event()
        self.hold.set()
        self.headers = Event()
        self.headers.set()
        self.transferred = Event()
        self.client = httpx.Client(transport=self.meter, headers=HEADERS)

    def respond(self, request: httpx.Request) -> httpx.Response:
        """Serve the real iteration protocol without network or a live credential."""
        self.requests.append(request)
        if json.loads(request.content)["stream"]:
            return httpx.Response(200, content=self._chunks())
        assert self.headers.wait(1)
        return httpx.Response(200, content=self._judge())

    def _judge(self) -> Iterator[bytes]:
        yield b'{"choices":[{"message":{"content":"private"}}]'
        assert self.hold.wait(1)
        if self.interrupted:
            raise httpx.ReadTimeout("Missing receipt")
        if self.overflow:
            yield b" " * MAXIMUM_RECORD_BYTES
        yield b',"usage":' + json.dumps(USAGE).encode() + b'}'

    def _chunks(self) -> Iterator[bytes]:
        yield FIRST
        assert self.hold.wait(2)
        self.finished = True
        if self.interrupted:
            return
        if self.overflow:
            yield b"x" * (MAXIMUM_QUEUED_BYTES + 1)
        yield LAST[:10]
        yield LAST[10:]
        self.transferred.set()


def test_streaming_is_immediate_and_costs_include_each_retry_and_the_judge(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    with vendor.client as client:
        vendor.hold.clear()
        with client.stream("POST", COMPLETIONS, json=POST) as response:
            chunks = response.iter_bytes()
            assert next(chunks) == FIRST and not vendor.finished
            vendor.hold.set()
            assert b"".join(chunks) == LAST
        client.post(COMPLETIONS, json=POST)
        response = client.post(COMPLETIONS, json=dict(POST, stream=False))
        assert response.json()["choices"][0]["message"]["content"] == "private"

    vendor.meter.save(tmp_path)
    rows = read_attempts(tmp_path)
    assert [row["role"] for row in rows] == ["planner", "planner", "judge"]
    assert rows[0]["first_token_ms"] is not None
    assert [row["cost_usd"] for row in rows] == [USAGE["cost"]] * 3
    assert rows[2]["cached_tokens"] == 40 and rows[2]["reasoning_tokens"] == 4
    assert "private" not in str(rows) and "sensitive" not in str(rows)
    for request in vendor.requests:
        assert int(request.headers["Content-Length"]) == len(request.content)
        assert json.loads(request.content)["provider"]["max_price"]["prompt"] == 0.30


@pytest.mark.parametrize("delay", ["headers", "body", "interruption"])
def test_the_judge_falls_back_before_a_late_charge_is_reconciled(tmp_path: Path, delay: str) -> None:
    vendor = Vendor(tmp_path)
    vendor.interrupted = delay == "interruption"
    gate = vendor.headers if delay == "headers" else vendor.hold
    gate.clear()
    timeout = 0.05
    complete = chat_completer(ChatEndpoint("openrouter", ENDPOINT, FLASH, "private"), vendor.client)

    with vendor.client, pytest.raises(JudgeError, match="ReadTimeout"):
        try:
            complete(IMAGE, 200, timeout)
        finally:
            gate.set()
            vendor.meter.save(tmp_path)

    request, = vendor.requests
    assert request.extensions["timeout"]["read"] == timeout + DRAIN_SECONDS
    assert request.extensions["timeout"]["connect"] == timeout
    row, = read_attempts(tmp_path)
    assert row["status"] == 200 and row["elapsed_ms"] >= 50
    if vendor.interrupted:
        assert row["cost_usd"] is None
        with pytest.raises(ValueError):
            vendor.ledger.reserve(9_999_750)
        return

    assert row["cost_usd"] == USAGE["cost"]
    vendor.ledger.reserve(9_999_750)


def test_late_judges_cannot_queue_unbounded_posts_or_block_a_planner(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    vendor.headers.clear()
    judge = dict(POST, stream=False)

    with vendor.client as client:
        for _ in range(MAXIMUM_PENDING_JUDGES):
            with pytest.raises(httpx.ReadTimeout):
                client.post(COMPLETIONS, json=judge, timeout=0.02)
        with pytest.raises(httpx.PoolTimeout):
            client.post(COMPLETIONS, json=judge, timeout=0.02)
        client.post(COMPLETIONS, json=POST)
        vendor.headers.set()
        vendor.meter.save(tmp_path)

    attempts = read_attempts(tmp_path)
    assert len(attempts) == len(vendor.requests) == MAXIMUM_PENDING_JUDGES + 1
    assert attempts[-1]["role"] == "planner" and not vendor.stopped.is_set()
    assert all(row["cost_usd"] == USAGE["cost"] for row in attempts)


def test_an_oversized_judge_reply_keeps_the_full_reservation(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    vendor.overflow = True
    with vendor.client as client, pytest.raises(httpx.ReadError):
        client.post(COMPLETIONS, json=dict(POST, stream=False))

    vendor.meter.save(tmp_path)
    row, = read_attempts(tmp_path)
    assert row["cost_usd"] is None and row["reserved_usd"] > 0


def test_expired_judge_headers_close_without_waiting_for_the_body() -> None:
    attempt = Attempt(1, "judge", FLASH, False, time.monotonic_ns(), 0.3)
    settled: list[Attempt] = []
    opened = Event()

    def chunks() -> Iterator[bytes]:
        opened.set()
        yield json.dumps({"usage": USAGE}).encode()

    response = httpx.Response(200, content=chunks())
    with pytest.raises(httpx.ReadTimeout):
        Receipt(response, attempt, settled.append).judge_reply(time.monotonic() - 1)

    row, = settled
    assert response.is_closed and not opened.is_set() and row.cost_usd is None


def test_cancelled_replies_hold_the_full_prepaid_amount_and_preserve_streaming(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    vendor.interrupted = True
    with vendor.client as client:
        with client.stream("POST", COMPLETIONS, json=dict(POST, model=SOL, messages=IMAGE)) as reply:
            assert next(reply.iter_bytes()) == FIRST
        with pytest.raises(httpx.RequestError):
            client.post(COMPLETIONS, json=dict(POST, model=SOL, messages=IMAGE))

    vendor.meter.save(tmp_path)
    attempt, = read_attempts(tmp_path)
    assert attempt["cost_usd"] is None and attempt["reserved_usd"] >= 5.25
    assert vendor.stopped.is_set() and len(vendor.requests) == 1


def test_closing_the_action_reader_early_still_collects_terminal_usage(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    with vendor.client as client:
        with client.stream("POST", COMPLETIONS, json=dict(POST, model=SOL, messages=IMAGE)) as reply:
            assert next(reply.iter_bytes()) == FIRST
        vendor.meter.save(tmp_path)
    attempt, = read_attempts(tmp_path)
    assert attempt["cost_usd"] == USAGE["cost"] and vendor.finished
    vendor.ledger.reserve(9_999_750)


def test_provider_latency_ends_while_the_executor_is_still_busy(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    with vendor.client as client, client.stream("POST", COMPLETIONS, json=POST) as response:
        chunks = response.iter_bytes()
        assert next(chunks) == FIRST
        assert vendor.transferred.wait(1)
        vendor.meter.save(tmp_path)
        row, = read_attempts(tmp_path)
        assert row["first_token_ms"] <= row["first_line_ms"] <= row["elapsed_ms"]
        assert row["cost_usd"] == USAGE["cost"]
        assert b"".join(chunks) == LAST


def test_buffer_overflow_stops_delivery_without_releasing_the_reservation(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    vendor.overflow = True
    with vendor.client as client, pytest.raises(httpx.ReadError, match="buffer"):
        client.post(COMPLETIONS, json=POST)
    vendor.meter.save(tmp_path)
    row, = read_attempts(tmp_path)
    assert row["cost_usd"] is None and row["reserved_usd"] > 0


@pytest.mark.parametrize("overrides", [
    {"model": "openai/gpt-6.3-astra"}, {"model": SONNET, "stream": False}, {"model": FLASH.removesuffix(":nitro")},
    {"max_tokens": 0}, {"max_tokens": 4097}, {"max_tokens": True}, {"service_tier": "priority"},
    {"plugins": [{"id": "web"}]}, {"provider": {"sort": "price"}}, {"models": ["other"]},
])
def test_unapproved_requests_never_reach_the_gateway(tmp_path: Path, overrides: dict[str, object]) -> None:
    vendor = Vendor(tmp_path)
    with vendor.client as client, pytest.raises(httpx.RequestError):
        client.post(COMPLETIONS, json=POST | overrides)
    assert not vendor.requests and vendor.stopped.is_set()


def test_changed_keys_and_endpoints_are_blocked_before_inference(tmp_path: Path) -> None:
    for endpoint, key in ((COMPLETIONS, "another"), ("https://example.org", "private")):
        vendor = Vendor(tmp_path)
        with vendor.client as client, pytest.raises(httpx.RequestError):
            client.post(endpoint, headers={"Authorization": f"Bearer {key}"}, json=POST)
        assert not vendor.requests


def test_the_more_expensive_tier_and_recovery_have_their_own_price_caps(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    with vendor.client as client:
        client.post(COMPLETIONS, json=dict(POST, model=SOL, service_tier="priority", provider={"sort": "latency"}))
        client.post(COMPLETIONS, json=dict(POST, model=SONNET, messages=IMAGE))
    providers = [json.loads(request.content)["provider"] for request in vendor.requests]
    assert providers[0]["sort"] == "latency"
    assert [provider["max_price"]["completion"] for provider in providers] == [20, 10]


@pytest.mark.parametrize("invalid", [{"role": "sensitive"}, {"prompt": "private"}, {"cost_usd": float("nan")},
                                     {"model": "hidden"}, {"status": True}])
def test_private_or_invalid_fields_cannot_be_exported(tmp_path: Path, invalid: dict[str, object]) -> None:
    vendor = Vendor(tmp_path)
    with vendor.client as client:
        client.post(COMPLETIONS, json=POST)
    vendor.meter.save(tmp_path)
    row, = read_attempts(tmp_path)
    (tmp_path / ATTEMPTS).write_text(json.dumps([row | invalid]))
    with pytest.raises(ValueError):
        read_attempts(tmp_path)
