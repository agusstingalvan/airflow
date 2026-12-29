from __future__ import annotations

import json
from pathlib import Path
from shutil import copytree

import pytest

from benchmark.realtimebench.export import export
from benchmark.realtimebench.hosted import Start, next_start
from benchmark.realtimebench.launch import invoke
from benchmark.realtimebench.series import package
from tests.benchmarks.test_launch import ADDRESS, IDENTIFIER
from tests.benchmarks.test_series import record_pass, series, write_manifest

SECOND = ADDRESS.replace(IDENTIFIER, "2" * 16)


def first(root: Path) -> tuple[Start, Path]:
    """Reserve one synthetic hosted run and supply its local evidence."""
    write_manifest(root)
    start = next_start(root, ADDRESS)
    start.reserve()

    return start, record_pass(root, 1)


def test_an_empty_normal_exit_keeps_the_original_reservation_open(tmp_path: Path) -> None:
    write_manifest(tmp_path)
    with pytest.raises(ValueError):
        invoke(next_start(tmp_path, ADDRESS), ADDRESS, lambda _: None)

    assert (tmp_path / "pass-1.id").read_text() == IDENTIFIER
    assert not (tmp_path / "pass-1.closed").exists()


@pytest.mark.parametrize("name", [
    "attempts.json", "launcher-usage.jsonl", "evidence/summary.json", "evidence/trajectory.jsonl",
    "evidence/freeze.json", "evidence/000001.jpg",
])
def test_incomplete_artifacts_prevent_closure_and_the_next_launch(tmp_path: Path, name: str) -> None:
    start, run = first(tmp_path)
    (run / "15-task_15" / name).unlink()
    with pytest.raises(ValueError):
        start.complete()
    with pytest.raises(ValueError):
        next_start(tmp_path, SECOND)

    assert not (tmp_path / "pass-1.closed").exists()


@pytest.mark.parametrize("name", ["attempts.json", "evidence/summary.json", "evidence/trajectory.jsonl"])
def test_changed_evidence_after_closure_blocks_the_next_launch(tmp_path: Path, name: str) -> None:
    start, run = first(tmp_path)
    start.complete()
    path = run / "10-task_10" / name
    path.write_bytes(path.read_bytes().replace(b": ", b":  "))

    with pytest.raises(ValueError):
        next_start(tmp_path, SECOND)


@pytest.mark.parametrize("same_pass", [True, False])
def test_copied_events_are_detected_even_when_reformatted(tmp_path: Path, same_pass: bool) -> None:
    start, run = first(tmp_path)
    source = run / "01-task_1/evidence/trajectory.jsonl"
    if not same_pass:
        start.complete()
        start = next_start(tmp_path, SECOND)
        start.reserve()
        run = record_pass(tmp_path, 2)

    duplicate = run / "08-task_8/evidence/trajectory.jsonl"
    rows = [json.dumps(json.loads(line), sort_keys=True) for line in source.read_bytes().splitlines()]
    duplicate.write_text("\n".join(rows))
    with pytest.raises(ValueError):
        start.complete()


def test_a_recorded_interruption_and_an_empty_prestart_are_preserved(tmp_path: Path) -> None:
    start, run = first(tmp_path)
    original = run / "01-task_1"
    retry = run / "01-task_1-try2"
    copytree(original, retry)
    summary = json.loads((original / "evidence/summary.json").read_bytes())
    summary["interrupted"] = True
    (retry / "evidence/summary.json").write_text(json.dumps(summary))
    summary.update(turns=0, saved=0, events=0, actions=0)
    (original / "evidence/summary.json").write_text(json.dumps(summary))
    (original / "evidence/trajectory.jsonl").write_bytes(b"")
    (original / "evidence/000001.jpg").unlink()
    (original / "attempts.json").write_text("[]")
    (original / "launcher-usage.jsonl").write_bytes(b"")
    start.complete()

    assert next_start(tmp_path, SECOND).number == 2
    assert original.is_dir() and retry.is_dir()


def test_a_final_start_without_any_image_is_kept_for_review(tmp_path: Path) -> None:
    start, run = first(tmp_path)
    evidence = run / "01-task_1/evidence"
    summary = json.loads((evidence / "summary.json").read_bytes())
    summary.update(turns=0, saved=0, events=0, actions=0, interrupted=True)
    (evidence / "summary.json").write_text(json.dumps(summary))
    (evidence / "trajectory.jsonl").write_bytes(b"")
    (evidence / "000001.jpg").unlink()
    with pytest.raises(ValueError):
        start.complete()

    assert (evidence / "summary.json").is_file()


def test_replacing_an_attempt_after_closure_blocks_the_archive(tmp_path: Path) -> None:
    _, second, _ = series(tmp_path)
    (second / "02-task_2/attempts.json").write_text("[]")
    with pytest.raises(ValueError):
        package(tmp_path, tmp_path / "series.zip")

    assert not (tmp_path / "series.zip").exists()


def test_an_identical_retry_cannot_be_counted_as_a_new_start(tmp_path: Path) -> None:
    start, run = first(tmp_path)
    copytree(run / "07-task_7", run / "07-task_7-try2")

    with pytest.raises(ValueError, match="trajectory"):
        start.complete()
    with pytest.raises(ValueError, match="trajectory"):
        export(run, tmp_path / "pass.zip")

    assert not (tmp_path / "pass.zip").exists()


@pytest.mark.parametrize("name", ["attempts.json", "evidence/000001.jpg", "evidence/summary.json"])
def test_corrupt_artifacts_prevent_closure(tmp_path: Path, name: str) -> None:
    start, run = first(tmp_path)
    (run / "01-task_1" / name).write_bytes(b"{}")
    with pytest.raises(ValueError):
        start.complete()

    assert not (tmp_path / "pass-1.closed").exists()


def test_a_closure_is_bound_to_the_whole_reserved_identifier(tmp_path: Path) -> None:
    start, _ = first(tmp_path)
    start.complete()
    for marker in ("pass-1.id", "pass-1.closed"):
        path = tmp_path / marker
        path.write_text(path.read_text().replace(IDENTIFIER, IDENTIFIER[:6] + "a" * 10, 1))

    with pytest.raises(ValueError, match="closed pass changed"):
        next_start(tmp_path, SECOND)
