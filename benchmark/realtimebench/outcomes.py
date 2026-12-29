from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import file_digest, sha256
from pathlib import Path

from .billing import read_attempts
from .manifest import TOTAL, document, read

VERDICTS = {"passed", "failed", "invalid"}
RUN_ID = re.compile("[0-9a-f]{16}")
TOKEN_COUNTS = ("prompt_tokens", "completion_tokens", "cached_tokens", "reasoning_tokens")
TOTALS = ("attempt_count", "unpriced_attempts", "uncounted_attempts", *TOKEN_COUNTS)


@dataclass(frozen=True)
class Outcomes:
    identifier: str
    tasks: dict[str, str]
    digest: str
    source_digest: str | None

    @property
    def passed(self) -> set[str]:
        """Return the successful tasks named by the independent evaluator."""
        return {task for task, verdict in self.tasks.items() if verdict == "passed"}

    @property
    def invalid(self) -> int:
        """Count episodes awaiting a ruling from the organizers."""
        return sum(verdict == "invalid" for verdict in self.tasks.values())


def _source_digest(run: Path) -> str | None:
    path = run / "verdict-source"
    if path.is_symlink():
        raise ValueError("Unsafe verdict source")
    if not path.exists():
        return None
    if not path.is_file() or not path.stat().st_size:
        raise ValueError("Expected a nonempty verdict source")

    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def imported(run: Path, names: list[str]) -> Outcomes:
    """Match a separate operator-supplied verdict file to every task in this run."""
    raw = read(run / "verdicts.json")
    source = document(raw)
    if not isinstance(source, dict) or set(source) != {"run_id", "episodes"}:
        raise ValueError("Expected a run identifier and its task results")

    identifier, episodes = source["run_id"], source["episodes"]
    if not isinstance(identifier, str) or not RUN_ID.fullmatch(identifier):
        raise ValueError("Invalid verdict run identifier")
    if not run.name.endswith("-" + identifier[:6]):
        raise ValueError("Wrong verdict run identifier")
    if not isinstance(episodes, list) or len(episodes) != TOTAL:
        raise ValueError("Expected exactly 15 external verdicts")

    tasks: dict[str, str] = {}
    for episode in episodes:
        if not isinstance(episode, dict) or set(episode) != {"task", "verdict"}:
            raise ValueError("Unexpected external verdict fields")
        task, verdict = episode["task"], episode["verdict"]
        if task not in names or task in tasks or not isinstance(verdict, str) or verdict not in VERDICTS:
            raise ValueError("Unexpected task or verdict")
        tasks[task] = verdict

    return Outcomes(identifier, tasks, sha256(raw).hexdigest(), _source_digest(run))


@dataclass
class Charges:
    known: Decimal = Decimal(0)
    unsettled: Decimal = Decimal(0)
    totals: Counter[str] = field(default_factory=Counter)

    def fields(self) -> dict[str, float]:
        """Separate provider-reported charges from pending maximum reservations."""
        return {"known_cost_usd": float(self.known), "unsettled_reserved_usd": float(self.unsettled),
                **{key: self.totals[key] for key in TOTALS}}

    def include(self, other: Charges) -> None:
        """Include the charges of all starts, also interrupted attempts."""
        self.known += other.known
        self.unsettled += other.unsettled
        self.totals.update(other.totals)

    def note(self, attempt: dict[str, object]) -> None:
        """Account for every inference attempt, including the judge."""
        self.totals["attempt_count"] += 1
        if not attempt["prompt_tokens"] and not attempt["completion_tokens"]:
            self.totals["uncounted_attempts"] += 1
        for key in TOKEN_COUNTS:
            if isinstance(count := attempt[key], int):
                self.totals[key] += count

        if attempt["cost_usd"] is None:
            self.totals["unpriced_attempts"] += 1
            self.unsettled += Decimal(str(attempt["reserved_usd"]))
        else:
            self.known += Decimal(str(attempt["cost_usd"]))


def task_report(paths: list[Path], verdict: str, aggregate: Charges) -> dict[str, object]:
    """Link each start's sanitized inference history to a single externally graded episode."""
    charges = Charges()
    starts: dict[str, list[dict[str, object]]] = {}
    for path in paths:
        attempts = read_attempts(path)
        for attempt in attempts:
            charges.note(attempt)
        starts[path.name] = attempts

    aggregate.include(charges)
    graded = paths[0].name if len(paths) == 1 and verdict != "invalid" else None
    return {"verdict": verdict, "starts": starts, "graded_start": graded, **charges.fields()}
