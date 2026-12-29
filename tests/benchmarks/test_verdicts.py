from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest

from benchmark.realtimebench.billing import save_attempts
from benchmark.realtimebench.outcomes import Charges, task_report
from benchmark.realtimebench.series import package
from tests.benchmarks.test_series import ATTEMPT, series


@pytest.mark.parametrize(("verdict", "count"), [("invalid", 1), ("passed", 2), ("failed", 2)])
def test_a_verdict_does_not_pick_an_unknown_start(tmp_path: Path, verdict: str, count: int) -> None:
    starts = [tmp_path / name for name in ("01-work", "01-work-try2")[:count]]
    for start in starts:
        start.mkdir()
        save_attempts(start, [ATTEMPT])

    task = task_report(starts, verdict, Charges())

    assert task["graded_start"] is None
    assert len(task["starts"]) == count
    assert task["known_cost_usd"] == count * ATTEMPT.cost_usd


def test_an_operator_source_is_fingerprinted_and_never_exported(tmp_path: Path) -> None:
    first, _, _ = series(tmp_path)
    source = b"private original result with link"
    (first / "verdict-source").write_bytes(source)
    destination = tmp_path / "review.zip"
    package(tmp_path, destination)

    with ZipFile(destination) as archive:
        report = json.loads(archive.read("report.json"))
        assert report["verdict_source"] == "operator transcription"
        assert report["runs"][0]["source_sha256"] == sha256(source).hexdigest()
        assert report["runs"][1]["source_sha256"] is None
        assert report["runs"][0]["tasks"]["task_1"]["graded_start"] == "01-task_1"
        assert all(source not in archive.read(name) for name in archive.namelist())


@pytest.mark.parametrize("missing", [False, True])
def test_a_link_is_never_accepted_as_a_result_source(tmp_path: Path, missing: bool) -> None:
    first, _, _ = series(tmp_path)
    target = first / ("missing" if missing else "verdicts.json")
    try:
        (first / "verdict-source").symlink_to(target)
    except PermissionError as error:
        pytest.skip(f"Creating symbolic links is restricted on this host ({error})")
    with pytest.raises(ValueError):
        package(tmp_path, tmp_path / "review.zip")
