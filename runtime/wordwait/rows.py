from __future__ import annotations

from ..revision import is_same_window
from ..snapshot import Snapshot
from .reads import is_complete
from .words import AwaitedWords


def has_row(snapshot: Snapshot, name: str) -> bool:
    """Keep ambiguous names on the row path even when no status could be read."""
    if name in snapshot.row_names or name in snapshot.duplicate_row_names:
        return True

    return any(row and row[0].casefold() == name for row in snapshot.status_rows)


def initial_status(snapshot: Snapshot, words: AwaitedWords) -> list[str] | None:
    """Return matching cells, an empty list before the event, or None if the row is ambiguous."""
    if words.row is None:
        return None

    name, status = words.row
    if words.column:
        value = named_cells(snapshot, name).get(words.column)
        cells = (value,) if value else ()
    else:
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
    if words.column:
        return _crossing(before, now, words)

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


def named_cells(snapshot: Snapshot, name: str) -> dict[str, str]:
    """Match a unique visible row with complete, unambiguous headings from its own table."""
    headings = snapshot.row_headings.get(name, ())
    if not headings or not all(headings) or len(set(headings)) != len(headings):
        return {}

    cells = _cells(snapshot, name)
    if not cells or len(cells) + 1 != len(headings) or not is_complete(snapshot, snapshot):
        return {}

    return dict(zip(headings[1:], cells, strict=True))


def _crossing(before: Snapshot, now: Snapshot, words: AwaitedWords) -> str | None:
    if not words.row or not words.threshold or not is_same_window(before, now) or not is_complete(now, before):
        return None

    name, _ = words.row
    previous, current = named_cells(before, name), named_cells(now, name)
    old, new = previous.pop(words.column, None), current.pop(words.column, None)
    if not old or not new or previous != current or before.row_headings[name][0] != now.row_headings[name][0]:
        return None
    if words.threshold.satisfied((old,)) is not False or not words.threshold.satisfied((new,)):
        return None

    return f"{name} {words.column} {new}"
