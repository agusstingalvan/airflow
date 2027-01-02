from __future__ import annotations

import time
from collections.abc import Callable

from vendor.opendive.mac import tree as T
from vendor.opendive.mac.walk import Limits, walk_menu, walk_window

from .accessibility import WindowsAccessibility
from .bridge import Bridge, Transport
from .geometry import Desktop


def is_browser_app(reader: object, pid: int) -> bool:
    """Whether the process is one of the known browsers on this platform."""
    from runtime.fast import config

    lookup = getattr(reader, "app_by_pid", None)
    record = lookup(pid) if callable(lookup) else None

    return ((record or {}).get("bundle_id") or "") in (config().get("browser_bundles") or [])


def make_reader(wrap: Callable[[object, Callable[[int], bool]], object]) -> WindowsReader:
    """Build the lazy Windows reader, wrapping its accessibility when it supports the interface."""
    reader = WindowsReader()
    if all(hasattr(reader.ax, name) for name in ("pid_of", "attr_raw", "systemwide")):
        reader.ax = wrap(reader.ax, lambda pid: is_browser_app(reader, pid))

    return reader


class WindowsReader:
    def __init__(self, bridge: Transport | None = None, desktop: Desktop | None = None) -> None:
        self.ax = WindowsAccessibility(bridge, desktop)
        self.keep_handles = False

    def trusted(self) -> bool:
        """Return whether the process may read accessibility trees."""
        return True

    def prompt_trust(self) -> bool:
        """Return whether the platform accepted an accessibility prompt."""
        return True

    def pump(self, seconds: float = 0.05) -> None:
        """Wait for the platform to deliver pending events."""
        time.sleep(seconds)

    def front(self) -> dict | None:
        """Return the app in front as a neutral record, or None."""
        record = self.ax.front()

        if record is None:
            return None

        return {**record, "regular": True, "via": "foreground"}

    def menu_tree(
        self, pid: int, limits: Limits | None = None
    ) -> tuple[dict | None, dict]:
        """Return the neutral menu-bar tree and its walk stats."""
        app = self.ax.app_element(pid)

        if app is None:
            return None, {"nodes": 0, "error": "no app", "ms": 0.0}

        bar = self.ax.attr_raw(app, "AXMenuBar")

        if bar is None:
            return None, {"nodes": 0, "error": "no menu bar", "ms": 0.0}

        return walk_menu(self.ax, bar, limits, keep_handles=self.keep_handles)

    def window(self, pid: int, limits: Limits | None = None) -> tuple[dict, dict]:
        """Return the focused window of an app and the stats of its walk."""
        info: dict = {"title": "", "tree": None, "focused": None}
        app = self.ax.app_element(pid)

        if app is None:
            return info, {"nodes": 0, "error": "no app", "ms": 0.0}

        info["focused"] = self._focused_node(app)
        win = self._window_handle(app)

        if win is None:
            return info, {"nodes": 0, "error": "no window", "ms": 0.0}

        info["title"] = T.clean(self.ax.attr(win, "AXTitle") or "")
        info["tree"], stats = walk_window(
            self.ax, win, limits, keep_handles=self.keep_handles
        )

        return info, stats

    def set_app_flag(self, pid: int, name: str, value: bool) -> int:
        """Return success, since Windows has no per-app accessibility flag."""
        return 0

    def _focused_node(self, app: int) -> dict | None:
        focused = self.ax.attr_raw(app, "AXFocusedUIElement")

        if focused is None:
            return None

        raw = self.ax.attrs(focused, [attribute for attribute, _ in T.ELEMENT_ATTRS])
        node: dict = {}

        for attribute, key in T.ELEMENT_ATTRS:
            value = T.scalar(raw.get(attribute))

            if value is not None and value != "":
                node[key] = value

        return node or None

    def _window_handle(self, app: int) -> object:
        win = self.ax.attr_raw(app, "AXFocusedWindow")

        if win is None:
            win = self.ax.attr_raw(app, "AXMainWindow")

        if win is not None:
            return win

        windows = self.ax.attr_raw(app, "AXWindows")

        if isinstance(windows, (list, tuple)) and windows:
            return windows[0]

        return None
