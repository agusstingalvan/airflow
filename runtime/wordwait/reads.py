from __future__ import annotations

from ..desktopstate.guard import recorded_revision
from ..snapshot import Snapshot

INCOMPLETE = ("error", "truncated", "unread", "failed", "depth_capped", "children_dropped")


def _is_full(snapshot: Snapshot) -> bool:
    if snapshot.binding and snapshot.binding.multiple_pages:
        return False

    window = snapshot.stats.get("window") or {}

    return not snapshot.stats.get("error") and not any(window.get(key) for key in INCOMPLETE)


def is_stale(snapshot: Snapshot) -> bool:
    """Whether the observed window changed during the read."""
    recorded = recorded_revision(snapshot)

    return recorded is not None and recorded.is_stale


def can_refresh(snapshot: Snapshot) -> bool:
    """Retry only a full read of an identified window that changed while observed."""
    recorded = recorded_revision(snapshot)
    if not recorded or not recorded.is_stale or not snapshot.binding or snapshot.binding.window is None:
        return False

    return recorded.token.pid == snapshot.app.get("pid") and _is_full(snapshot)


def is_complete(snapshot: Snapshot, before: Snapshot) -> bool:
    """Keep revision evidence mandatory when the wait began under observation."""
    if not _is_full(snapshot):
        return False

    recorded = recorded_revision(snapshot)
    if recorded is None:
        return recorded_revision(before) is None

    return not recorded.is_stale and recorded.token.pid == snapshot.app.get("pid")
