from __future__ import annotations

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from benchmark.realtimebench.export import export
from benchmark.realtimebench.record import Recorder
from runtime.actions import Action
from runtime.effects import Effect
from runtime.result import DONE, Result
from runtime.session_types import Report
from runtime.snapshot import Snapshot
from tests.benchmarks.test_evidence import DOCUMENT, FROZEN, MODEL, PAGE, create_pass, picture


def test_internal_inputs_and_rejections_are_timed_without_persisting_payloads(tmp_path: Path) -> None:
    snapshot = Snapshot(app={}, binding=replace(DOCUMENT, page_frame=PAGE))
    frame = picture()
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start(FROZEN)
    recorder.observe(snapshot, frame)
    recorder.planner_view(replace(frame, data_url="private", has_trail=True))
    action = Action("type", text="private")
    recorder.planned(action)
    recorder.discarded(action, "generation")
    recorder.planned(Action("wait", arguments=("private",)))
    recorder.input_event("click", None, (50, 120))
    recorder.input_event("key", "left", None)
    recorder.dispatched(action, Result(DONE, "private", effect=Effect.PARTIAL), snapshot)
    recorder.close(False, Report("en", "private", error="private", stale_dropped=1))

    raw = (recorder.folder / "trajectory.jsonl").read_text()
    summary = (recorder.folder / "summary.json").read_text()
    events = [json.loads(line) for line in raw.splitlines()]
    timing = [event["monotonic_ns"] for event in events]
    assert "private" not in raw + summary
    assert timing == sorted(timing) and all(timing)
    assert events[1]["view_sha256"] == sha256(b"private").hexdigest()
    assert events[3]["reason"] == "generation" and events[4]["verb"] == "wait"
    assert events[5]["point"] == [50, 20] and events[6]["key"] == "left"
    assert events[7]["effect"] == "partial"
    assert json.loads(summary)["agent_status"] == "failed"


def test_trajectory_export_rejects_injected_fields(tmp_path: Path) -> None:
    run = tmp_path / "pass"
    create_pass(run)
    trajectory = run / "01-task_1/evidence/trajectory.jsonl"
    rows = [json.loads(line) for line in trajectory.read_text().splitlines()]
    rows[-1]["text"] = "private"
    trajectory.write_text("".join(json.dumps(row) + "\n" for row in rows))

    with pytest.raises(ValueError):
        export(run, tmp_path / "unsafe.zip")

    assert not (tmp_path / "unsafe.zip").exists()


def test_frozen_settings_cannot_smuggle_credentials_into_the_archive(tmp_path: Path) -> None:
    run = tmp_path / "pass"
    create_pass(run)
    for path in run.glob("*/evidence/freeze.json"):
        path.write_text(json.dumps({**json.loads(path.read_text()), "key": "private"}))

    with pytest.raises(ValueError):
        export(run, tmp_path / "unsafe.zip")


@pytest.mark.parametrize("name", ["01-other-try2", "01-task_1-try3"])
def test_retries_must_follow_the_correct_original_without_gaps(tmp_path: Path, name: str) -> None:
    run = tmp_path / "pass"
    create_pass(run)
    (run / name).mkdir()

    with pytest.raises(ValueError, match="retry"):
        export(run, tmp_path / "retry.zip")


def test_readbacks_preserve_final_observations_without_exposing_receipts(tmp_path: Path) -> None:
    from benchmark.realtimebench import timeline
    from runtime.progress import messages
    from runtime.progress.receipts import receipt

    snapshot = Snapshot(app={}, binding=replace(DOCUMENT, page_frame=PAGE))
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start(FROZEN)
    recorder.observe(snapshot, picture())
    report = Report("en", "private")
    report.not_run("private", ("stale", "private"), 0)
    observations = (messages.NO_EFFECT, messages.CHANGED_ELSEWHERE, messages.REJECTED,
                    messages.DRAWING_CHANGED, "private", "")
    for observation in observations:
        recorder.dispatched(Action("press", target=1), Result(DONE, "private"), snapshot)
        record = {"verb": "press", "status": DONE}
        if observation:
            record["effect"] = receipt(observation, None, snapshot) + "; private"
        report.actions.append(record)
    recorder.close(False, report)

    raw = (recorder.folder / "trajectory.jsonl").read_bytes()
    summary = timeline.summary((recorder.folder / "summary.json").read_bytes())
    timeline.validate(raw, summary)
    events = [json.loads(row) for row in raw.splitlines()]
    checks = [(row["step"], row["observation"]) for row in events if row["event"] == "readback"]
    assert checks == [(1, "unchanged"), (2, "elsewhere"), (3, "rejected"), (4, "changed"), (5, "unknown")]
    assert b"private" not in raw
    with pytest.raises(ValueError):
        timeline.validate(raw.replace(b'"unchanged"', b'"private"'), summary)
