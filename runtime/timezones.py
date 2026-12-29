from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from functools import cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .lang import available, document, fold

_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_UNKNOWN = re.compile(r"(?:[A-Z]{2,5}\b|[A-Za-z_]+/|[+-]\d)")


@cache
def _calendars() -> list[dict]:
    return [document(lang)["calendar"] for lang in available() if "calendar" in document(lang)]


@cache
def _names() -> dict[str, str]:
    return {fold(alias): key for pack in _calendars() for key, aliases in pack["zones"].items()
            for alias in [key, *aliases]}


def zone(suffix: str) -> str | None:
    """Recognize configured names only, rejecting unknown abbreviations and partial offsets."""
    text = suffix.strip()
    for alias, key in _names().items():
        if re.match(rf"{re.escape(alias)}(?![\w/+-])", fold(text)):
            return key

    return None if _UNKNOWN.match(text) else ""


def _dates(text: str) -> set[date]:
    dates = {date.fromisoformat(item) for item in _ISO.findall(text)}
    for calendar in _calendars():
        months = {month: number for key in ("months", "full_months")
                  for number, month in enumerate(calendar[key], 1)}
        for match in re.finditer(calendar["date"], fold(text)):
            if month := months.get(match["month"]):
                dates.add(date(int(match["year"]), month, int(match["day"])))

    return dates


def _instant(day: date, seconds: int, location: tzinfo) -> datetime:
    local = datetime.combine(day, time(), location) + timedelta(seconds=seconds)
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        raise ValueError("ambiguous or nonexistent local time")

    return local.astimezone(UTC)


@dataclass(frozen=True)
class Calendar:
    destination: str | None = ""
    requested: str = ""

    def difference(self, clock: str, dates: list[str], times: tuple[int, int]) -> int | None:
        """Compare wall times on a known calendar without consulting the host clock."""
        if self.destination is None or self.destination and not clock:
            return None

        try:
            days = _dates("\n".join(dates))
            requested = _dates(self.requested)
            if len(days) != 1 or len(requested) > 1:
                return None

            source = ZoneInfo(clock) if clock else UTC
            destination = ZoneInfo(self.destination) if self.destination else source
            now = _instant(days.pop(), times[0], source)
            day = requested.pop() if requested else now.astimezone(destination).date()
            target = _instant(day, times[1], destination)
            return int((target - now).total_seconds())
        except (ValueError, OverflowError, ZoneInfoNotFoundError):
            return None

    def needs_date(self, clock: str) -> bool:
        """Require a calendar for conversions or for explicit dates in the instruction."""
        try:
            return bool(_dates(self.requested) or clock and self.destination and clock != self.destination)
        except ValueError:
            return True
