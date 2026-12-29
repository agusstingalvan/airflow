from __future__ import annotations

import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Protocol

from .actions import Action
from .chain import misses_a_new_field
from .consent import selection_matches
from .pictureencoding import Picture
from .result import Result
from .revision import followed, is_same_one, is_same_window
from .session_types import Report
from .snapshot import Element, Snapshot
from .standing import DocumentGuidance
from .wordwait.enums import Ending, Mode
from .wordwait.reads import is_complete
from .world.controls import is_shown, resolve


def elapsed_ms(start: float) -> float:
    """Return the time since the start of the request in milliseconds."""
    return round((time.perf_counter() - start) * 1e3, 1)


@dataclass(frozen=True)
class DocumentStep:
    planned: Snapshot | None
    current: Snapshot
    previous: Action | None

    def bind(self, action: Action) -> Action | None:
        """Locate an old id or a named control before checking its live document ancestry."""
        if not action.kind:
            return followed(self.planned, self.current, action)
        if action.verb not in ("press", "type") or self.planned is None:
            return None

        resolved = resolve(action, self.current)
        if resolved is None or not is_same_window(self.planned, self.current):
            return None
        target = self.current.get(resolved.target)
        if not target or target.offscreen or not is_complete(self.current, self.planned):
            return None
        if self.current is self.planned:
            return resolved
        if not selection_matches(self.planned, self.current):
            return None
        if self.previous and misses_a_new_field(self.planned, self.current, self.previous, resolved):
            return None

        earlier = resolve(action, self.planned)
        if earlier is None:
            if not is_shown(action, self.planned):
                return resolved
            original = _disabled_target(action, target, self.planned)
            if original is None:
                return None
            earlier = replace(resolved, target=original.id)

        return resolved if followed(self.planned, self.current, earlier) == resolved else None


def _disabled_target(action: Action, target: Element, planned: Snapshot) -> Element | None:
    """Match a control that could not run when planned, excluding ambiguous names."""
    matches = [item for item in planned.elements if not item.enabled and is_same_one(item, target)]
    if len(matches) != 1:
        return None

    others = replace(planned, elements=[item for item in planned.elements if item is not matches[0]])

    return None if is_shown(action, others) else matches[0]


class TurnObserver(Protocol):
    def observe(self, snapshot: Snapshot, picture: Picture | None) -> bool: ...

    def planner_view(self, picture: Picture | None) -> None: ...

    def planned(self, action: Action) -> None: ...

    def waited(self, mode: Mode, ending: Ending, comparison: bool, duration_ms: float) -> None: ...

    def discarded(self, action: Action, reason: str) -> None: ...

    def dispatched(self, action: Action, outcome: Result, snapshot: Snapshot) -> None: ...


class SessionEvents:
    observer: TurnObserver | None = None
    _document_note: str = ""
    _boundary: Callable[[Snapshot, Action | None], bool] | None = None

    @contextmanager
    def restricted_to(self, boundary: Callable[[Snapshot, Action | None], bool],
                      observer: TurnObserver | None = None, *, instructions: str = "") -> Iterator[None]:
        """Apply a document policy through every turn and any recovery attempt."""
        if self._boundary is not None:
            raise RuntimeError("This session already has a document policy")
        self._boundary, self.observer, self._document_note = boundary, observer, DocumentGuidance(instructions)
        try:
            yield
        finally:
            self._boundary, self.observer, self._document_note = None, None, ""

    def _outside(self, report: Report, snapshot: Snapshot, action: Action | None = None,
                 history: list[str] | None = None, started: float = 0.0) -> bool:
        if self._boundary is None or self._boundary(snapshot, action):
            return False

        if action is not None:
            self._discard(action, "outside")
        if action is None or history is None or not self._boundary(snapshot, None):
            report.stopped = True
            return True

        reason = ("generation", "unavailable in the current document; use a visible page control from the new read")
        report.drop_stale(action.line(), elapsed_ms(started), history, reason)
        return True

    def _observed(self, snapshot: Snapshot, picture: Picture | None, view: Picture | None) -> bool:
        if self.observer is None:
            return True
        if not self.observer.observe(snapshot, picture):
            return False
        self.observer.planner_view(view)

        return True

    def _discard(self, action: Action, reason: str) -> None:
        if self.observer is not None:
            self.observer.discarded(action, reason)

    def _checked_lines(self, plan: Generator[Action, None, None]) -> Iterator[Action]:
        try:
            for action in plan:
                if self.observer is not None:
                    self.observer.planned(action)
                yield from _document_lines(action)
        finally:
            plan.close()


def _document_lines(action: Action) -> Iterator[Action]:
    """Preserve names until dispatch and give every repeated event its own focus check."""
    if action.verb not in ("key", "scroll") or action.times <= 1:
        yield action
        return

    single = replace(action, times=1, raw="")
    for _ in range(action.times):
        yield single
