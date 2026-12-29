from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from benchmark.realtimebench.budget import fingerprint
from benchmark.realtimebench.routing import FLASH, SOL, SONNET
from benchmark.realtimebench.tariffs import COMPLETIONS, Quote, authorize
from runtime import messageparts, model_options
from tests.benchmarks.test_meter import Vendor

HEADERS = {"Authorization": "Bearer fake"}
PICTURE = {"type": "image_url", "image_url": {"url": "picture"}}
TEXT = {"type": "text", "text": "instructions"}
LONG_LIVED = {"type": "ephemeral", "ttl": "1h"}
BREAKPOINT = {"mode": "explicit", "ttl": "12h"}


def _authorize(body: dict[str, object]) -> tuple[httpx.Request, Quote]:
    request = httpx.Request("POST", COMPLETIONS, headers=HEADERS, json=body)
    return authorize(request, fingerprint("fake"))


@pytest.mark.parametrize(("model", "reserved"), [(FLASH, 319_488), (SOL, 5_311_440), (SONNET, 2_540_960)])
def test_planner_cache_markers_preserve_the_default_tariff(model: str, reserved: int) -> None:
    standing = "standing instructions" if model_options.caches_system("openrouter", model) else ""
    content = messageparts.with_standing(standing, 'literal {"ttl":"1h"}')
    messages = [{"role": "system", "content": "instructions"}, {"role": "user", "content": content}]
    request = model_options.ChatRequest("openrouter", model, messageparts.with_picture(messages, "picture"),
                                        0.0, 4096, False, False)
    body = model_options.chat_body(request)

    outgoing, quote = _authorize(body)

    assert quote.microdollars == reserved
    assert json.loads(outgoing.content)["messages"] == body["messages"]
    if model == SOL:
        assert json.loads(outgoing.content)["prompt_cache_options"] == {"mode": "explicit"}


@pytest.mark.parametrize("options", [
    {"prompt_cache_options": BREAKPOINT},
    {"prompt_cache_options": {"mode": "implicit"}},
    {"reasoning": {"effort": "low", "extra": [{"ttl": "12h"}]}},
    {"usage": {"include": True, "prompt_cache_options": BREAKPOINT}},
    {"response_format": {"type": "json_object", "ttl": "1h"}},
    {"temperature": {"ttl": "1h"}},
])
def test_no_request_option_can_override_the_cache_lifetime(options: dict[str, object]) -> None:
    messages = [{"role": "user", "content": [PICTURE]}]
    body = {"model": SOL, "messages": messages, "stream": True, "max_tokens": 4096}

    with pytest.raises(ValueError):
        _authorize(body | options)


@pytest.mark.parametrize("part", [
    TEXT | {"cache_control": LONG_LIVED},
    TEXT | {"cache_control": {"type": "ephemeral", "ttl": None}},
    TEXT | {"prompt_cache_breakpoint": BREAKPOINT},
    TEXT | {"prompt_cache_options": BREAKPOINT},
    TEXT | {"text": [{"cache_control": LONG_LIVED}]},
    PICTURE | {"cache_control": LONG_LIVED},
    PICTURE | {"image_url": {"url": "picture", "prompt_cache_breakpoint": BREAKPOINT}},
    PICTURE | {"image_url": {"url": {"ttl": "1h"}}},
])
def test_an_image_does_not_hide_later_cache_overrides(part: dict[str, object]) -> None:
    messages = [{"role": "user", "content": [PICTURE, part]}]
    body = {"model": SONNET, "messages": messages, "stream": True, "max_tokens": 4096}

    with pytest.raises(ValueError):
        _authorize(body)


def test_retry_messages_after_the_picture_are_also_checked() -> None:
    messages = [{"role": "user", "content": [PICTURE]},
                {"role": "user", "content": "retry", "cache_control": LONG_LIVED}]
    with pytest.raises(ValueError):
        _authorize({"model": SOL, "messages": messages, "stream": True, "max_tokens": 4096})


@pytest.mark.parametrize(("model", "marker"), [
    (FLASH, {"cache_control": {"type": "ephemeral"}}),
    (SONNET, {"cache_control": LONG_LIVED}),
    (SOL, {"prompt_cache_breakpoint": BREAKPOINT}),
])
def test_unsupported_cache_markers_stop_before_debit_or_transfer(tmp_path: Path, model: str,
                                                                 marker: dict[str, object]) -> None:
    vendor = Vendor(tmp_path)
    messages = [{"role": "user", "content": [PICTURE, TEXT | marker]}]
    body = {"model": model, "messages": messages, "stream": True, "max_tokens": 4096}
    with vendor.client as client, pytest.raises(httpx.RequestError):
        client.post(COMPLETIONS, json=body)

    assert vendor.stopped.is_set() and not vendor.requests
    vendor.ledger.reserve(10_000_000)
