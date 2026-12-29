from __future__ import annotations

import re

from ..binding import Binding
from ..lang import available, document
from ..longtask import MAX_REPEATS
from ..quoted import find_spans, is_inside
from ..session_types import Report
from ..snapshot import Snapshot
from ..wordwait.reads import is_complete
from .described import visible_goal
from .goals import Goal, Outcome
from .messages import GOAL_PENDING, UNVERIFIED
from .quantities import Balance, balances

MOST_OBJECTIVES = 8
RECHECK = ("Inspect each pending result separately. Reconcile existing commitments before doing more. "
           "Do not repeat a submission just because its confirmation is out of view.")


def _parts(report: Report) -> tuple[str, ...]:
    text = report.transcript
    separator = document(report.lang).get("objective_separator") if report.lang in available() else None
    if not separator:
        return ()

    spans = find_spans(text)
    start, parts = 0, []
    for match in re.finditer(separator, text, re.IGNORECASE):
        if not is_inside(spans, match.start(), match.end()):
            parts.append(text[start:match.start()].strip())
            start = match.end()
    parts.append(text[start:].strip())
    items = tuple(filter(None, parts))
    return items if 1 < len(items) <= MOST_OBJECTIVES else ()


class Objectives:
    def __init__(self, report: Report) -> None:
        """Keep separate evidence for each explicit clause of a compound request."""
        self.report = report
        self._reminders = 0
        self._balances: list[Balance] = []
        self._outstanding: dict[str, tuple[int, Binding]] = {}
        self.parts = _parts(report)
        goals = [visible_goal(part, report.lang) for part in self.parts]
        self.local = {index: goal for index, goal in enumerate(goals, 1)
                      if goal and not (goal.ends_at_list_end or goal.traverses_list)}
        self.last_check: int | None = None
        self.all_local = bool(self.parts) and len(self.parts) == len(self.local)
        self.verified: set[int] = set()
        self.challenged = False

    def observe(self, snapshot: Snapshot) -> bool:
        """Require simultaneous evidence for visible final states, refreshing even earlier matches."""
        self._reconcile(snapshot)
        if not self.local:
            return False

        self.verified.difference_update(self.local)
        if is_complete(snapshot, snapshot) and not (snapshot.scope or snapshot.context_menu or snapshot.dialog):
            self.verified.update(index for index, goal in self.local.items()
                                 if goal.inspect(snapshot) == Outcome.REACHED)

        return self.all_local and not self.unsettled and len(self.verified) == len(self.parts)

    def _reconcile(self, snapshot: Snapshot) -> None:
        self._balances = []
        if not snapshot.binding or not snapshot.app.get("pid"):
            return

        origin = snapshot.app["pid"], snapshot.binding
        for balance in balances(self.report, snapshot):
            if self._outstanding.get(balance.name, origin) != origin:
                continue

            self._balances.append(balance)
            if balance.unsettled:
                self._outstanding[balance.name] = origin
            else:
                self._outstanding.pop(balance.name, None)

    @property
    def unsettled(self) -> bool:
        """Retain unconfirmed quantities even if a new view hides their rows."""
        return bool(self._outstanding)

    def notes(self, sees_content: bool = False) -> list[str]:
        """Refer to clauses by number so a private view need not repeat any content."""
        notes = [balance.note() for balance in self._balances] if sees_content else []
        if self.unsettled:
            notes.append("A requested quantity is still unverified. Revisit the current totals before repeating any step.")
        if not self.parts:
            return notes

        items = [f"{index} {'verified' if index in self.verified else 'pending'}"
                 for index in range(1, len(self.parts) + 1)]
        return [*notes, "Requested outcomes in order: " + ", ".join(items) + ". " + RECHECK]

    def recheck(self, history: list[str]) -> bool:
        """Give an unproven claim one more inspection before returning an unverified result."""
        if self.challenged:
            self.report.error = UNVERIFIED
            return False

        self.challenged = True
        self.report.tell("")
        history.extend(self.notes())
        return True

    def remind(self, goal: Goal, history: list[str]) -> bool:
        """Bound repeat requests to inspect a missing visible goal."""
        if self._reminders >= MAX_REPEATS:
            self.report.error = UNVERIFIED
            return False

        self._reminders += 1
        history.append(GOAL_PENDING.format(target=goal.target))
        return True

    def reset(self) -> None:
        """Invalidate past results on a new action."""
        self.challenged = False
        self._reminders = 0
        self.last_check = None
        self.verified.clear()
