from __future__ import annotations

from typing import TYPE_CHECKING

from runtime import documentview, ground, pointwords, surface
from runtime.actions import Action
from runtime.executor import DEFAULT_CLICK_SETTLE_SECONDS, Executor
from runtime.result import STALE, Result
from runtime.safety import classify
from runtime.snapshot import Element, Snapshot
from vendor.opendive.mac.tree import frame_of

from .record import KEYS, Recorder

if TYPE_CHECKING:
    from benchmark.desktop import DesktopTab


def printable(key: str | None) -> bool:
    """Accept one bare ASCII letter or digit without modifiers."""
    return bool(key and len(key) == 1 and key.isascii() and key.isalnum())


class PageExecutor(Executor):
    tab: DesktopTab | None = None
    recorder: Recorder | None = None
    canvas: Element | None = None
    drawing_key: str | None = None

    def run(self, action: Action, snap: Snapshot | None, lang_code: str, wait: bool = True, **kwargs: object) -> Result:
        """Hold the expected target for timed pointer events, including a controller wake click."""
        if kwargs.get("moment") and snap and action.target is not None:
            self.canvas = snap.get(action.target)
        if action.verb == "key" and printable(action.text):
            if not self.tab or not snap or not self.tab.allows(snap, action, self.reader):
                return Result(STALE, action.line(), "drawing lost keyboard focus")
            self.drawing_key = action.text
        try:
            return super().run(action, snap, lang_code, wait, **kwargs)
        finally:
            self.canvas = None
            self.drawing_key = None

    def _current(self) -> bool:
        return (self.tab is not None and not self._is_stopped() and self.tab.current(self.reader, self.reader.ax)
                and documentview.frame_matches(self.reader, self.tab.binding))

    def _press(self, combo: str) -> bool:
        if not self._current() or not self.tab.has_focus(self.reader.ax):
            return False
        if combo not in KEYS and getattr(self._ctx, "verb", None) != "type":
            if combo != self.drawing_key or not self.tab.page_focused(self.reader.ax):
                return False

        sent = super()._press(combo)
        if sent and self.recorder:
            self.recorder.input_event("key", combo, None)

        return sent

    def permits_canvas_input(self, action: Action, snapshot: Snapshot) -> bool:
        """Require a bound native canvas and a live hit check on every timed click."""
        element = snapshot.get(action.target)
        if not self.tab or not element or element.role not in surface.SURFACE_ROLES or not ground.is_frame(element.frame):
            return False
        if element.label != surface.surface_label(element.frame):
            return False
        if element.kind != surface.SURFACE_KIND or not element.enabled or element.offscreen:
            return False
        if not self.tab.allows(snapshot, action, self.reader) or classify(action, snapshot) is not None:
            return False

        return documentview.contains(self.tab.binding.page_frame, element.frame)

    def _can_click(self, x: float, y: float) -> bool:
        if not self._current() or not ground.inside(self.tab.binding.page_frame, (x, y)):
            return False
        try:
            hit = pointwords.element_at(self.reader, self.tab.pid, x, y)
            if not hit or not self.tab.inside(self.reader.ax, hit):
                return False
            if self.canvas is None:
                return True

            attributes = self.reader.ax.attrs(hit, ["AXRole", "AXTitle", "AXDescription", *documentview.FRAME_ATTRIBUTES])
            return bool(hit == self.canvas.handle and attributes.get("AXRole") == self.canvas.role
                        and not attributes.get("AXTitle") and not attributes.get("AXDescription")
                        and frame_of(attributes) == self.canvas.frame)
        except (AttributeError, LookupError, OSError, RuntimeError, TypeError, ValueError):
            return False

    def _click(self, x: float, y: float, count: int = 1, button: str = "left",
               settle_s: float = DEFAULT_CLICK_SETTLE_SECONDS) -> bool:
        if not self._can_click(x, y):
            return False
        sent = super()._click(x, y, count, button, settle_s)
        if sent and self.recorder:
            self.recorder.input_event("click", None, (x, y))

        return sent
