from __future__ import annotations

import base64
import math
from collections.abc import Mapping, Sequence
from typing import Any

from runtime.host import crop
from runtime.host.levels import UI_LEVEL

from .bridge import Bridge, Transport
from .geometry import Desktop
from .picture import PillowGraphics, pointer_fitted_picture, pointer_picture

MAXIMUM_DIMENSION = 16384
MAXIMUM_WINDOW_NUMBER = (1 << 63) - 1


class WindowsPixels:
    def __init__(self, bridge: Transport | None = None, desktop: Desktop | None = None) -> None:
        self._bridge = bridge
        self._desktop = desktop
        self._frames: dict[int, list[float]] = {}

    def available(self) -> bool:
        """Return whether this process may look at the screen."""
        return True

    def window_of(self, pid: int) -> tuple[int, list[float]] | None:
        """Return the window number and point frame of the frontmost window of a process."""
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return None

        try:
            answer = self._transport().call("pixels.window", {"pid": pid})

            if not isinstance(answer, Mapping):
                return None

            window = answer.get("window")
            frame = _frame(answer.get("frame"))

            if not _is_window(window) or frame is None or frame[2] <= 0 or frame[3] <= 0:
                return None

            points = self._load_desktop().rect_to_points(frame)
            self._frames[window] = points

            return window, points
        except Exception:  # noqa: BLE001  a screen read must never raise
            return None

    def grab(self, pid: int) -> tuple[Any, list[float] | None]:
        """Return the window image and its point frame, or (None, None)."""
        selected = self.window_of(pid)

        if selected is None:
            return None, None

        number, frame = selected
        image = self.grab_window(number)

        if image is None:
            return None, None

        return image, frame

    def grab_window(self, window_number: int, part: list[float] | None = None) -> object | None:
        """Capture one window, or only a part of it in screen points."""
        if not _is_window(window_number):
            return None

        try:
            frame = self._window_frame(window_number) if part is not None else None

            if part is not None and frame is None:
                return None

            image = self._capture(window_number)

            if image is None or part is None:
                return image

            cropped = crop.crop_in_points(image, frame, part, graphics=PillowGraphics())

            return cropped.image if cropped is not None else None
        except Exception:  # noqa: BLE001  a screen read must never raise
            return None

    def read_text(self, image: Any, languages: Sequence[str] | None = None, min_confidence: float = 0.4,
                  max_words_per_line: int = 8, level: str = UI_LEVEL) -> list[tuple[str, list[float]]]:
        """Read normalized text lines from an image with Windows OCR."""
        try:
            pixels, width, height = _bgra_bytes(image)
            encoded = base64.b64encode(pixels).decode("ascii")
            answer = self._transport().call(
                "pixels.ocr",
                {"bgra": encoded, "width": width, "height": height},
            )

            return _lines_from_answer(answer)
        except Exception:  # noqa: BLE001  a screen read must never raise
            return []

    def recognize_lines(self, encoded: bytes) -> list[tuple[str, list[float]]]:
        """Read whole text lines from a previously authorized encoded image."""
        if not isinstance(encoded, (bytes, bytearray)):
            return []

        try:
            data = base64.b64encode(bytes(encoded)).decode("ascii")
            answer = self._transport().call("pixels.ocr_encoded", {"data": data})

            return _lines_from_answer(answer)
        except Exception:  # noqa: BLE001  a screen read must never raise
            return []

    def pointer_picture(self, image: object, frame: list[float], size: tuple[int, int]) -> object | None:
        """Crop and scale a window image to point size."""
        return pointer_picture(image, frame, size)

    def pointer_fitted_picture(self, image: object, frame: list[float],
                               size: tuple[int, int]) -> object | None:
        """Draw the whole window at `size` when the backing matches the point frame."""
        return pointer_fitted_picture(image, frame, size)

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

    def _window_frame(self, window_number: int) -> list[float] | None:
        cached = self._frames.get(window_number)

        if cached is not None:
            return cached

        answer = self._transport().call("pixels.frame", {"window": window_number})

        if not isinstance(answer, Mapping):
            return None

        frame = _frame(answer.get("frame"))

        if frame is None or frame[2] <= 0 or frame[3] <= 0:
            return None

        points = self._load_desktop().rect_to_points(frame)
        self._frames[window_number] = points

        return points

    def _capture(self, window_number: int) -> object | None:
        answer = self._transport().call("pixels.grab", {"window": window_number})

        if not isinstance(answer, Mapping):
            return None

        width = answer.get("width")
        height = answer.get("height")
        encoded = answer.get("bgra")

        if not _is_dimension(width) or not _is_dimension(height) or not isinstance(encoded, str):
            return None

        try:
            pixels = base64.b64decode(encoded, validate=True)
        except ValueError:
            return None

        if len(pixels) != width * height * 4:
            return None

        return _image_from_bgra(pixels, width, height)


def _image_from_bgra(pixels: bytes, width: int, height: int) -> object:
    from PIL import Image

    return Image.frombuffer("RGBA", (width, height), pixels, "raw", "BGRA", 0, 1).convert("RGB")


def _bgra_bytes(image: object) -> tuple[bytes, int, int]:
    rgba = image.convert("RGBA")
    width, height = rgba.size

    if not _is_dimension(width) or not _is_dimension(height):
        raise ValueError("the image has an invalid size")

    return rgba.tobytes("raw", "BGRA"), width, height


def _lines_from_answer(answer: object) -> list[tuple[str, list[float]]]:
    if not isinstance(answer, Mapping):
        return []

    entries = answer.get("lines")

    if not isinstance(entries, list):
        return []

    lines: list[tuple[str, list[float]]] = []

    for entry in entries:
        if not isinstance(entry, Mapping):
            continue

        text = entry.get("text")
        box = _frame(entry.get("box"))

        if isinstance(text, str) and box is not None:
            lines.append((text, box))

    return lines


def _frame(value: object) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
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


def _is_window(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and 0 < value <= MAXIMUM_WINDOW_NUMBER


def _is_dimension(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and 0 < value <= MAXIMUM_DIMENSION
