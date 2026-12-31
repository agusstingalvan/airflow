from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Monitor:
    rect: tuple[float, float, float, float]
    work: tuple[float, float, float, float]
    scale: float
    primary: bool


@dataclass(frozen=True)
class Desktop:
    """The desktop in physical pixels and canonical global points.

    Canonical host points are physical pixels divided by the primary monitor's scale, with the
    origin at the virtual screen origin (which can be negative) and Y pointing down. One global
    factor keeps the round trip exact across monitors with different DPI scales.
    """

    monitors: tuple[Monitor, ...]
    virtual: tuple[float, float, float, float]
    scale: float

    @classmethod
    def from_answer(cls, answer: object) -> Desktop:
        """Build a desktop from the native `system.monitors` answer.

        Raises:
            ValueError: The answer is malformed or carries an invalid monitor.
        """
        if not isinstance(answer, dict):
            raise ValueError("desktop answer must be an object")

        if "virtual" not in answer or "monitors" not in answer:
            raise ValueError("desktop answer needs virtual and monitors")

        virtual = _rect(answer["virtual"])
        raw_monitors = answer["monitors"]

        if not isinstance(raw_monitors, (list, tuple)) or not raw_monitors:
            raise ValueError("desktop answer needs at least one monitor")

        monitors = tuple(_monitor(raw) for raw in raw_monitors)
        scale = next((monitor.scale for monitor in monitors if monitor.primary), monitors[0].scale)

        return cls(monitors=monitors, virtual=virtual, scale=scale)

    def to_pixels(self, x: float, y: float) -> tuple[int, int]:
        """Convert a canonical point to physical screen pixels."""
        origin_x, origin_y, _, _ = self.virtual

        return round(x * self.scale + origin_x), round(y * self.scale + origin_y)

    def to_points(self, pixel_x: float, pixel_y: float) -> tuple[float, float]:
        """Convert physical screen pixels to a canonical point."""
        origin_x, origin_y, _, _ = self.virtual

        return (pixel_x - origin_x) / self.scale, (pixel_y - origin_y) / self.scale

    def rect_to_points(self, rect: Sequence[float]) -> list[float]:
        """Convert a physical pixel rectangle to canonical points."""
        origin_x, origin_y, _, _ = self.virtual
        x, y, width, height = rect

        return [
            (x - origin_x) / self.scale,
            (y - origin_y) / self.scale,
            width / self.scale,
            height / self.scale,
        ]

    def rect_to_pixels(self, rect: Sequence[float]) -> list[int]:
        """Convert a canonical point rectangle to physical pixel integers."""
        origin_x, origin_y, _, _ = self.virtual
        x, y, width, height = rect

        return [
            round(x * self.scale + origin_x),
            round(y * self.scale + origin_y),
            round(width * self.scale),
            round(height * self.scale),
        ]


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("desktop number is not numeric")

    number = float(value)

    if not math.isfinite(number):
        raise ValueError("desktop number must be finite")

    return number


def _rect(value: object) -> tuple[float, float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("desktop rect needs four numbers")

    x, y, width, height = value

    return _number(x), _number(y), _number(width), _number(height)


def _monitor(raw: object) -> Monitor:
    if not isinstance(raw, dict):
        raise ValueError("monitor must be an object")

    for key in ("rect", "work", "scale", "primary"):
        if key not in raw:
            raise ValueError(f"monitor is missing {key}")

    scale = _number(raw["scale"])

    if scale <= 0:
        raise ValueError("monitor scale must be positive")

    primary = raw["primary"]

    if not isinstance(primary, bool):
        raise ValueError("monitor primary must be a boolean")

    return Monitor(
        rect=_rect(raw["rect"]),
        work=_rect(raw["work"]),
        scale=scale,
        primary=primary,
    )
