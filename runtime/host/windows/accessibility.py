from __future__ import annotations

import math
from collections.abc import Sequence

from .bridge import Bridge, Transport
from .geometry import Desktop

SYSTEMWIDE = 0
FRAME_NAMES = ("AXFrame", "AXPosition", "AXSize")


class WindowsAccessibility:
    def __init__(self, bridge: Transport | None = None, desktop: Desktop | None = None) -> None:
        self._bridge = bridge
        self._desktop = desktop
        self.last_error = 0
        self.systemwide = SYSTEMWIDE
        self.AS = WindowsActions(self)

    def _transport(self) -> Transport:
        if self._bridge is None:
            self._bridge = Bridge()

        return self._bridge

    def _load_desktop(self) -> Desktop:
        if self._desktop is not None:
            return self._desktop

        transport = self._transport()
        transport.call("system.dpi", {})
        answer = transport.call("system.monitors", {})
        self._desktop = Desktop.from_answer(answer)

        return self._desktop

    def _convert(self, name: str, value: object) -> object:
        if name not in FRAME_NAMES or value is None:
            return value

        if name == "AXFrame":
            numbers = _numbers(value, 4)

            if numbers is None:
                return None

            return self._load_desktop().rect_to_points(numbers)

        numbers = _numbers(value, 2)

        if numbers is None:
            return None

        desktop = self._load_desktop()

        if name == "AXPosition":
            return desktop.to_points(numbers[0], numbers[1])

        return [numbers[0] / desktop.scale, numbers[1] / desktop.scale]

    def front(self) -> dict | None:
        """Return the app in front validated from the bridge, or None."""
        try:
            answer = self._transport().call("screen.front", {})
        except OSError:
            self.last_error = 1
            return None

        if not isinstance(answer, dict):
            self.last_error = 1
            return None

        pid = answer.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            self.last_error = 1
            return None

        self.last_error = 0
        return {
            "name": _text(answer.get("name")),
            "bundle_id": _text(answer.get("bundle_id")),
            "pid": pid,
            "path": _text(answer.get("path")),
        }

    def attrs(self, handle: object, names: Sequence[str]) -> dict[str, object]:
        """Read named attributes and convert frames to canonical points."""
        requested = list(names)

        try:
            answer = self._transport().call("screen.attrs", {"handle": handle, "names": requested})
        except OSError:
            self.last_error = 1
            return {name: None for name in requested}

        if not isinstance(answer, dict):
            self.last_error = 1
            return {name: None for name in requested}

        result: dict[str, object] = {}
        failed = False

        for name in requested:
            try:
                result[name] = self._convert(name, answer.get(name))
            except (OSError, ValueError):
                result[name] = None
                failed = True

        self.last_error = 1 if failed else 0

        return result

    def attr(self, handle: object, name: str) -> object:
        """Read one attribute as a plain value."""
        return self.attrs(handle, [name]).get(name)

    def attr_raw(self, handle: object, name: str) -> object:
        """Read one raw attribute and convert frames to canonical points."""
        try:
            answer = self._transport().call("screen.attr_raw", {"handle": handle, "name": name})
        except OSError:
            self.last_error = 1
            return None

        try:
            converted = self._convert(name, answer)
        except (OSError, ValueError):
            self.last_error = 1
            return None

        self.last_error = 0

        return converted

    def set_attr(self, handle: object, name: str, value: object) -> int:
        """Set one attribute and return the native status code."""
        try:
            answer = self._transport().call("screen.set_attr", {"handle": handle, "name": name, "value": value})
        except OSError:
            self.last_error = 1
            return 1

        if isinstance(answer, bool) or not isinstance(answer, int):
            self.last_error = 1
            return 1

        self.last_error = 0

        return answer

    def perform(self, handle: object, action: str) -> int:
        """Perform one action and return the native status code."""
        try:
            answer = self._transport().call("screen.perform", {"handle": handle, "action": action})
        except OSError:
            self.last_error = 1
            return 1

        if isinstance(answer, bool) or not isinstance(answer, int):
            self.last_error = 1
            return 1

        self.last_error = 0

        return answer

    def action_names(self, handle: object) -> list[str]:
        """Return the actions the element supports."""
        try:
            answer = self._transport().call("screen.actions", {"handle": handle})
        except OSError:
            self.last_error = 1
            return []

        if not isinstance(answer, list) or any(not isinstance(name, str) for name in answer):
            self.last_error = 1
            return []

        self.last_error = 0

        return list(answer)

    def app_element(self, pid: int) -> int | None:
        """Return the root handle of an app, or None."""
        try:
            answer = self._transport().call("screen.app_element", {"pid": pid})
        except OSError:
            self.last_error = 1
            return None

        if isinstance(answer, bool) or not isinstance(answer, int):
            self.last_error = 1
            return None

        self.last_error = 0

        return answer

    def pid_of(self, handle: object) -> int | None:
        """Return the process id that owns a handle, or None."""
        try:
            answer = self._transport().call("screen.pid_of", {"handle": handle})
        except OSError:
            self.last_error = 1
            return None

        if isinstance(answer, bool) or not isinstance(answer, int):
            self.last_error = 1
            return None

        self.last_error = 0

        return answer

    def element_at(self, app_handle: object, x: float, y: float) -> int | None:
        """Return the element handle of an app at a canonical screen point."""
        try:
            pixel_x, pixel_y = self._load_desktop().to_pixels(float(x), float(y))
            answer = self._transport().call(
                "screen.element_at",
                {"handle": app_handle, "x": pixel_x, "y": pixel_y},
            )
        except (OSError, ValueError, TypeError):
            self.last_error = 1
            return None

        if isinstance(answer, bool) or not isinstance(answer, int):
            self.last_error = 1
            return None

        self.last_error = 0

        return answer


class WindowsActions:
    def __init__(self, accessibility: WindowsAccessibility) -> None:
        self._accessibility = accessibility

    def AXUIElementPerformAction(self, handle: object, action: str) -> int:
        """Perform an accessibility action and return its status code."""
        return self._accessibility.perform(handle, action)

    def AXUIElementCopyActionNames(self, handle: object, output: object) -> tuple[int, list[str]]:
        """Return the action names of an element as (error, names)."""
        names = self._accessibility.action_names(handle)

        if names:
            return 0, names

        return 1, []

    def AXUIElementCopyAttributeValue(
        self, handle: object, name: str, output: object
    ) -> tuple[int, object]:
        """Return one raw attribute as (error, value)."""
        value = self._accessibility.attr_raw(handle, name)

        if value is None:
            return 1, None

        return 0, value

    def AXUIElementCopyElementAtPosition(
        self, application: object, x: float, y: float, output: object
    ) -> tuple[int, object]:
        """Return the element at a canonical point as (error, element)."""
        element = self._accessibility.element_at(application, x, y)

        if element is None:
            return 1, None

        return 0, element


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _numbers(value: object, count: int) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != count:
        return None

    numbers: list[float] = []

    for entry in value:
        if isinstance(entry, bool) or not isinstance(entry, (int, float)):
            return None

        number = float(entry)

        if not math.isfinite(number):
            return None

        numbers.append(number)

    return numbers
