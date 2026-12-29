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


def save_attempts(folder: Path, attempts: list[Attempt]) -> None:
    """Write this episode once, without credentials, instructions or response text."""
    if folder.is_symlink():
        raise ValueError("Unsafe inference directory")

    content = json.dumps([asdict(attempt) for attempt in attempts], allow_nan=False)
    with NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8", delete_on_close=False) as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())
        output.close()
        os.link(output.name, folder / ATTEMPTS)


def flush_attempts(folder: Path, snapshot: Callable[[], list[Attempt]], wait: Callable[[], object]) -> None:
    """Preserve every outstanding reservation even if waiting for receipts is interrupted."""
    try:
        wait()
    finally:
        save_attempts(folder, snapshot())
