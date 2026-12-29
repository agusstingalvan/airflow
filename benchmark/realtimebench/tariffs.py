from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from hashlib import sha256

import httpx

from .routing import FLASH, MODELS, SOL, SONNET

ENDPOINT = "https://openrouter.ai/api/v1"
COMPLETIONS = ENDPOINT + "/chat/completions"
MAXIMUM_OUTPUT = 4096
FORMAT_TOKENS = 1024
TOKENS_PER_MESSAGE = 128
FIELDS = frozenset({"model", "stream", "max_tokens", "messages", "temperature", "reasoning", "usage",
                    "provider", "service_tier", "response_format", "prompt_cache_options"})


@dataclass(frozen=True)
class Tariff:
    prompt: float
    completion: float
    context: int
    cache_factor: float = 1.0

    def reserve(self, inputs: int, outputs: int) -> int:
        """Convert per-million prices into a conservative microdollar reservation."""
        maximum = self
        if inputs >= LONG_CONTEXT_THRESHOLD:
            maximum = EXTENDED.get(self, self)
        prompt = inputs * Decimal(str(maximum.prompt)) * Decimal(str(maximum.cache_factor))
        cost = prompt + outputs * Decimal(str(maximum.completion))
        return int(cost.to_integral_value(rounding=ROUND_CEILING))


LONG_CONTEXT_THRESHOLD = 272_000
STANDARD = {FLASH: Tariff(0.30, 1.20, 1_048_576), SOL: Tariff(2, 10, 1_050_000, 1.25),
            SONNET: Tariff(2, 10, 1_000_000, 1.25)}
PRIORITY = {SOL: Tariff(4, 20, 1_050_000, 1.25)}
EXTENDED = {STANDARD[SOL]: Tariff(4, 15, 1_050_000, 1.25), PRIORITY[SOL]: Tariff(8, 30, 1_050_000, 1.25)}


@dataclass(frozen=True)
class Quote:
    model: str
    priority: bool
    streaming: bool
    microdollars: int


def _tokens(messages: object, model: str, context: int) -> int:
    if not isinstance(messages, list) or not messages:
        raise ValueError("Missing messages")

    total = FORMAT_TOKENS + len(messages) * TOKENS_PER_MESSAGE
    for message in messages:
        if not isinstance(message, dict) or message.keys() != {"role", "content"}:
            raise ValueError("Invalid message")
        if message["role"] not in ("system", "user", "assistant"):
            raise ValueError("Unknown message role")
        if _has_picture(message["content"], model):
            total = context
        elif total < context:
            total += len(json.dumps(message, ensure_ascii=True))

    return min(total, context)


def _has_picture(content: object, model: str) -> bool:
    if isinstance(content, str):
        return False
    if not isinstance(content, list) or not content:
        raise ValueError("Unknown message format")

    has_picture = False
    for part in content:
        if not isinstance(part, dict) or part.get("type") not in ("text", "image_url"):
            raise ValueError("Unknown message part")
        if part["type"] == "image_url":
            _validate_picture(part)
            has_picture = True
        else:
            _validate_text(part, model)

    return has_picture


def _validate_picture(part: dict[str, object]) -> None:
    image = part.get("image_url")
    if part.keys() != {"type", "image_url"} or not isinstance(image, dict):
        raise ValueError("Unexpected picture options")
    if image.keys() != {"url"} or not isinstance(image["url"], str):
        raise ValueError("Invalid picture source")


def _validate_text(part: dict[str, object], model: str) -> None:
    if not isinstance(part.get("text"), str) or not part.keys() <= {"type", "text", "cache_control"}:
        raise ValueError("Unexpected text options")
    if "cache_control" not in part:
        return

    if model not in (SONNET, SOL) or part["cache_control"] != {"type": "ephemeral"}:
        raise ValueError("Unsupported cache marker")


def _validate_options(body: dict[str, object], model: str) -> None:
    if "prompt_cache_options" in body:
        if model != SOL or body["prompt_cache_options"] != {"mode": "explicit"}:
            raise ValueError("Unsupported cache options")
    if "temperature" in body and type(body["temperature"]) not in (int, float):
        raise ValueError("Invalid temperature")
    if "reasoning" in body and body["reasoning"] not in ({"effort": "low"}, {"enabled": False}):
        raise ValueError("Unsupported reasoning options")
    if "usage" in body and body["usage"] != {"include": True}:
        raise ValueError("Unsupported usage options")
    if "response_format" in body and body["response_format"] != {"type": "json_object"}:
        raise ValueError("Unsupported response options")


def _quote(body: dict[str, object]) -> Quote:
    model, streaming, output = body.get("model"), body.get("stream"), body.get("max_tokens")
    if not isinstance(model, str) or model not in MODELS.values() or type(streaming) is not bool:
        raise ValueError("Unapproved inference route")
    if not streaming and model != FLASH:
        raise ValueError("Unexpected judge model")
    if type(output) is not int or not 0 < output <= MAXIMUM_OUTPUT:
        raise ValueError("Unbounded inference output")
    priority = body.get("service_tier") == "priority"
    tariff = (PRIORITY if priority else STANDARD).get(model)
    if not tariff or ("service_tier" in body and not priority):
        raise ValueError("Unknown model tariff")

    provider = body.get("provider", {})
    if provider not in ({}, {"sort": "latency"}):
        raise ValueError("Unsupported endpoint options")

    _validate_options(body, model)
    inputs = _tokens(body.get("messages"), model, tariff.context)
    cap = {"prompt": tariff.prompt, "completion": tariff.completion, "image": 0, "request": 0}
    body["provider"] = {**provider, "max_price": cap, "data_collection": "deny"}
    return Quote(model, priority, streaming, tariff.reserve(inputs, output))


def authorize(request: httpx.Request, fingerprint: str) -> tuple[httpx.Request, Quote]:
    """Pin credentials, destination, features and price before the provider sees this POST."""
    if request.method != "POST" or str(request.url) != COMPLETIONS:
        raise ValueError("Unexpected inference endpoint")
    scheme, _, key = request.headers.get("Authorization", "").partition(" ")
    if scheme != "Bearer" or sha256(key.encode()).hexdigest() != fingerprint:
        raise ValueError("Unexpected inference key")
    body = json.loads(request.content)
    if not isinstance(body, dict) or not body.keys() <= FIELDS:
        raise ValueError("Unexpected inference options")

    quote = _quote(body)
    headers = {"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"}
    outgoing = httpx.Request("POST", COMPLETIONS, headers=headers, json=body, extensions=request.extensions)
    return outgoing, quote
