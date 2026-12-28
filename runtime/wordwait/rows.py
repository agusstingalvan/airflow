from __future__ import annotations

from ..snapshot import Snapshot

INCOMPLETE = ("error", "truncated", "unread", "failed", "depth_capped", "children_dropped")


def has_row(snapshot: Snapshot, name: str) -> bool:
    """Keep ambiguous names on the row path even when no status could be read."""
    return name in snapshot.duplicate_row_names or any(label.casefold() == name for label, _ in snapshot.status_rows)


def changed_status(before: Snapshot, now: Snapshot, expected: tuple[str, str]) -> str | None:
    """Require a unique, unchanged name and an exact new status in the same visible row."""
    name, status = expected
    previous = _status(before, name)
    if not previous or previous.casefold() == status:
        return None

    current = _status(now, name)
    if current and current.casefold() == status:
        return f"{name} {current}"

    return None


def _status(snapshot: Snapshot, name: str) -> str | None:
    if snapshot.binding is None or snapshot.dialog or snapshot.context_menu or snapshot.scope:
        return None

    window = snapshot.stats.get("window") or {}
    if name in snapshot.duplicate_row_names or any(window.get(key) for key in INCOMPLETE):
        return None

    matches = [state for label, state in snapshot.status_rows if label.casefold() == name]
    return matches[0] if len(matches) == 1 else None
