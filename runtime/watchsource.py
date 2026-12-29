from __future__ import annotations

from .actions import Action
from .sightings import wording
from .snapshot import Snapshot
from .wordwait.words import words_of

RECHECK_AFTER = 3
MOST_MISSED = 8
MINIMUM_LETTERS = 4
RETURN = ("The earlier subject is no longer visible. Preserve pending edits and return to the source of the update "
          "using permitted controls. Check the actual status before waiting again. If blocked, explain why.")


def _visible(snapshot: Snapshot) -> frozenset[str]:
    labels = [element.label for element in snapshot.elements if not element.offscreen and not element.secure]
    rows = [" ".join(row) for row in snapshot.status_rows]

    return frozenset(wording(text).casefold() for text in [*snapshot.document_texts(), *labels, *rows] if wording(text))


class Source:
    def __init__(self) -> None:
        """Count consecutive waits on a view that lost the subject of a declared watch."""
        self._terms: set[str] = set()
        self._anchors: set[str] = set()
        self._last: frozenset[str] = frozenset()
        self._missing = False
        self._waits = 0

    def begin(self, action: Action, snapshot: Snapshot) -> None:
        """Keep just the words shared by the initial view and the event description."""
        target = action.awaited or " ".join(action.arguments)
        terms = {word for word in words_of(target) if word.isalpha() and len(word) >= MINIMUM_LETTERS}
        if terms != self._terms:
            self._terms = terms
            self._anchors.clear()
            self._waits = 0
        self.see(snapshot)

    def see(self, snapshot: Snapshot) -> None:
        """Forget previous misses on a return or a meaningful change in the view."""
        if not self._terms:
            return

        visible = _visible(snapshot)
        words = words_of(" ".join(visible))
        if not self._anchors:
            self._anchors = self._terms.intersection(words)
        self._missing = bool(visible and self._anchors) and self._anchors.isdisjoint(words)
        if not self._missing or visible != self._last:
            self._waits = 0
        self._last = visible

    def advice(self) -> str:
        """Give a recovery turn even when only clock digits are changing."""
        return RETURN if self._waits >= RECHECK_AFTER else ""

    def exhausted(self, waiting: bool) -> bool:
        """Bound ignored reminders, counting planner replies instead of local reads."""
        self._waits = self._waits + 1 if waiting and self._missing else 0

        return self._waits >= MOST_MISSED
