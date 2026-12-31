from __future__ import annotations

from collections.abc import Sequence

from .reader import WindowsReader


class WindowsScreenReader:
    def __init__(self, reader: WindowsReader | None = None) -> None:
        self._reader = reader

    def _r(self) -> WindowsReader:
        if self._reader is None:
            self._reader = WindowsReader()

        return self._reader

    def front(self) -> dict | None:
        """Return the app in front, or None."""
        return self._r().front()

    def window(self, pid: int, limits: object = None) -> tuple[dict, dict]:
        """Return the focused window tree and stats of an app."""
        return self._r().window(pid, limits)

    def menu_tree(self, pid: int, limits: object = None) -> tuple[dict | None, dict]:
        """Return the menu-bar tree and stats of an app."""
        return self._r().menu_tree(pid, limits)

    def attrs(self, handle: object, names: Sequence[str]) -> dict:
        """Return named attributes of one element."""
        return self._r().ax.attrs(handle, names)

    def set_attr(self, handle: object, name: str, value: object) -> int:
        """Set one attribute and return the native status code."""
        return self._r().ax.set_attr(handle, name, value)

    def attr_raw(self, handle: object, name: str) -> object:
        """Return one raw attribute of an element."""
        return self._r().ax.attr_raw(handle, name)

    def app_element(self, pid: int) -> object:
        """Return the root element handle of an app."""
        return self._r().ax.app_element(pid)

    def element_at(self, pid: int, x: float, y: float) -> int | None:
        """Return the element of an app at a canonical screen point."""
        if isinstance(pid, bool) or not isinstance(pid, int):
            return None

        accessibility = self._r().ax
        app = accessibility.app_element(pid)

        if app is None:
            return None

        return accessibility.element_at(app, x, y)

    def perform(self, handle: object, action: str) -> int:
        """Perform an accessibility action on an element."""
        return self._r().ax.perform(handle, action)

    def set_app_flag(self, pid: int, flag: str, value: bool) -> int:
        """Ask the app to expose its web content."""
        return self._r().set_app_flag(pid, flag, value)

    def pump(self, seconds: float = 0.05) -> None:
        """Wait for pending platform events."""
        self._r().pump(seconds)

    def trusted(self) -> bool:
        """Return whether the process may read accessibility trees."""
        return True

    def prompt_trust(self) -> bool:
        """Return whether the platform accepted an accessibility prompt."""
        return True

    def panel_field_identifier(self, field_name: str) -> str:
        """Return the system panel field identifier, empty on Windows."""
        return ""
