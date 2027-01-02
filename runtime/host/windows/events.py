from __future__ import annotations

from collections.abc import Mapping

from .bridge import Bridge, Transport
from .geometry import Desktop
from .input import wheel_units
from .keys import KeyError_, press_keys

KEY_EVENT = "events.key"
TEXT_EVENT = "events.text"
CLICK_EVENT = "events.click"
WHEEL_EVENT = "events.wheel"


class WindowsEvents:
    def __init__(self, bridge: Transport | None = None, desktop: Desktop | None = None) -> None:
        self._bridge = bridge
        self._desktop = desktop

    def press(self, combo: str, pid: int) -> bool:
        """Press a key combo for one process; True when every key was posted."""
        try:
            keys = press_keys(combo, self._resolve_key)
        except (KeyError_, OSError):
            return False

        transport = self._transport()
        pressed: list[int] = []
        is_complete = True

        try:
            for virtual_key in keys:
                if not self._post_key(transport, pid, (virtual_key, True)):
                    is_complete = False
                    break
                pressed.append(virtual_key)
        except OSError:
            is_complete = False

        for virtual_key in reversed(pressed):
            try:
                is_complete = self._post_key(transport, pid, (virtual_key, False)) and is_complete
            except OSError:
                is_complete = False

        return is_complete

    def type_text(self, text: str, pid: int) -> bool:
        """Type text for one process; True when it was posted."""
        return self._post(TEXT_EVENT, {"pid": pid, "text": text})

    def click(self, x: float, y: float, pid: int, count: int = 1, button: str = "left") -> bool:
        """Click at a point for one process, never the session stream; True when posted."""
        try:
            desktop = self._load_desktop()
        except (OSError, ValueError):
            return False

        pixel_x, pixel_y = desktop.to_pixels(x, y)

        return self._post(
            CLICK_EVENT,
            {"pid": pid, "x": pixel_x, "y": pixel_y, "button": button, "count": count},
        )

    def wheel(self, dy: float, pid: int) -> bool:
        """Turn the wheel for one process in small steps; True when posted."""
        units = wheel_units(dy)

        if units == 0:
            return False

        return self._post(WHEEL_EVENT, {"pid": pid, "amount": units})

    def screen_height(self) -> float:
        """The height of the virtual desktop in canonical points."""
        try:
            desktop = self._load_desktop()
        except (OSError, ValueError):
            return 0.0

        return float(desktop.virtual[3] / desktop.scale)

    def _post(self, operation: str, payload: dict[str, object]) -> bool:
        try:
            return self._transport().call(operation, payload) is True
        except OSError:
            return False

    def _post_key(self, transport: Transport, pid: int, key: tuple[int, bool]) -> bool:
        virtual_key, is_down = key
        answer = transport.call(KEY_EVENT, {"pid": pid, "vk": virtual_key, "down": is_down})

        return answer is True

    def _resolve_key(self, character: str) -> Mapping[str, object]:
        answer = self._transport().call("input.resolve_key", {"character": character})

        if not isinstance(answer, Mapping):
            raise OSError("the native key answer is not an object")

        return answer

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
