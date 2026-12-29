from __future__ import annotations

from ..desktopstate.guard import recorded_revision
from ..snapshot import Snapshot
from .words import AwaitedWords

INCOMPLETE = ("error", "truncated", "unread", "failed", "depth_capped", "children_dropped")


def has_row(snapshot: Snapshot, name: str) -> bool:
    """Keep ambiguous names on the row path even when no status could be read."""
    if name in snapshot.row_names or name in snapshot.duplicate_row_names:
        return True

    return any(row and row[0].casefold() == name for row in snapshot.status_rows)


def is_complete(snapshot: Snapshot) -> bool:
    """Only a complete, stable read can show disappearance or a unique match."""
    recorded = recorded_revision(snapshot)
    window = snapshot.stats.get("window") or {}

    if (recorded and recorded.is_stale) or snapshot.stats.get("error"):
        return False

    return not any(window.get(key) for key in INCOMPLETE)


def initial_status(snapshot: Snapshot, words: AwaitedWords) -> list[str] | None:
    """Return matching cells, an empty list before the event, or None if the row is ambiguous."""
    if words.row is None:
        return None

    name, status = words.row
    cells = _cells(snapshot, name)
    if not cells:
        return None

    if words.is_comparison:
        reached = words.threshold.satisfied(cells) if words.threshold else None
        if reached is None:
            return None
        return [" ".join((name, *cells))] if reached else []

    return [f"{name} {status}"] if status in cells else []


def changed_status(before: Snapshot, now: Snapshot, words: AwaitedWords) -> str | None:
    """Require one new status and no other changes in a uniquely named visible row."""
    if words.row is None:
        return None

    name, status = words.row
    previous = _cells(before, name)
    current = _cells(now, name)
    if not previous or len(previous) != len(current):
        return None

    changes = [(old, new) for old, new in zip(previous, current, strict=True) if old != new]
    if len(changes) != 1:
        return None

    if words.threshold:
        if words.threshold.satisfied(previous) is not False or not words.threshold.satisfied(current):
            return None
        return f"{name} {changes[0][1]}"

    if words.is_comparison or status in previous or changes[0][1] != status:
        return None

    return f"{name} {status}"


def _cells(snapshot: Snapshot, name: str) -> tuple[str, ...]:
    if not snapshot.binding or snapshot.binding.multiple_pages or name in snapshot.duplicate_row_names:
        return ()
    if snapshot.dialog or snapshot.context_menu or snapshot.scope:
        return ()

    matches = [row for row in snapshot.status_rows if row and row[0].casefold() == name]
    if len(matches) != 1 or not all(matches[0]):
        return ()

    return tuple(cell.casefold() for cell in matches[0][1:])
