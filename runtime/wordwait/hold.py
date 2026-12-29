from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from itertools import chain, islice
from typing import TYPE_CHECKING

from ..actions import Action
from ..desktopstate.guard import recorded_revision
from ..historyprivacy import named
from ..onwatch import QUICK_READ
from ..redrawn import tied_by_name
from ..revision import is_same_window
from .enums import Ending, Mode
from .limits import LONGEST_IN_SECONDS, MOST_LINES_KEPT
from .reads import is_complete
from .telling import NOT_RUN, told
from .trap import Outcome, WordTrap
from .words import AwaitedWords

if TYPE_CHECKING:
    from ..longtask import Budget
    from ..moving.pace import Pace
    from ..onwatch import Watch
    from ..revision import Reply
    from ..sessionevents import TurnObserver
    from ..snapshot import Snapshot

BARE_WAIT = Action("wait")


@dataclass(frozen=True)
class _Kept:
    wait: Action
    lines: tuple[Action, ...]
    planned: Snapshot | None         # the read whose numbers the lines name
    was_there: bool                  # whether the planner was told that the words were there already


@dataclass
class WordWaits:
    pace: Pace
    read: Callable[[], Snapshot]     # one quick read of the window in front
    watch: Watch
    budget: Budget
    history: list[str]
    language: str
    observer: TurnObserver | None = None
    has_waited: bool = field(default=False, init=False)         # whether the last reply ended in a wait of this kind
    _kept: _Kept | None = field(default=None, init=False)
    _planned: Snapshot | None = field(default=None, init=False)

    def lines(self, plan: Iterator[Action]) -> Iterator[Action]:
        """The lines of a reply. One that only goes on waiting sets up again the wait of the last one with its lines."""
        kept, self.has_waited, self._planned = self._kept, False, None
        first = next(plan, None)
        if first is None:
            return
        may_resume = kept is not None and first.line() in (BARE_WAIT.line(), kept.wait.line())
        second = next(plan, None) if may_resume else None
        if kept is None or not may_resume or second is not None:
            self._kept = kept if first.awaits_words else None
            yield from chain((first,), () if second is None else (second,), plan)
            return

        self._planned = kept.planned
        yield from (kept.wait, *kept.lines)

    def hold(self, action: Action, plan: Iterator[Action], reply: Reply, now: Snapshot, *,
             has_acted: bool) -> Snapshot | None:
        """Hold the lines under a wait until its words come.

        Args:
            action: The wait.
            plan: What is left of its reply.
            reply: The reply, whose lines are tied to the controls of the new read when they run.
            now: The last read before the wait.
            has_acted: Whether a line of this reply ran before it, whose effect may still be arriving.

        Returns:
            The read that shows the words, which the lines run on, or None when the reply ends here.
        """
        planned, self.has_waited = self._planned or reply.snapshot, True
        began = self.pace.clock()
        trap = WordTrap(AwaitedWords(action.arguments, self.language), Mode(action.text or ""), self.pace,
                        lambda: self._read(now))
        is_known = self._kept is not None and self._kept.was_there and self._kept.wait.line() == action.line()
        self._kept = None
        longest = self._allowance()
        self._planned = None
        if planned is not None and not is_same_window(planned, now):
            outcome = Outcome(Ending.LOST)
        elif planned is not None and recorded_revision(planned) and not recorded_revision(now):
            outcome = Outcome(Ending.UNCLEAR)
        else:
            outcome = trap.begin(now, is_known=is_known, has_acted=has_acted) or trap.spring(
                longest, allowance=self._allowance)

        if self.observer is not None:
            duration_ms = round((self.pace.clock() - began) * 1000, 1)
            self.observer.waited(trap.mode, outcome.ending, trap.words.is_comparison, duration_ms)
        if outcome.ending is Ending.CAME and outcome.snapshot is not None:
            self.history.append(told(action, outcome, longest))
            self.pace.since = self.pace.clock()
            reply.snapshot = tied_by_name(planned, outcome.snapshot)
            return outcome.snapshot
        if outcome.ending is Ending.STOPPED:
            return None

        left = tuple(islice(plan, MOST_LINES_KEPT))
        already = outcome.ending is Ending.ALREADY
        if outcome.ending in (Ending.NEVER, Ending.NEWS) or (already and not trap.words.is_comparison):
            self._kept = _Kept(action, left, planned, was_there=is_known or already)
        self.history.append(told(action, outcome, longest))
        self.history.extend(NOT_RUN.format(line=_with_its_control(line, planned)) for line in left)

        return None

    def _allowance(self) -> float:
        return float(self.budget.limits.get("wait_ceiling_s", LONGEST_IN_SECONDS))

    def _read(self, original: Snapshot) -> Snapshot:
        now = self.read()
        if is_same_window(original, now) and is_complete(now, original):
            self.watch.saw(now, QUICK_READ)

        return now


def _with_its_control(line: Action, planned: Snapshot | None) -> str:
    control = planned.get(line.target) if planned is not None and line.target is not None else None

    return named(line.line(), control)
