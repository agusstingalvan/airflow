from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from queue import Full, Queue
from threading import Lock, Thread
from typing import TextIO

from runtime import ground
from runtime.actions import Action
from runtime.pictureencoding import Picture
from runtime.result import Result
from runtime.session_types import Report
from runtime.snapshot import Snapshot
from runtime.wordwait.enums import Ending, Mode

from .frames import Frame, page_bounds, page_frame
from .freeze import resolution
from .routing import MODELS
from .timeline import INPUTS, KEYS as KEYS, REASONS, action_fields, readbacks, report_fields

MAX_PENDING = 128
MAX_FLUSH_SECONDS = 4


@dataclass(frozen=True)
class Event:
    fields: dict[str, object]
    frame: Frame | None = None
    planner_view: str | None = None


def target_bounds(snapshot: Snapshot, target: int | None) -> list[float] | None:
    """Locate an accessibility target relative to its page without saving its label."""
    page = page_bounds(snapshot)
    element = snapshot.get(target) if target is not None else None
    if not page or not element or not ground.is_frame(element.frame):
        return None

    x, y, width, height = element.frame
    return [x - page[0], y - page[1], width, height]


class Recorder:
    def __init__(self, folder: Path, model: Callable[[], str | None]) -> None:
        self.folder = folder
        self.model = model
        self.turn = self.steps = self.dropped = self.missing = self.saved = 0
        self.failed = False
        self.changed = False
        self.frozen: dict[str, object] = {}
        self.pending: Queue[Event | None] = Queue(MAX_PENDING)
        self.worker = Thread(target=self._write, name="benchmark-evidence", daemon=True)
        self._lock = Lock()
        self._page: tuple[float, ...] = ()
        self._events = 0

    def start(self, frozen: dict[str, object] | None = None) -> None:
        """Create an exclusive local destination before the agent can press Start."""
        self.folder.mkdir(mode=0o700)
        if frozen:
            self.frozen = frozen
            with (self.folder / "freeze.json").open("x", encoding="utf-8") as output:
                json.dump(frozen, output, sort_keys=True)
        self.worker.start()

    def observe(self, snapshot: Snapshot, picture: Picture | None) -> bool:
        """Record one confirmed observation, even when this turn had no image."""
        if self.frozen and picture:
            try:
                self.changed |= resolution(picture) != self.frozen["resolution"]
            except ValueError:
                self.changed = True
        frame = page_frame(snapshot, picture) if picture and not self.changed else None
        fields: dict[str, object] = {"event": "turn", "picture_ms": picture.ms if picture else None}
        if frame and picture:
            fields.update(image=f"{self.turn + 1:06d}.jpg", origin=picture.element_id, crop=frame.crop,
                          bounds=target_bounds(snapshot, picture.element_id))
        else:
            self.missing += 1
            fields["missing"] = "geometry" if picture else "no_picture"

        with self._lock:
            self.turn += 1
            self._page = page_bounds(snapshot)
            self._enqueue(Event(fields, frame))
        if self.turn == 1 and self.frozen and not frame:
            return False

        return not (self.changed or self.dropped or self.failed)

    def planner_view(self, picture: Picture | None) -> None:
        """Fingerprint the exact annotated image without saving browser chrome or extra strips."""
        fields: dict[str, object] = {"event": "view", "view_sha256": None,
                                     "trail": bool(picture and picture.has_trail),
                                     "closer": bool(picture and picture.closer),
                                     "marked": bool(picture and picture.is_click_marked)}
        self._offer(Event(fields, planner_view=picture.data_url if picture else None))

    def planned(self, action: Action) -> None:
        """Record proposed lines including waits and terminal decisions."""
        self._offer(Event({"event": "planned", **action_fields(action)}))

    def waited(self, mode: Mode, ending: Ending, comparison: bool, duration_ms: float) -> None:
        """Record the local decision without the expected words or observed text."""
        self._offer(Event({"event": "condition", "mode": mode, "ending": ending,
                           "comparison": comparison, "duration_ms": duration_ms}))

    def discarded(self, action: Action, reason: str) -> None:
        """Keep only a fixed reason for a line rejected before execution."""
        code = reason if reason in REASONS else "other"
        self._offer(Event({"event": "discarded", "reason": code, **action_fields(action)}))

    def input_event(self, kind: str, key: str | None, point: tuple[float, float] | None) -> None:
        """Keep native motion events relative to the verified page."""
        with self._lock:
            offset = None
            if self._page and ground.is_point(point) and ground.inside(self._page, point):
                offset = [point[0] - self._page[0], point[1] - self._page[1]]

            self._enqueue(Event({"event": "input", "kind": kind if kind in INPUTS else "other",
                                 "key": key if key in KEYS else None, "point": offset}))

    def dispatched(self, action: Action, outcome: Result, snapshot: Snapshot) -> None:
        """Associate the executor outcome with its turn, omitting typed and page text."""
        self.steps += 1
        model = self.model()
        if model not in MODELS.values():
            self.changed |= bool(model and self.frozen)
            model = None
        self._offer(Event({
            "event": "action", "step": self.steps, **action_fields(action),
            "status": outcome.status, "duration_ms": outcome.ms, "effect": outcome.effect,
            "bounds": target_bounds(snapshot, action.target), "model": model,
        }))

    def _offer(self, event: Event) -> None:
        with self._lock:
            self._enqueue(event)

    def _enqueue(self, event: Event) -> None:
        self._events += 1
        event.fields.update(turn=self.turn, time=time.time(), monotonic_ns=time.monotonic_ns())
        try:
            self.pending.put_nowait(event)
        except Full:
            self.dropped += 1

    def _write(self) -> None:
        try:
            with (self.folder / "trajectory.jsonl").open("x", encoding="utf-8", buffering=1) as stream:
                self._drain(stream)
        except (OSError, ValueError, TypeError, OverflowError):
            self.failed = True

    def _drain(self, stream: TextIO) -> None:
        while (event := self.pending.get()) is not None:
            if event.frame:
                self._store(event, event.frame)
            if event.planner_view is not None:
                event.fields["view_sha256"] = sha256(event.planner_view.encode("ascii")).hexdigest()

            stream.write(json.dumps(event.fields, allow_nan=False) + "\n")

    def _store(self, event: Event, frame: Frame) -> None:
        try:
            frame.save(self.folder / str(event.fields["image"]))
            self.saved += 1
        except (OSError, ValueError):
            self.missing += 1
            self.failed = True
            event.fields.pop("image")
            event.fields["missing"] = "write"

    def close(self, interrupted: bool, report: Report | None = None) -> None:
        """Flush after the episode, bounding shutdown below the launcher grace period."""
        if report:
            for fields in readbacks(report, self.steps):
                self._offer(Event(fields))
        deadline = time.monotonic() + MAX_FLUSH_SECONDS
        try:
            if self.worker.is_alive():
                self.pending.put(None, timeout=MAX_FLUSH_SECONDS)
            self.worker.join(max(0, deadline - time.monotonic()))
        except Full:
            self.failed = True

        self.failed |= self.worker.is_alive()
        summary = dict(turns=self.turn, actions=self.steps, saved=self.saved, missing=self.missing,
                       events=self._events, dropped=self.dropped, failed=self.failed, interrupted=interrupted,
                       changed=self.changed, **report_fields(report))
        if self.failed or self.dropped or self.missing or not self.saved:
            print("Incomplete benchmark evidence", file=sys.stderr)

        with (self.folder / "summary.json").open("x", encoding="utf-8") as output:
            json.dump(summary, output, allow_nan=False)
