from __future__ import annotations

import re
from dataclasses import dataclass

from ..lang import available, document
from ..session_types import Report
from ..snapshot import Snapshot, quote_field
from ..wordwait.rows import named_cells

_COUNT = re.compile(r"[0-9]{1,12}")


@dataclass(frozen=True)
class Balance:
    name: str
    requested: int
    confirmed: int
    pending: int

    @property
    def unsettled(self) -> bool:
        """Whether the requested total still lacks final confirmation."""
        return self.pending != 0 or self.confirmed != self.requested

    def note(self) -> str:
        """Show the amount still uncovered, keeping pending work separate from completion."""
        left = self.requested - self.confirmed - self.pending
        difference = f"{left} remaining" if left >= 0 else f"{-left} over"
        return (f'Quantity for "{quote_field(self.name)}": {self.requested} requested, {self.confirmed} confirmed, '
                f'{self.pending} pending, {difference}. Recheck before submitting more.')


def _count(cells: dict[str, str], headings: set[str]) -> int | None:
    values = [cells[key] for key in headings.intersection(cells)]
    if len(values) != 1 or not _COUNT.fullmatch(values[0]):
        return None

    return int(values[0])


def balances(report: Report, snapshot: Snapshot) -> list[Balance]:
    """Reconcile explicit whole-unit totals only when both counts are readable for the named item."""
    if not snapshot.row_headings or report.lang not in available():
        return []

    terms = document(report.lang).get("quantities")
    if not terms:
        return []

    languages = [document(code)["quantities"] for code in available() if "quantities" in document(code)]
    confirmed = {heading for pack in languages for heading in pack["confirmed"]}
    pending = {heading for pack in languages for heading in pack["pending"]}
    results = []
    for name in snapshot.row_headings:
        pattern = rf"(?<![\w.,+\-])({_COUNT.pattern})\s+{terms['between']}{re.escape(name)}(?!\w)"
        amounts = re.findall(pattern, report.transcript.casefold())
        if len(amounts) != 1:
            continue

        cells = named_cells(snapshot, name)
        done, queued = _count(cells, confirmed), _count(cells, pending)
        if done is not None and queued is not None:
            results.append(Balance(name, int(amounts[0]), done, queued))

    return results
