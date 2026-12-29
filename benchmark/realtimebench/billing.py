from __future__ import annotations

import json
import math
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from tempfile import NamedTemporaryFile

from .manifest import document, read
from .routing import MODELS

ATTEMPTS = "attempts.json"
LAUNCHER_USAGE = "launcher-usage.jsonl"
MICRODOLLARS = 1_000_000


@dataclass(frozen=True)
class Attempt:
    attempt: int
    role: str
    model: str
    priority: bool
    started_monotonic_ns: int
    reserved_usd: float
    status: int | None = None
    elapsed_ms: int | None = None
    first_token_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None
    cost_usd: float | None = None
    first_line_ms: int | None = None


def _integer(number: object, minimum: int = 0) -> bool:
    return type(number) is int and minimum <= number <= 2**63 - 1


def _money(amount: object) -> bool:
    return type(amount) in (int, float) and 0 <= amount <= MICRODOLLARS and math.isfinite(amount)


def _validated(row: object, number: int) -> dict[str, object]:
    if isinstance(row, dict):
        row.setdefault("first_line_ms", None)
    if not isinstance(row, dict) or row.keys() != {field.name for field in fields(Attempt)}:
        raise ValueError("Invalid inference record")
    attempt = Attempt(**row)
    if not _integer(attempt.attempt) or attempt.attempt != number or not _integer(attempt.started_monotonic_ns):
        raise ValueError("Invalid attempt sequence")
    if attempt.role not in ("planner", "judge") or attempt.model not in MODELS.values():
        raise ValueError("Unexpected role or model")
    if type(attempt.priority) is not bool:
        raise ValueError("Unexpected service tier")
    if not _money(attempt.reserved_usd) or attempt.reserved_usd <= 0:
        raise ValueError("Invalid reservation")
    if attempt.cost_usd is not None and not _money(attempt.cost_usd):
        raise ValueError("Invalid charge")
    if attempt.status is not None and (not _integer(attempt.status, 100) or attempt.status > 599):
        raise ValueError("Invalid response status")
    counts = (attempt.elapsed_ms, attempt.first_token_ms, attempt.first_line_ms, attempt.prompt_tokens,
              attempt.completion_tokens, attempt.cached_tokens, attempt.reasoning_tokens)
    if any(count is not None and not _integer(count) for count in counts):
        raise ValueError("Invalid inference measurement")
    if (attempt.prompt_tokens is None) != (attempt.completion_tokens is None):
        raise ValueError("Incomplete token totals")
    if attempt.cached_tokens is not None and (attempt.prompt_tokens is None or
                                               attempt.cached_tokens > attempt.prompt_tokens):
        raise ValueError("Invalid cached token count")
    if attempt.reasoning_tokens is not None and (attempt.completion_tokens is None or
                                                  attempt.reasoning_tokens > attempt.completion_tokens):
        raise ValueError("Invalid reasoning token count")

    return asdict(attempt)


def read_attempts(folder: Path) -> list[dict[str, object]]:
    """Read only the validated public fields of an episode's inference attempts."""
    path = folder / ATTEMPTS
    if folder.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Missing or unsafe inference records")

    records = document(read(path))
    if not isinstance(records, list):
        raise ValueError("Invalid inference history")

    return [_validated(row, number) for number, row in enumerate(records, 1)]


def _launcher_line(attempt: Attempt) -> bytes:
    usage: dict[str, object] = {}
    if attempt.prompt_tokens is not None:
        usage.update(prompt_tokens=attempt.prompt_tokens, completion_tokens=attempt.completion_tokens)
    if attempt.cached_tokens is not None:
        usage["prompt_tokens_details"] = {"cached_tokens": attempt.cached_tokens}
    if attempt.reasoning_tokens is not None:
        usage["completion_tokens_details"] = {"reasoning_tokens": attempt.reasoning_tokens}
    if attempt.cost_usd is not None:
        usage["cost"] = attempt.cost_usd

    return json.dumps({"model": attempt.model, "usage": usage}, allow_nan=False).encode() + b"\n"


def checked_usage(folder: Path) -> bytes:
    """Require exact agreement between the launcher's input and the retained wire attempts."""
    attempts = read_attempts(folder)
    usage = read(folder / LAUNCHER_USAGE)
    if usage != b"".join(_launcher_line(Attempt(**row)) for row in attempts):
        raise ValueError("Launcher usage differs from the recorded attempts")

    return usage


def _write_once(path: Path, content: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, mode="wb", delete_on_close=False) as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())
        output.close()
        os.link(output.name, path)


def save_attempts(folder: Path, attempts: list[Attempt]) -> None:
    """Save private receipts and the launcher's restricted projection after the episode."""
    if folder.is_symlink():
        raise ValueError("Unsafe inference directory")

    records = [_validated(asdict(attempt), number) for number, attempt in enumerate(attempts, 1)]
    _write_once(folder / ATTEMPTS, json.dumps(records, allow_nan=False).encode())
    _write_once(folder / LAUNCHER_USAGE, b"".join(map(_launcher_line, attempts)))


def flush_attempts(folder: Path, snapshot: Callable[[], list[Attempt]], wait: Callable[[], object]) -> None:
    """Preserve every outstanding reservation even if waiting for receipts is interrupted."""
    try:
        wait()
    finally:
        save_attempts(folder, snapshot())
