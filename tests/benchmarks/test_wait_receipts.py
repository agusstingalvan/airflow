from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmark.realtimebench import timeline
from benchmark.realtimebench.record import Recorder
from tests.benchmarks.test_evidence import MODEL
from tests.wordwait.test_session import CUE_AT, Page, cued


@pytest.mark.parametrize(("condition", "ending", "comparison"), [
    ('"parcel" "delivered"', "came", False),
    ('"private" "> 32%"', "unclear", True),
    ('"Orders"', "already", False),
])
def test_wait_receipts_keep_timing_and_cause_without_labels(
        tmp_path: Path, condition: str, ending: str, comparison: bool) -> None:
    page = Page(cued, f"wait words {condition}\npress #1")
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start()
    with page.restricted_to(lambda snapshot, action: True, recorder):
        report = page.ask_it()
    recorder.close(False, report)

    raw = (recorder.folder / "trajectory.jsonl").read_bytes()
    summary = timeline.summary((recorder.folder / "summary.json").read_bytes())
    timeline.validate(raw, summary)
    rows = [json.loads(line) for line in raw.splitlines()]
    frames = [row for row in rows if row["event"] == "condition"]
    assert len(frames) == 1
    receipt = frames[0]
    assert receipt["ending"] == ending and receipt["mode"] == "words"
    assert receipt["comparison"] is comparison
    assert b"parcel" not in raw and b"private" not in raw and b"Orders" not in raw
    if ending == "came":
        assert 0 < receipt["duration_ms"] <= CUE_AT * 1000
        assert page.ex.ran == ["press #1"]
    else:
        assert receipt["duration_ms"] == 0 and not page.ex.ran

    receipt["ending"] = "private"
    with pytest.raises(ValueError):
        timeline.validate(b"\n".join(json.dumps(row).encode() for row in rows), summary)
