from __future__ import annotations

import time
from collections.abc import Mapping

from runtime.host.base import DEFAULT_CLICK_SETTLE_SECONDS, ShouldStop

from .bridge import Bridge, Transport
from .geometry import Desktop
from .keys import press_keys

TYPE_CHUNK_CHARACTERS = 16
TYPE_DELAY_SECONDS = 0.004
PRESS_HOLD_SECONDS = 0.01
CLICK_HOLD_SECONDS = 0.02
CLICK_SETTLE_SECONDS = 0.04
GLIDE_STEPS = 14
DRAG_STEPS = 24
DRAG_HOLD_START_SECONDS = 0.15
DRAG_HOLD_END_SECONDS = 0.3
WHEEL_DELTA = 120
WHEEL_PIXELS_PER_NOTCH = 50.0


def wheel_units(dy: float) -> int:
    """Convert a wheel distance in pixels to Windows wheel units."""
    if dy == 0:
        return 0

    notches = round(abs(dy) / WHEEL_PIXELS_PER_NOTCH)

    if notches == 0:
        notches = 1

    sign = 1 if dy > 0 else -1

    return sign * notches * WHEEL_DELTA


class WindowsInput:
    def __init__(self, bridge: Transport | None = None, desktop: Desktop | None = None) -> None:
        self._bridge = bridge
        self._desktop = desktop

    def press(self, combo: str, should_stop: ShouldStop | None = None) -> bool:
        """Press and release a key combo; False when stopped before sending it."""
        if should_stop is not None and should_stop():
            return False

        keys = press_keys(combo, self._resolve_key)
        transport = self._transport()
        pressed: list[int] = []

        try:
            for virtual_key in keys:
                transport.call("input.key", {"vk": virtual_key, "down": True})
                pressed.append(virtual_key)

            time.sleep(PRESS_HOLD_SECONDS)
        finally:
            for virtual_key in reversed(pressed):
                transport.call("input.key", {"vk": virtual_key, "down": False})

        return True

    def type_text(self, text: str, should_stop: ShouldStop | None = None) -> bool:
        """Type text in chunks and return False when stopped between chunks."""
        chunks = [
            text[index:index + TYPE_CHUNK_CHARACTERS]
            for index in range(0, len(text), TYPE_CHUNK_CHARACTERS)
        ]
        transport = self._transport()

        for index, chunk in enumerate(chunks):
            if should_stop is not None and should_stop():
                return False

            transport.call("input.text", {"text": chunk})

            if index < len(chunks) - 1:
                time.sleep(TYPE_DELAY_SECONDS)

        return True

    def click(
        self,
        x: float,
        y: float,
        count: int = 1,
        should_stop: ShouldStop | None = None,
        button: str = "left",
        settle_s: float = DEFAULT_CLICK_SETTLE_SECONDS,
    ) -> bool:
        """Click at a canonical point and return False when stopped."""
        desktop = self._load_desktop()
        pixel_x, pixel_y = desktop.to_pixels(x, y)
        transport = self._transport()

        for index in range(count):
            if should_stop is not None and should_stop():
                return False

            transport.call("input.move", {"x": pixel_x, "y": pixel_y})
            transport.call("input.button", {"button": button, "down": True})
            time.sleep(CLICK_HOLD_SECONDS)
            transport.call("input.button", {"button": button, "down": False})

            if should_stop is not None and should_stop():
                return False

            if index < count - 1:
                pause = settle_s if settle_s > 0 else CLICK_SETTLE_SECONDS
                time.sleep(pause)

        return True

    def glide_to(
        self,
        x: float,
        y: float,
        ms: int = 180,
        should_stop: ShouldStop | None = None,
    ) -> bool:
        """Move the pointer to a canonical point along an eased path."""
        desktop = self._load_desktop()
        start_x, start_y = self.pointer_position()

        if abs(x - start_x) + abs(y - start_y) < 3:
            return True

        transport = self._transport()
        step_seconds = ms / 1000 / GLIDE_STEPS

        for step in range(1, GLIDE_STEPS + 1):
            if should_stop is not None and should_stop():
                return False

            progress = _ease(step / GLIDE_STEPS)
            current_x = start_x + (x - start_x) * progress
            current_y = start_y + (y - start_y) * progress
            pixel_x, pixel_y = desktop.to_pixels(current_x, current_y)
            transport.call("input.move", {"x": pixel_x, "y": pixel_y})
            time.sleep(step_seconds)

        return True

    def drag(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        ms: int = 350,
        should_stop: ShouldStop | None = None,
    ) -> bool:
        """Press at the start point, move with the button held and release at the end."""
        if should_stop is not None and should_stop():
            return False

        desktop = self._load_desktop()
        transport = self._transport()
        start_x, start_y = desktop.to_pixels(x1, y1)
        transport.call("input.move", {"x": start_x, "y": start_y})
        transport.call("input.button", {"button": "left", "down": True})

        try:
            is_complete = _drag_steps(
                transport,
                desktop,
                (x1, y1, x2, y2),
                ms,
                should_stop,
            )
        finally:
            transport.call("input.button", {"button": "left", "down": False})

        return is_complete

    def wheel(self, dy: float, should_stop: ShouldStop | None = None) -> None:
        """Send one wheel turn in the direction and distance of `dy` pixels."""
        if should_stop is not None and should_stop():
            return

        units = wheel_units(dy)

        if units == 0:
            return

        self._transport().call("input.wheel", {"amount": units})

    def move_pointer(self, x: float, y: float) -> None:
        """Put the pointer at a canonical point at once."""
        desktop = self._load_desktop()
        pixel_x, pixel_y = desktop.to_pixels(x, y)
        self._transport().call("input.move", {"x": pixel_x, "y": pixel_y})

    def screen_height(self) -> float:
        """The height of the virtual desktop in canonical points."""
        try:
            desktop = self._load_desktop()
        except (OSError, ValueError):
            return 0.0

        return float(desktop.virtual[3] / desktop.scale)

    def pointer_position(self) -> tuple[float, float]:
        """Read the pointer position in canonical points."""
        desktop = self._load_desktop()
        answer = self._transport().call("input.pointer", {})

        if not isinstance(answer, Mapping):
            raise OSError("the native pointer answer is not an object")

        return desktop.to_points(_integer(answer, "x"), _integer(answer, "y"))

    def release_modifiers(self) -> None:
        """Release held modifiers and mouse buttons in the native bridge."""
        self._transport().call("input.release", {})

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

    def _resolve_key(self, character: str) -> Mapping[str, object]:
        answer = self._transport().call("input.resolve_key", {"character": character})

        if not isinstance(answer, Mapping):
            raise OSError("the native key answer is not an object")

        return answer


def _drag_steps(
    transport: Transport,
    desktop: Desktop,
    points: tuple[float, float, float, float],
    ms: int,
    should_stop: ShouldStop | None,
) -> bool:
    x1, y1, x2, y2 = points
    step_seconds = ms / 1000 / DRAG_STEPS
    time.sleep(DRAG_HOLD_START_SECONDS)

    for step in range(1, DRAG_STEPS + 1):
        if should_stop is not None and should_stop():
            return False

        progress = _ease(step / DRAG_STEPS)
        current_x = x1 + (x2 - x1) * progress
        current_y = y1 + (y2 - y1) * progress
        pixel_x, pixel_y = desktop.to_pixels(current_x, current_y)
        transport.call("input.move", {"x": pixel_x, "y": pixel_y})
        time.sleep(step_seconds)

    time.sleep(DRAG_HOLD_END_SECONDS)

    return True


def _ease(progress: float) -> float:
    return progress * progress * (3 - 2 * progress)


def _integer(answer: Mapping[str, object], name: str) -> int:
    value = answer.get(name)

    if isinstance(value, bool) or not isinstance(value, int):
        raise OSError(f"the native answer has no integer {name}")

    return value
