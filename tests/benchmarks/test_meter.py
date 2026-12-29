from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from threading import Event

import httpx
import pytest

from benchmark.realtimebench.billing import ATTEMPTS, read_attempts
from benchmark.realtimebench.budget import fingerprint
from benchmark.realtimebench.ledger import LEDGER, Ledger
from benchmark.realtimebench.meter import Meter
from benchmark.realtimebench.receipts import MAXIMUM_QUEUED_BYTES
from benchmark.realtimebench.routing import FLASH, SOL, SONNET
from benchmark.realtimebench.tariffs import COMPLETIONS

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
        self.transferred = Event()
        self.client = httpx.Client(transport=self.meter, headers=HEADERS)

    def respond(self, request: httpx.Request) -> httpx.Response:
        """Serve the real iteration protocol without network or a live credential."""
        self.requests.append(request)
        if json.loads(request.content)["stream"]:
            return httpx.Response(200, content=self._chunks())
        return httpx.Response(200, json={"usage": USAGE, "choices": [{"message": {"content": "private"}}]})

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
        client.post(COMPLETIONS, json=dict(POST, stream=False))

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
