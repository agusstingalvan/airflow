from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path

from runtime.metrics import database

from .billing import MICRODOLLARS

LIMITS = {"diagnostic": 10, "run1": 20, "run2": 20, "run3": 20}
CAMPAIGN_LIMIT = sum(LIMITS.values())
LEDGER = "spending.sqlite3"
FUNDS = """CREATE TABLE IF NOT EXISTS funds (
    id INTEGER PRIMARY KEY CHECK(id=1), fingerprint TEXT NOT NULL, available INTEGER NOT NULL,
    blocked INTEGER NOT NULL DEFAULT 0
) STRICT"""
CHARGES = """CREATE TABLE IF NOT EXISTS charges (
    id INTEGER PRIMARY KEY, phase TEXT NOT NULL, reserved INTEGER NOT NULL CHECK(reserved>0),
    paid INTEGER CHECK(paid>=0)
) STRICT"""


def rounded_up(amount: float) -> int:
    """Charge each positive fraction of a microdollar as a whole one."""
    return int((Decimal(str(amount)) * MICRODOLLARS).to_integral_value(rounding=ROUND_CEILING))


@dataclass(frozen=True)
class Ledger:
    path: Path
    phase: str
    fingerprint: str

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            with database.connection(self.path) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                yield connection
        except sqlite3.Error as error:
            raise ValueError("Cannot verify the spending ledger") from error

    def initialize(self, dollars: float) -> None:
        """Bind one campaign to its key and preserve the lower available balance across restarts."""
        if self.phase not in LIMITS or not 0 < dollars <= CAMPAIGN_LIMIT:
            raise ValueError("Invalid spending phase or balance")

        balance = int((Decimal(str(dollars)) * MICRODOLLARS).to_integral_value(rounding=ROUND_FLOOR))
        database.prepare_storage(self.path)
        with self._transaction() as connection:
            connection.execute(FUNDS)
            connection.execute(CHARGES)
            connection.execute("INSERT OR IGNORE INTO funds(id,fingerprint,available) VALUES(1,?,?)",
                               (self.fingerprint, balance))
            updated = connection.execute(
                "UPDATE funds SET available=min(available,?) WHERE fingerprint=? AND blocked=0",
                (balance, self.fingerprint),
            )
            if not updated.rowcount:
                raise ValueError("Campaign blocked or key changed")

    def reserve(self, microdollars: int) -> int:
        """Debit worst-case cost durably before the POST, including every concurrent attempt."""
        if type(microdollars) is not int or not 0 < microdollars <= LIMITS[self.phase] * MICRODOLLARS:
            raise ValueError("Request exceeds phase budget")

        with self._transaction() as connection:
            used, = connection.execute(
                "SELECT coalesce(sum(coalesce(paid,reserved)),0) FROM charges WHERE phase=?", (self.phase,),
            ).fetchone()
            if used + microdollars > LIMITS[self.phase] * MICRODOLLARS:
                raise ValueError("Phase budget exhausted")

            changed = connection.execute(
                "UPDATE funds SET available=available-? WHERE fingerprint=? AND blocked=0 AND available>=?",
                (microdollars, self.fingerprint, microdollars),
            )
            if not changed.rowcount:
                raise ValueError("Insufficient campaign budget")

            cursor = connection.execute("INSERT INTO charges(phase,reserved) VALUES(?,?)", (self.phase, microdollars))
            return cursor.lastrowid

    def settle(self, reservation: int, amount: float) -> None:
        """Release unused funds exactly once on a confirmed charge, blocking an overrun."""
        paid = rounded_up(amount)
        with self._transaction() as connection:
            row = connection.execute(
                "UPDATE charges SET paid=? WHERE id=? AND phase=? AND paid IS NULL RETURNING reserved",
                (paid, reservation, self.phase),
            ).fetchone()
            if not row:
                raise ValueError("Cannot reconcile this reservation")

            difference = row[0] - paid
            changed = connection.execute(
                "UPDATE funds SET available=available+?, blocked=max(blocked,?) WHERE fingerprint=?",
                (difference, int(difference < 0), self.fingerprint),
            )
            if not changed.rowcount:
                raise ValueError("Campaign key changed")

        if difference < 0:
            raise ValueError("Provider charge exceeded the maximum reservation")
