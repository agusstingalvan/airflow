from __future__ import annotations

import pytest

from runtime.actions import Action
from runtime.longtask import Budget
from runtime.onwatch import Watch
from runtime.progress.tracker import Progress
from runtime.session_types import Report
from runtime.snapshot import Snapshot
from tests.planning.test_deadline import _told
from tests.support.watch_fakes import LIMITS
from tests.wordwait.test_session import PREPARED, Page


@pytest.mark.parametrize(("request_text", "day", "hour"), [
    ("before 12:00:00 p.m. Pacific", "Sat, Aug 22, 2026 · PT", "18"),
    ("antes de las 12:00 p.m. del Pacífico", "22 de enero de 2026", "19"),
    ("before 8:00 PM ET", "2026-08-22", "23"),
    ("by 12:00 PM America/Los_Angeles", "2026-08-22", "18"),
])
def test_the_calendar_sets_the_offset(request_text: str, day: str, hour: str) -> None:
    note = _told(request_text, (0.0, [day, f"{hour}:59:48 UTC"]), (10.0, [day, f"{hour}:59:58 UTC"]))
    assert "2 s are left" in note


@pytest.mark.parametrize(("command", "day", "hour"), [
    ("by 12:00 PM Pacific", "Clock", "11"),
    ("by 12:00 PM XYZ", "2026-08-22", "11"),
    ("by 1:30 AM Pacific", "2026-11-01", "08"),
    ("by 2:30 AM Pacific", "2026-03-08", "10"),
    ("by 12:00 PM UTC on 2026-08-23", "2026-08-22", "11"),
])
def test_missing_or_ambiguous_evidence_cannot_invent_a_countdown(command: str, day: str, hour: str) -> None:
    assert not _told(command, (0.0, [day, f"{hour}:29:40 UTC"]), (10.0, [day, f"{hour}:29:50 UTC"]))
    assert not _told(command, (0.0, [day, f"{hour}:59:40 UTC"]), (10.0, [day, f"{hour}:59:50 UTC"]))


def test_two_different_visible_clocks_are_ambiguous() -> None:
    assert not _told("by 14:00", (0.0, ["13:58:30", "13:59:30"]), (10.0, ["13:58:40", "13:59:40"]))


def test_a_rephrased_wait_keeps_the_original_deadline_and_reserves_a_turn() -> None:
    now = [0.0]
    budget = Budget(3, 3, limits=dict(LIMITS), clock=lambda: now[0])
    progress = Progress(Report("en", "If ready, send by 14:00"), [], None)
    watch = Watch(budget, progress)
    watch.waits(Action("wait", text="ready by 14:15"), Snapshot({}, texts=["13:59:45"]), has_acted=False)
    now[0] = 10.0
    watch.saw(Snapshot({}, texts=["13:59:55"]))
    assert "5 s are left until 14:00" in watch.notes()[0]
    assert 0 < budget.limits["wait_ceiling_s"] < 5
    assert budget.begin_wait() is not None
    assert budget.wait_deadline_s < 15.0


def test_a_clock_shown_with_no_zone_can_still_identify_an_explicit_calendar_day() -> None:
    note = _told("by 00:00 on 2026-10-03", (0.0, ["2026-10-02", "23:59:48"]), (10.0, ["2026-10-02", "23:59:58"]))
    assert "2 s are left" in note


def test_an_explicit_deadline_uses_the_zone_when_the_date_is_local_to_the_source() -> None:
    note = _told("by 9:00 PM Pacific on 2026-06-01", (0.0, ["2026-06-02", "03:59:48 UTC"]),
                 (10.0, ["2026-06-02", "03:59:58 UTC"]))
    assert "2 s are left" in note


def test_the_clock_learned_during_a_word_wait_shortens_that_same_wait() -> None:
    page = Page(lambda now, ran: f"Current time | 13:59:{55 + int(now):02d}", PREPARED)
    page.ask("If the parcel arrives by 14:00, press sign")
    assert not page.ex.ran
    assert page.brain.asked_at[1] < 5
