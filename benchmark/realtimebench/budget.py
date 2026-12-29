from __future__ import annotations

import argparse
import math
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import httpx

from runtime import secrets
from runtime.planner import ChatBrain

from .ledger import CAMPAIGN_LIMIT, LEDGER, LIMITS, Ledger
from .meter import Meter
from .tariffs import ENDPOINT

LIMIT = 15
RESERVE = 0.50
BINDING = "budget.sha256"
DIAGNOSTIC = "diagnostic"


@dataclass(frozen=True)
class Campaign:
    phase: str = DIAGNOSTIC
    local: bool = False
    ceiling: int = LIMIT

    @classmethod
    def current(cls, environment: Mapping[str, str] = os.environ) -> Campaign:
        """Keep the original shared cap unless the operator explicitly chooses another mode."""
        phase = environment.get("AIRFLOW_BENCH_PHASE", DIAGNOSTIC)
        local = environment.get("AIRFLOW_BENCH_LOCAL_BUDGET", "0")
        ceiling = environment.get("AIRFLOW_BENCH_SERIES_BUDGET", str(LIMIT))
        if phase not in LIMITS or local not in ("0", "1") or ceiling not in (str(LIMIT), str(CAMPAIGN_LIMIT)):
            raise ValueError("Invalid campaign spending configuration")
        if local == "1" and (phase != DIAGNOSTIC or ceiling != str(LIMIT)):
            raise ValueError("Local spending is for diagnostics only")
        return cls(phase, local == "1", int(ceiling))

    def ledger_folder(self, folder: Path) -> Path:
        """Keep local diagnostics tied to a single pool across episode folders and restarts."""
        if not self.local:
            return folder

        root = Path.home() / ".airflow"
        if root.is_symlink():
            raise ValueError("Unsafe local campaign path")
        return root / "realtimebench"

    def guard(self, folder: Path, brain: ChatBrain, stop: Callable[[], None]) -> Meter:
        """Verify the account and wrap the client's HTTP transport before the task starts."""
        key = brain.api_key
        if brain.provider != "openrouter" or brain.base_url != ENDPOINT or not key:
            raise ValueError("Use the default OpenRouter endpoint and the dedicated key.")
        verify_key(folder, key)
        available = check(brain.http, key, self)
        ledger = Ledger(self.ledger_folder(folder) / LEDGER, self.phase, fingerprint(key))
        ledger.initialize(available)

        meter = Meter(brain.http, ledger, stop)
        brain.http = httpx.Client(transport=meter, trust_env=False, timeout=brain.http.timeout)
        return meter


def _amount(value: object) -> float:
    if type(value) not in (int, float) or not 0 <= value <= 2**53 or not math.isfinite(value):
        raise ValueError("Invalid OpenRouter spending amount")

    return float(value)


def remaining(data: object, campaign: Campaign = Campaign()) -> float:
    """Check lifetime usage, including previous runs and interrupted requests."""
    allowed_resets = (None, "daily") if campaign.local else (None,)
    if not isinstance(data, dict) or data.get("limit_reset", "") not in allowed_resets:
        raise ValueError("Use an OpenRouter key with no limit reset.")
    if data.get("is_management_key") is not False or data.get("is_provisioning_key") is not False:
        raise ValueError("Use a regular OpenRouter inference key.")
    if _amount(data.get("byok_usage")) != 0:
        raise ValueError("Use OpenRouter credits only, without external provider keys.")

    limit = _amount(data.get("limit"))
    usage = _amount(data.get("usage"))
    available = _amount(data.get("limit_remaining"))
    if available > limit:
        raise ValueError("Invalid OpenRouter spending limit or usage.")
    if campaign.local:
        return min(available, LIMITS[DIAGNOSTIC])
    if limit > campaign.ceiling or usage > limit:
        raise ValueError("OpenRouter key exceeds the authorized campaign limit")

    return min(available, limit - usage)


def check(client: httpx.Client, key: str, campaign: Campaign = Campaign()) -> float:
    """Query the authenticated key only. Never print the label, response or credential."""
    try:
        response = client.get(f"{ENDPOINT}/key", headers={"Authorization": f"Bearer {key}"},
                              follow_redirects=False, timeout=8)
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise ValueError(f"Could not verify the OpenRouter limit ({type(error).__name__}).") from None

    available = remaining(body.get("data") if isinstance(body, dict) else None, campaign)
    print(f"Provider allowance before local reservations: USD {available:.4f}", flush=True)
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
    binding = folder / BINDING
    if folder.is_symlink() or binding.is_symlink() or binding.read_text(encoding="ascii") != fingerprint(key):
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
        check(client, key, Campaign.current())
    return digest


def guard(folder: Path, brain: ChatBrain, stop: Callable[[], None]) -> Meter:
    """Check the actual planner and judge account before the task starts."""
    return Campaign.current().guard(folder, brain, stop)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    try:
        account(parser.parse_args().folder.resolve())
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None
