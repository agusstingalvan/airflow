from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from .timezones import Calendar, zone

LEFT = "By the clock on the screen, {seconds} s are left until {hour}."
PASSED = "By the clock on the screen, {hour} passed {seconds} s ago."
FAR_SECONDS = 600
MOST_DRIFT_SECONDS = 2.0
HALF_DAY_SECONDS = 43200
DAY_SECONDS = 2 * HALF_DAY_SECONDS

_HOUR = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s?([ap])\.?\s?m\b\.?|\b)(?!:\d)", re.IGNORECASE)
_CLOCK = re.compile(r"\d{1,2}:\d{2}:\d{2}(?:\s?[ap]\.?\s?m\.?)?(?:\s[A-Z]{2,4})?", re.IGNORECASE)


@dataclass(frozen=True)
class ClockTime:
    seconds: int
    full_day: bool

    def period_with(self, other: ClockTime) -> int:
        """Use the full day whenever both readings identify their half of the day."""
        return DAY_SECONDS if self.full_day and other.full_day else HALF_DAY_SECONDS


@dataclass(frozen=True)
class Reading:
    shown: ClockTime
    read_at_s: float
    difference: int | None = None


class Deadline:
    def __init__(self, clock: Callable[[], float]) -> None:
        """Count the seconds to the hour that a request names, by a clock that the screen shows."""
        self._clock = clock
        self._calendar = Calendar()
        self._hour = ""
        self._target: ClockTime | None = None
        self._first: dict[str, Reading] = {}
        self._ticking: Reading | None = None
        self._ticking_label: str | None = None

    def begin(self, said: str) -> None:
        """Keep one unambiguous hour and its original calendar context."""
        hours = {(match[0], zone(said[match.end():])) for match in _HOUR.finditer(said)}
        self._hour, location = hours.pop() if len(hours) == 1 else ("", None)
        self._calendar = Calendar(location, said)
        self._target = _clock_time(self._hour) if location is not None else None
        self._first.clear()
        self._ticking = self._ticking_label = None

    def see(self, texts: list[str]) -> None:
        """Find a clock in one more read: an hour under the same words that went on as much as the time did."""
        if self._target is None:
            return

        clocks = [(label, text) for label, text in zip(["", *texts], texts, strict=False) if _CLOCK.fullmatch(text)]
        if not clocks:
            return
        if len(clocks) != 1:
            self._clear()
            return

        label, text = clocks[0]
        matched = _HOUR.match(text)
        location = zone(text[matched.end():]) if matched else None
        shown = _clock_time(text)
        if not shown or location is None:
            self._clear()
            return

        difference = None
        if self._calendar.needs_date(location):
            difference = self._calendar.difference(location, texts, (shown.seconds, self._target.seconds))
            if difference is None or not self._target.full_day or not (shown.full_day or text.startswith("0")):
                self._clear()
                return
        self._observe(f"{label}|{location}", Reading(shown, self._clock(), difference))

    def _clear(self) -> None:
        self._first.clear()
        self._ticking = self._ticking_label = None

    def _observe(self, label: str, reading: Reading) -> None:
        if label != self._ticking_label:
            self._ticking = None
        first = self._first.setdefault(label, reading)
        if _went_on_with_the_time(first, reading):
            self._ticking, self._ticking_label = reading, label
        elif label == self._ticking_label:
            self._ticking = None
            self._first[label] = reading

    def note(self) -> str:
        """The seconds to the hour or since it, for the planner, or an empty text when it is far or unknown."""
        remaining = self.remaining()
        if remaining is None:
            return ""

        left = round(remaining)
        return (LEFT if left >= 0 else PASSED).format(seconds=abs(left), hour=self._hour)

    def remaining(self) -> float | None:
        """Return a signed nearby duration only after verifying the screen clock."""
        if self._ticking is None or self._target is None:
            return None

        elapsed = self._clock() - self._ticking.read_at_s
        left = self._ticking.difference
        if left is None:
            period = self._target.period_with(self._ticking.shown)
            left = self._target.seconds - self._ticking.shown.seconds
            left = (left + period // 2) % period - period // 2

        return left - elapsed if abs(left - elapsed) <= FAR_SECONDS else None


def _went_on_with_the_time(first: Reading, latest: Reading) -> bool:
    period = latest.shown.period_with(first.shown)
    shown = (latest.shown.seconds - first.shown.seconds) % period

    return shown > 0 and abs(shown - (latest.read_at_s - first.read_at_s)) <= MOST_DRIFT_SECONDS


def _clock_time(text: str) -> ClockTime | None:
    match = _HOUR.match(text)
    if not match:
        return None

    hours, minutes, seconds = int(match[1]), int(match[2]), int(match[3] or 0)
    suffix = match[4]
    if minutes >= 60 or seconds >= 60 or hours >= 24 or (suffix and not 1 <= hours <= 12):
        return None

    full_day = bool(suffix) or not 1 <= hours <= 12
    if suffix:
        hours = hours % 12 + (12 if suffix.lower() == "p" else 0)

    return ClockTime(hours * 3600 + minutes * 60 + seconds, full_day)
