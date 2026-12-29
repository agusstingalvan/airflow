from __future__ import annotations

import argparse
import math
import os
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

import httpx

from runtime import secrets
from runtime.planner import ChatBrain

ENDPOINT = "https://openrouter.ai/api/v1"
LIMIT = 15
RESERVE = 0.50
BINDING = "budget.sha256"


def _amount(value: object) -> float:
    if type(value) not in (int, float) or not 0 <= value <= LIMIT or not math.isfinite(value):
        raise ValueError("Expected a capped OpenRouter key with a limit of USD 15 or less.")

    return float(value)


def remaining(data: object) -> float:
    """Check lifetime usage, including previous runs and interrupted requests."""
    if not isinstance(data, dict) or "limit_reset" not in data or data["limit_reset"] is not None:
        raise ValueError("Use an OpenRouter key with no limit reset.")
    if data.get("is_management_key") is not False or data.get("is_provisioning_key") is not False:
        raise ValueError("Use a regular OpenRouter inference key.")
    if _amount(data.get("byok_usage")) != 0:
        raise ValueError("Use OpenRouter credits only, without external provider keys.")

    limit = _amount(data.get("limit"))
    usage = _amount(data.get("usage"))
    available = _amount(data.get("limit_remaining"))
    if available > limit or usage > limit:
        raise ValueError("Invalid OpenRouter spending limit or usage.")

    return min(available, limit - usage)


def check(client: httpx.Client, key: str) -> float:
    """Query the authenticated key only. Never print the label, response or credential."""
    try:
        response = client.get(f"{ENDPOINT}/key", headers={"Authorization": f"Bearer {key}"},
                              follow_redirects=False, timeout=8)
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise ValueError(f"Could not verify the OpenRouter limit ({type(error).__name__}).") from None

    available = remaining(body.get("data") if isinstance(body, dict) else None)
    print(f"Shared OpenRouter budget remaining: USD {available:.4f}", flush=True)
    if available <= RESERVE:
        raise ValueError("Shared budget reached the USD 0.50 safety reserve.")

    return available


def fingerprint(key: str | None) -> str:
    """Identify the same dedicated credential without copying it to disk."""
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError("Configure the dedicated OpenRouter key in Airflow.")

    return sha256(key.encode()).hexdigest()


def verify_key(folder: Path, key: str | None) -> None:
    """Refuse to start a new pool of funds after a restart or account change."""
    if (folder / BINDING).read_text(encoding="ascii") != fingerprint(key):
        raise ValueError("Use the same dedicated OpenRouter key as during preflight.")


def account(folder: Path, *, prepare: bool = False) -> str:
    """Validate the saved account before capture, the watch prompt or a balance inquiry."""
    if os.getenv("OPENROUTER_API_KEY"):
        raise ValueError("Unset OPENROUTER_API_KEY and use Airflow's saved key.")
    key = secrets.get("OPENROUTER_API_KEY") or ""
    digest = fingerprint(key)
    if not prepare:
        verify_key(folder, key)

    with httpx.Client(trust_env=False) as client:
        check(client, key)
    return digest


def guard(folder: Path, brain: ChatBrain, stop: Callable[[], None]) -> None:
    """Check the actual planner and judge account before the task starts."""
    key = brain.api_key
    if brain.base_url != ENDPOINT or not key:
        raise ValueError("Use the default OpenRouter endpoint and the dedicated key.")
    verify_key(folder, key)
    check(brain.http, key)

    def on_response(response: httpx.Response) -> None:
        if response.status_code == 402:
            stop()

    brain.http.event_hooks["response"].append(on_response)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    try:
        account(parser.parse_args().folder.resolve())
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None
