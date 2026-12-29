from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from queue import Full, Queue
from threading import Thread
from typing import TextIO

from runtime import ground
from runtime.actions import Action
from runtime.pictureencoding import Picture
from runtime.result import Result
from runtime.snapshot import Snapshot

from .frames import Frame, page_bounds, page_frame
from .freeze import resolution
from .routing import MODELS

MAX_PENDING = 16
MAX_FLUSH_SECONDS = 4
DIRECTIONS = frozenset({"left", "right", "up", "down"})
KEYS = DIRECTIONS | {"space", "return", "enter", "tab", "escape", "backspace"}


@dataclass(frozen=True)
class Event:
    fields: dict[str, object]
    frame: Frame | None = None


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
        self.turn += 1
        if self.frozen and picture:
            try:
                self.changed |= resolution(picture) != self.frozen["resolution"]
            except ValueError:
                self.changed = True
        frame = page_frame(snapshot, picture) if picture and not self.changed else None
        fields: dict[str, object] = {"event": "turn", "turn": self.turn, "time": time.time()}
        if frame and picture:
            fields.update(image=f"{self.turn:06d}.jpg", origin=picture.element_id, crop=frame.crop,
                          bounds=target_bounds(snapshot, picture.element_id))
        else:
            self.missing += 1
            fields["missing"] = "geometry" if picture else "no_picture"

        self._offer(Event(fields, frame))
        if self.turn == 1 and self.frozen and not frame:
            return False

        return not self.changed

    def dispatched(self, action: Action, outcome: Result, snapshot: Snapshot) -> None:
        """Associate the executor outcome with its turn, omitting typed and page text."""
        self.steps += 1
        model = self.model()
        if model not in MODELS.values():
            self.changed |= bool(model and self.frozen)
            model = None
        key = action.text if action.verb in ("key", "scroll") and action.text in KEYS else None
        self._offer(Event({
            "event": "action", "step": self.steps, "turn": self.turn, "time": time.time(),
            "verb": action.verb, "status": outcome.status, "duration_ms": outcome.ms,
            "target": action.target, "target2": action.target2, "key": key,
            "bounds": target_bounds(snapshot, action.target), "start": action.start,
            "end": action.end, "points": action.points, "model": model,
        }))

    def _offer(self, event: Event) -> None:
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

    def close(self, interrupted: bool) -> None:
        """Flush after the episode, bounding shutdown below the launcher grace period."""
        deadline = time.monotonic() + MAX_FLUSH_SECONDS
        try:
            if self.worker.is_alive():
                self.pending.put(None, timeout=MAX_FLUSH_SECONDS)
            self.worker.join(max(0, deadline - time.monotonic()))
        except Full:
            self.failed = True

        self.failed |= self.worker.is_alive()
        summary = dict(turns=self.turn, actions=self.steps, saved=self.saved, missing=self.missing,
                       dropped=self.dropped, failed=self.failed, interrupted=interrupted, changed=self.changed)
        if self.failed or self.dropped or self.missing or not self.saved:
            print("Incomplete benchmark evidence", file=sys.stderr)

        with (self.folder / "summary.json").open("x", encoding="utf-8") as output:
            json.dump(summary, output)
