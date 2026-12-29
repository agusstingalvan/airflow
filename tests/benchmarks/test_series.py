from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

import pytest

from benchmark.realtimebench.billing import Attempt, save_attempts
from benchmark.realtimebench.hosted import Start
from benchmark.realtimebench.manifest import declarations
from benchmark.realtimebench.series import package
from tests.benchmarks.test_evidence import MODEL, PLATFORM, create_pass, sample_freeze

TASKS = [f"task_{number}" for number in range(1, 16)]
ATTEMPT = Attempt(1, "planner", MODEL, False, 1, 1.0, cost_usd=0.2, prompt_tokens=100, completion_tokens=10)


def write_manifest(root: Path) -> None:
    """Supply a public catalog and operator declarations."""
    (root / "tasks.json").write_text(json.dumps(TASKS))
    (root / "platform.json").write_text(json.dumps(PLATFORM))
    frozen = {**sample_freeze(), **declarations(root)}
    (root / "freeze.json").write_text(json.dumps(frozen, indent=2))


def record_pass(root: Path, number: int) -> Path:
    """Pair unique synthetic trajectories with a common preflight and receipts."""
    identifier = str(number) * 16
    run = root / "runs" / f"20261231-12000{number}-{identifier[:6]}"
    create_pass(run)
    frozen = json.dumps(json.loads((root / "freeze.json").read_bytes()), sort_keys=True)
    for episode in run.iterdir():
        (episode / "evidence/freeze.json").write_text(frozen)
        save_attempts(episode, [ATTEMPT, replace(ATTEMPT, attempt=2, role="judge", cost_usd=None)])

    return run


def series(root: Path) -> list[Path]:
    """Produce local observations independently of three sets of externally supplied outcomes."""
    write_manifest(root)
    runs: list[Path] = []
    for number in (1, 2, 3):
        identifier = str(number) * 16
        start = Start(root, number, identifier)
        start.reserve()
        run = record_pass(root, number)
        runs.append(run)
        results = [{"task": task, "verdict": "passed" if task != TASKS[number] else "failed"} for task in TASKS]
        (run / "verdicts.json").write_text(json.dumps({"run_id": identifier, "episodes": results}))
        start.complete()

    return runs


def test_series_uses_external_results_even_when_all_agent_actions_succeeded(tmp_path: Path) -> None:
    series(tmp_path)
    destination = tmp_path / "private.zip"
    package(tmp_path, destination)

    with ZipFile(destination) as archive:
        report = json.loads(archive.read("report.json"))
        assert report["passed"] == 42 and report["passed_all_three"] == 12
        assert report["known_cost_usd"] == 9 and report["unsettled_reserved_usd"] == 45
        assert len(report["runs"]) == 3 and "pass-3.zip" in archive.namelist()
        assert "watch=" not in json.dumps(report)
    with pytest.raises(FileExistsError):
        package(tmp_path, destination)


@pytest.mark.parametrize("problem", ["duplicate", "missing", "wrong_run", "bad_field", "unknown_task", "drift"])
def test_an_inconsistent_series_leaves_no_archive(tmp_path: Path, problem: str) -> None:
    _, second, _ = series(tmp_path)
    source = second / "verdicts.json"
    verdicts = json.loads(source.read_text())
    if problem == "duplicate":
        verdicts["episodes"][0] = verdicts["episodes"][1]
    if problem == "missing":
        verdicts["episodes"].pop()
    if problem == "wrong_run":
        verdicts["run_id"] = "2" * 6 + "f" * 10
    if problem == "bad_field":
        verdicts["episodes"][0]["text"] = "private"
    if problem == "unknown_task":
        verdicts["episodes"][0]["task"] = "other"
    if problem == "drift":
        for folder in second.glob("*/evidence"):
            (folder / "freeze.json").write_text("{}")
    source.write_text(json.dumps(verdicts))

    with pytest.raises(ValueError):
        package(tmp_path, tmp_path / "invalid.zip")

    assert not (tmp_path / "invalid.zip").exists()


def test_invalid_tasks_are_retained_for_review_and_prevent_a_final_score(tmp_path: Path) -> None:
    first, _, _ = series(tmp_path)
    source = first / "verdicts.json"
    source.write_text(source.read_text().replace("failed", "invalid"))
    destination = tmp_path / "private.zip"
    package(tmp_path, destination)

    with ZipFile(destination) as archive:
        report = json.loads(archive.read("report.json"))
        assert report["invalid"] == 1 and report["success_rate"] is None
        assert report["pass_cubed"] is None


def test_platform_and_catalog_reject_unknown_fields_and_duplicates(tmp_path: Path) -> None:
    write_manifest(tmp_path)
    (tmp_path / "platform.json").write_text(json.dumps({**PLATFORM, "private": True}))
    with pytest.raises(ValueError):
        declarations(tmp_path)

    write_manifest(tmp_path)
    (tmp_path / "tasks.json").write_text(json.dumps([TASKS[0]] * len(TASKS)))
    with pytest.raises(ValueError):
        declarations(tmp_path)
