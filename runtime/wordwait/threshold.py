from __future__ import annotations

import operator
import re
from dataclasses import dataclass
from decimal import Decimal

_COMPARISON = re.compile(r"(<=|>=|<|>)\s*(.+)")
_MEASUREMENT = re.compile(r"([$€£¥]?)([+-]?[0-9]+(?:\.[0-9]+)?)(%?)")
_OPERATORS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def has_operator(text: str) -> bool:
    """Keep comparisons, even malformed ones, out of punctuation-insensitive text matching."""
    return any(symbol in text for symbol in "<>=≤≥≠")


@dataclass(frozen=True)
class Threshold:
    comparison: str
    boundary: Decimal
    unit: str

    @classmethod
    def parse(cls, expression: str) -> Threshold | None:
        """Read one ordered comparison with a literal decimal and optional unit."""
        match = _COMPARISON.fullmatch(expression)
        measured = _MEASUREMENT.fullmatch(match[2]) if match else None
        if not match or not measured or measured[1] and measured[3]:
            return None

        return cls(match[1], Decimal(measured[2]), measured[1] or measured[3])

    def satisfied(self, cells: tuple[str, ...]) -> bool | None:
        """Compare only when the row has one numeric cell with the requested unit."""
        candidates = [cell for cell in cells if any(character.isdigit() for character in cell)]
        if len(candidates) != 1:
            return None

        measured = _MEASUREMENT.fullmatch(candidates[0])
        if not measured or measured[1] + measured[3] != self.unit:
            return None

        return _OPERATORS[self.comparison](Decimal(measured[2]), self.boundary)
