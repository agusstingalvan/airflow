from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .budget import Campaign
from .manifest import TASK, catalog, episodes, read

PASSES = 3
RUN_NAME = re.compile("[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")
RUN_ID = re.compile("[0-9a-f]{16}")
RUN = re.compile(r"https://(?:www\.)?realtimeagents\.org/arena/run/([0-9a-f]{16})/?#watch=[0-9a-f]{48}")
MARKER_MODE = 0o600


def ceiling(environment: Mapping[str, str] = os.environ) -> int:
    """Reject local diagnostics on the hosted site even when the account is shared."""
    campaign = Campaign.current(environment)
    if campaign.local:
        raise ValueError("Hosted runs require a lifetime-capped key.")

    return campaign.ceiling


def _create(path: Path, content: str) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, MARKER_MODE)
    with os.fdopen(descriptor, "w", encoding="ascii") as output:
        output.write(content)


@dataclass(frozen=True)
class Start:
    folder: Path
    number: int
    identifier: str

    def reserve(self) -> None:
        """Reserve one position in the series before any official launch."""
        if not RUN_ID.fullmatch(self.identifier) or not 1 <= self.number <= PASSES:
            raise ValueError("Invalid pass reservation")
        _create(self.folder / f"pass-{self.number}.id", self.identifier)

    def complete(self) -> None:
        """Close a normally terminated pass only after validating every artifact."""
        from .integrity import verify_history

        runs = _directories(self.folder)
        if len(runs) != self.number or not runs:
            raise ValueError("Missing or unexpected launcher output")

        run = runs[-1]
        previous = completed(self.folder, run)
        if self.identifier != _reservation(self.folder, self.number, run) or self.identifier in previous.values():
            raise ValueError("Unexpected run identity at closure")

        history = verify_history(self.folder, previous)
        _create(self.folder / f"pass-{self.number}.closed", history.seal(run, self.identifier))


def _reservation(folder: Path, number: int, run: Path) -> str:
    identifier = read(folder / f"pass-{number}.id").decode("ascii")
    if not RUN_ID.fullmatch(identifier) or not run.name.endswith("-" + identifier[:6]):
        raise ValueError("Mismatch between reserved run and launcher output")

    return identifier


def _directories(folder: Path) -> list[Path]:
    directory = folder / "runs"
    if folder.is_symlink() or directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise ValueError("Unsafe series directory")
    runs = sorted(path for path in directory.iterdir() if path.is_dir()) if directory.exists() else []
    if len(runs) > PASSES or any(not RUN_NAME.fullmatch(path.name) for path in runs):
        raise ValueError("Unexpected launcher runs")

    return runs


def completed(folder: Path, active: Path | None = None) -> dict[Path, str]:
    """Verify launch order, completion and task membership without reading any scores."""
    runs = _directories(folder)
    if active is not None and (not runs or runs.pop() != active):
        raise ValueError("The episode is outside the active pass.")
    expected = {f"pass-{number}.{suffix}" for number in range(1, len(runs) + 1) for suffix in ("id", "closed")}
    if active is not None:
        expected.add(f"pass-{len(runs) + 1}.id")
    actual = {path.name for suffix in ("id", "closed") for path in folder.glob(f"pass-*.{suffix}")}
    if actual != expected:
        raise ValueError("A pass is open or inconsistent. Preserve all files for review.")

    tasks = set(catalog(folder))
    identifiers: dict[Path, str] = {}
    for number, run in enumerate(runs, 1):
        identifiers[run] = _reservation(folder, number, run)
        closed = read(folder / f"pass-{number}.closed").decode("ascii")
        identifier, _, fingerprint = closed.partition("\n")
        if identifier != identifiers[run] or not re.fullmatch("[0-9a-f]{64}", fingerprint):
            raise ValueError("Missing or invalid closure fingerprint")
        if {path.name[3:] for path in episodes(run) if "-try" not in path.name} != tasks:
            raise ValueError("Episodes differ from the declared task catalog")

    if len(set(identifiers.values())) != len(runs):
        raise ValueError("Duplicate run identifier")

    return identifiers


def next_start(folder: Path, address: str) -> Start:
    """Derive the next phase exclusively from the earlier launches."""
    from .integrity import verify_history

    match = RUN.fullmatch(address)
    if not match:
        raise ValueError("Expected an official Realtime-Bench run URL.")

    previous = completed(folder)
    if len(previous) >= PASSES or match[1] in previous.values():
        raise ValueError("Run repeated or series already complete")
    if previous:
        verify_history(folder, previous)

    return Start(folder, len(previous) + 1, match[1])


def check_assignment(folder: Path, episode: Path, phase: str) -> None:
    """Bind the episode to its active pass before allowing inference."""
    run = episode.parent
    if run.is_symlink() or episode.is_symlink() or not episode.is_dir() or not TASK.fullmatch(episode.name):
        raise ValueError("Unsafe hosted episode folder")
    if episode.name[3:].partition("-try")[0] not in catalog(folder):
        raise ValueError("Unexpected episode identifier")

    previous = completed(folder, run)
    number = len(previous) + 1
    identifier = _reservation(folder, number, run)
    if identifier in previous.values() or phase != f"run{number}":
        raise ValueError("Unexpected hosted spending phase")


def verify_episode(folder: Path) -> dict[str, object]:
    """Check the active hosted pass, recording, funding mode and frozen settings."""
    from .freeze import verify

    ceiling()
    if os.getenv("AIRFLOW_EVIDENCE") != "1":
        raise ValueError("Hosted tasks require recording.")
    check_assignment(folder.resolve(strict=True), Path.cwd(), Campaign.current().phase)

    return verify(folder)
