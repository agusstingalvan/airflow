from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .export import export, private_archive
from .freeze import LOCK
from .hosted import PASSES, completed
from .integrity import verify_history
from .manifest import TOTAL, episodes, read
from .outcomes import Charges, Outcomes, imported, task_report


@dataclass(frozen=True)
class Pass:
    folder: Path
    starts: list[Path]
    outcomes: Outcomes


def _one_pass(run: Path, identifier: str) -> Pass:
    starts = episodes(run)
    tasks = [path.name[3:] for path in starts if "-try" not in path.name]
    outcomes = imported(run, tasks)
    if identifier != outcomes.identifier:
        raise ValueError("Verdict identifier differs from the reserved pass")

    return Pass(run, starts, outcomes)


def _passes(folder: Path) -> list[Pass]:
    runs = completed(folder)
    if len(runs) != PASSES:
        raise ValueError("Expected exactly three consecutive launcher runs")

    verify_history(folder, runs)

    return [_one_pass(run, identifier) for run, identifier in runs.items()]


def _include(archive: ZipFile, folder: Path, number: int) -> dict[str, object]:
    name = f"pass-{number}.zip"
    with TemporaryDirectory(dir=folder.parent) as temporary:
        output = Path(temporary) / name
        flagged = export(folder, output)
        with output.open("rb") as source:
            digest = file_digest(source, "sha256").hexdigest()
        archive.write(output, name)

    return {"archive": name, "sha256": digest, "review": flagged}


def _report(entry: Pass, totals: Charges) -> dict[str, object]:
    charges = Charges()
    tasks: dict[str, object] = {}
    for task, verdict in entry.outcomes.tasks.items():
        paths = [path for path in entry.starts if path.name[3:].partition("-try")[0] == task]
        tasks[task] = task_report(paths, verdict, charges)

    totals.include(charges)
    return {
        "run_id": entry.outcomes.identifier, "verdicts_sha256": entry.outcomes.digest,
        "source_sha256": entry.outcomes.source_digest,
        "passed": len(entry.outcomes.passed), "invalid": entry.outcomes.invalid, "tasks": tasks, **charges.fields(),
    }


def package(folder: Path, destination: Path) -> None:
    """Assemble all three private evidence archives and independently reported scores."""
    passes = _passes(folder)
    passed = sum(len(entry.outcomes.passed) for entry in passes)
    reliable = set.intersection(*(entry.outcomes.passed for entry in passes))
    invalid = sum(entry.outcomes.invalid for entry in passes)
    totals = Charges()
    runs: list[dict[str, object]] = []
    with private_archive(destination) as archive:
        for number, entry in enumerate(passes, 1):
            runs.append({**_report(entry, totals), **_include(archive, entry.folder, number)})

        report = {
            "runs": runs, "verdict_source": "operator transcription", "passed": passed, "invalid": invalid,
            "episodes": TOTAL * PASSES, "passed_all_three": len(reliable), **totals.fields(),
            "success_rate": None if invalid else passed / (TOTAL * PASSES),
            "pass_cubed": None if invalid else len(reliable) / TOTAL,
            "freeze_sha256": sha256(read(passes[0].starts[0] / "evidence" / LOCK)).hexdigest(),
        }
        archive.writestr("report.json", json.dumps(report, allow_nan=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("archive", type=Path)
    arguments = parser.parse_args()
    package(arguments.folder, arguments.archive)
    print("Private series ready. Review screenshots, verdicts and flagged episodes before sharing.")
