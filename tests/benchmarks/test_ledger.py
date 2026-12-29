from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from benchmark.realtimebench.billing import MICRODOLLARS, Attempt, flush_attempts, read_attempts
from benchmark.realtimebench.budget import Campaign, remaining
from benchmark.realtimebench.ledger import LEDGER, Ledger
from benchmark.realtimebench.routing import SOL
from tests.benchmarks.test_budget import KEY


def test_daily_keys_require_an_explicit_diagnostic_and_never_raise_the_local_cap() -> None:
    key = dict(KEY, limit=150, limit_remaining=70, limit_reset="daily", usage=301)
    local = {"AIRFLOW_BENCH_LOCAL_BUDGET": "1"}
    assert remaining(key, Campaign.current(local)) == 10

    with pytest.raises(ValueError):
        remaining(key, Campaign.current({}))
    with pytest.raises(ValueError):
        Campaign.current({**local, "AIRFLOW_BENCH_PHASE": "run1"})
    with pytest.raises(ValueError):
        Campaign.current({**local, "AIRFLOW_BENCH_SERIES_BUDGET": "70"})


def test_the_series_ceiling_is_explicit_and_never_unlocks_the_reserve() -> None:
    key = dict(KEY, limit=70, limit_remaining=68, usage=2)
    campaign = Campaign.current({"AIRFLOW_BENCH_SERIES_BUDGET": "70", "AIRFLOW_BENCH_PHASE": "run1"})
    assert remaining(key, campaign) == 68
    with pytest.raises(ValueError):
        remaining(key)
    with pytest.raises(ValueError):
        remaining(dict(key, limit=71), campaign)
    with pytest.raises(ValueError):
        Campaign.current({"AIRFLOW_BENCH_SERIES_BUDGET": "100"})


def test_reservations_survive_a_restart_and_cannot_be_released_twice(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / LEDGER, "diagnostic", "first")
    ledger.initialize(10)
    first = ledger.reserve(9 * MICRODOLLARS)
    restarted = Ledger(ledger.path, ledger.phase, ledger.fingerprint)
    restarted.initialize(10)

    with pytest.raises(ValueError):
        restarted.reserve(2 * MICRODOLLARS)
    with pytest.raises(ValueError):
        Ledger(ledger.path, ledger.phase, "different").initialize(10)

    restarted.settle(first, 0.0000001)
    with pytest.raises(ValueError):
        ledger.settle(first, 0)
    restarted.reserve(10 * MICRODOLLARS - 1)
    with pytest.raises(ValueError):
        ledger.reserve(1)


def test_a_run_cannot_borrow_the_next_runs_allowance(tmp_path: Path) -> None:
    first = Ledger(tmp_path / LEDGER, "run1", "same")
    first.initialize(25)
    first.reserve(20 * MICRODOLLARS)

    with pytest.raises(ValueError):
        first.reserve(1)
    second = Ledger(first.path, "run2", first.fingerprint)
    second.initialize(25)
    second.reserve(5 * MICRODOLLARS)
    with pytest.raises(ValueError):
        second.reserve(1)


def test_concurrent_admissions_are_atomic_even_with_separate_connections(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / LEDGER, "diagnostic", "same")
    ledger.initialize(10)

    def submit(_: int) -> bool:
        try:
            ledger.reserve(6 * MICRODOLLARS)
            return True
        except ValueError as error:
            assert "Phase budget" in str(error)
            return False

    with ThreadPoolExecutor(max_workers=2) as threads:
        assert sum(threads.map(submit, range(2))) == 1


def test_a_charge_above_the_price_ceiling_blocks_new_requests_even_after_restart(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / LEDGER, "diagnostic", "same")
    ledger.initialize(10)
    reservation = ledger.reserve(1)
    with pytest.raises(ValueError, match="exceeded"):
        ledger.settle(reservation, 0.001)
    with pytest.raises(ValueError):
        ledger.initialize(10)
    with pytest.raises(ValueError):
        ledger.reserve(1)


def test_interrupt_during_shutdown_preserves_the_pending_reservation_and_partial_timings(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / LEDGER, "diagnostic", "same")
    ledger.initialize(10)
    ledger.reserve(6 * MICRODOLLARS)
    pending = Attempt(1, "planner", SOL, False, 1234, 6, status=200, first_token_ms=100, first_line_ms=200)

    def interrupted() -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        flush_attempts(tmp_path, lambda: [pending], interrupted)
    row, = read_attempts(tmp_path)
    assert row["first_line_ms"] == 200 and row["elapsed_ms"] is None
    assert row["cost_usd"] is None and row["reserved_usd"] == 6
    ledger.initialize(10)
    with pytest.raises(ValueError):
        ledger.reserve(5 * MICRODOLLARS)
