from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

import pytest
from PIL import Image

from benchmark.desktop import delegate
from benchmark.realtimebench.export import export
from benchmark.realtimebench.frames import page_frame
from benchmark.realtimebench.freeze import MODELS, describe
from benchmark.realtimebench.record import MAX_PENDING, Recorder
from benchmark.realtimebench.routing import pin_policy
from runtime import axtree, look, picturebudget, preferences
from runtime.actions import Action
from runtime.binding import Binding
from runtime.clickmark import PictureGeometry
from runtime.host.crop import blank_image
from runtime.intelligence.policy import Policy
from runtime.pictureencoding import Picture, encode_jpeg_data_url
from runtime.result import DONE, Result
from runtime.snapshot import Snapshot
from tests.benchmarks.test_desktop import DOCUMENT, PROMPT, TAB, DocumentSession
from tests.support.axfakes import CountingAX, FakeReader

WINDOW = (0, 0, 600, 400)
PAGE = (0, 100, 600, 300)
FROZEN = {"resolution": [600, 400, 2]}
MODEL = MODELS["fast"]
PLATFORM = {"chip": "Apple M3 Pro", "memory_gb": 18, "browser": "Google Chrome", "browser_version": "143.0.1.1",
            "zoom_percent": 100, "display_pixels": [3024, 1964]}


def picture() -> Picture:
    """Use distinct browser and page colors to check the privacy boundary."""
    image = Image.new("RGB", (600, 400), "red")
    image.paste("blue", (0, 100, 600, 400))
    return Picture(encode_jpeg_data_url(image), 1, 600, 400, 1, geometry=PictureGeometry(WINDOW, WINDOW, 2))


class RecordedSession(DocumentSession):
    seeing = True

    def _read_front(self, heard: object) -> Snapshot:
        snapshot = super()._read_front(heard)
        snapshot.binding = replace(snapshot.binding, page_frame=PAGE)
        return snapshot

    def _take_picture(self, snapshot: Snapshot) -> Picture:
        return picture()


def test_the_desktop_session_exports_each_verified_turn_and_dispatch(tmp_path: Path) -> None:
    session = RecordedSession("press #1")
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start(FROZEN)
    report = delegate(session, PROMPT, lambda: True, tab=TAB, recorder=recorder)
    recorder.close(report.stopped)

    assert session.ex.ran == ["press #1"] and session.observer is None
    assert recorder.saved == len(session.brain.turns) > 0
    events = [json.loads(line) for line in (recorder.folder / "trajectory.jsonl").read_text().splitlines()]
    action, = [event for event in events if event["event"] == "action"]
    assert action["target"] == 1 and action["status"] == DONE and action["model"] == MODEL
    assert action["turn"] == events[0]["turn"] == 1
    with Image.open(recorder.folder / events[0]["image"]) as image:
        assert image.size == (600, 300)
        assert image.getpixel((10, 10))[0] < 20


def test_a_missing_initial_observation_stops_a_frozen_task(tmp_path: Path) -> None:
    session = DocumentSession("press #1")
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start(FROZEN)
    report = delegate(session, PROMPT, lambda: True, tab=TAB, recorder=recorder)
    recorder.close(report.stopped)

    assert report.stopped and not session.brain.turns and not session.ex.ran


def test_a_changed_resolution_stops_before_acting(tmp_path: Path) -> None:
    session = RecordedSession("press #1")
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start({"resolution": [800, 600, 2]})
    report = delegate(session, PROMPT, lambda: True, tab=TAB, recorder=recorder)
    recorder.close(report.stopped)

    assert report.stopped and recorder.changed and not session.ex.ran and not session.brain.turns


def test_another_tab_cannot_supply_a_recording(tmp_path: Path) -> None:
    session = RecordedSession("press #1", other=True)
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start(FROZEN)
    report = delegate(session, PROMPT, lambda: True, tab=TAB, recorder=recorder)
    recorder.close(report.stopped)

    assert report.stopped and recorder.turn == 0


def test_binding_records_page_geometry_without_changing_identity() -> None:
    tree = {"_ax": "window", "children": [{"_ax": "page", "role": "AXWebArea",
                                           "url": DOCUMENT.url, "frame": list(PAGE)}]}
    binding = Binding.capture(tree)

    assert binding == DOCUMENT and binding.page_frame == PAGE


@pytest.mark.parametrize("bounds", [(), (0, 0, 600, 400), (10, 500, 20, 10), (0, 20, -1, 400)])
def test_unverified_bounds_never_fall_back_to_the_whole_window(bounds: tuple[int, ...]) -> None:
    snapshot = Snapshot(app={}, binding=replace(DOCUMENT, page_frame=bounds))

    assert page_frame(snapshot, picture()) is None


def test_backpressure_does_not_wait_for_the_disk_or_hide_missing_events(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    snapshot = Snapshot(app={}, binding=DOCUMENT)
    for _ in range(MAX_PENDING + 1):
        recorder.observe(snapshot, None)

    assert recorder.dropped == 1 and recorder.pending.qsize() == MAX_PENDING


def test_a_broken_frame_still_leaves_an_interruption_record(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start(FROZEN)
    snapshot = Snapshot(app={}, binding=replace(DOCUMENT, page_frame=PAGE))
    recorder.observe(snapshot, replace(picture(), data_url="broken"))
    recorder.close(True)

    assert recorder.missing == 1
    assert json.loads((recorder.folder / "summary.json").read_text())["interrupted"]
    assert json.loads((recorder.folder / "trajectory.jsonl").read_text())["missing"] == "write"


def test_frozen_routing_keeps_limits_and_pins_the_recovery_tier() -> None:
    policy = Policy(primary="key", profile="precise", limit_cents=100)
    pinned = pin_policy(replace(policy, adaptive=True))

    assert pinned.limit_cents == 100 and not pinned.adaptive
    assert pinned.profile == "balanced" and not pinned.model and pinned.allow_recovery
    assert pinned.recovery_model == MODELS["recovery"]


def sample_freeze() -> dict[str, object]:
    """Pair the frozen policy with declared test hardware independent of the host."""
    frozen = describe("a" * 40, preferences.Preferences(), Policy(primary="key"))
    return {**frozen, **FROZEN, "macos": "26.2", "machine": "arm64", "declared_platform": PLATFORM,
            "tasks_sha256": "a" * 64, "provider_ceiling_usd": 15}


def create_pass(run: Path) -> None:
    """Create 15 local episodes with private text outside the export allowlist."""
    snapshot = Snapshot(app={}, binding=replace(DOCUMENT, page_frame=PAGE))
    frame = picture()
    frozen = sample_freeze()
    for index in range(1, 16):
        folder = run / f"{index:02}-task_{index}"
        folder.mkdir(parents=True)
        (folder / "output.log").write_text("#watch=private")
        recorder = Recorder(folder / "evidence", lambda: MODEL)
        recorder.start(frozen)
        recorder.observe(snapshot, frame)
        recorder.dispatched(Action("type", text="private"), Result(DONE, "private"), snapshot)
        recorder.close(False)


def test_export_includes_the_whole_pass_without_private_fields_or_unrelated_files(tmp_path: Path) -> None:
    run = tmp_path / "pass"
    destination = tmp_path / "pass.zip"
    create_pass(run)
    (run / "01-task_1/evidence/000002.jpg").write_bytes(b"private")

    assert export(run, destination) == []
    with ZipFile(destination) as archive:
        assert len(archive.namelist()) == 47
        assert "01-task_1/evidence/000002.jpg" not in archive.namelist()
        assert not any(b"private" in archive.read(name) for name in archive.namelist())
    with pytest.raises(FileExistsError):
        export(run, destination)


def test_a_mixed_configuration_leaves_no_publishable_archive(tmp_path: Path) -> None:
    run = tmp_path / "pass"
    create_pass(run)
    (run / "02-task_2/evidence/freeze.json").write_text("{}")

    with pytest.raises(ValueError):
        export(run, tmp_path / "pass.zip")

    assert not (tmp_path / "pass.zip").exists()


def test_retina_capture_from_an_offscreen_window_reaches_the_archive(tmp_path: Path) -> None:
    nodes = {
        "app": {"AXFocusedWindow": "window"},
        "window": {"AXRole": "AXWindow", "AXChildren": ["page"], "AXFrame": list(WINDOW)},
        "page": {"AXRole": "AXWebArea", "AXURL": DOCUMENT.url, "AXFrame": list(PAGE)},
    }
    reader = FakeReader(CountingAX(nodes))
    snapshot = axtree.capture(reader, app={"pid": 3, "bundle_id": "com.google.Chrome"}, menus=False)
    assert snapshot.binding.page_frame == PAGE
    pixels = blank_image(1200, 800) if sys.platform == "darwin" else Image.new("RGB", (1200, 800))
    frame = look.take(snapshot, lambda pid: (pixels, list(WINDOW)), lambda: True)
    assert frame is not None

    recorder = Recorder(tmp_path / "evidence", lambda: MODEL)
    recorder.start(FROZEN)
    assert recorder.observe(snapshot, frame)
    recorder.close(False)

    with Image.open(recorder.folder / "000001.jpg") as image:
        assert image.size == (600, 300)


def test_freeze_uses_the_active_picture_policy_and_only_hashes_preferences() -> None:
    policy = Policy(primary="key", profile="precise", limit_cents=12345)
    frozen = describe("revision", preferences.current(), policy)

    assert frozen["strict"] == picturebudget.strict()
    assert frozen["models"] == MODELS
    assert "limit_cents" not in json.dumps(frozen)
    assert frozen != describe("revision", preferences.current(), replace(policy, limit_cents=1))
