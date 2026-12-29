from __future__ import annotations

import pytest

from runtime.deadline import Deadline
from tests.support.watch_fakes import Shown, TimedPlanner, WatchedPage

WAITED_FOR = 'wait "a message that spoils it"'


def _told(said: str, *reads: tuple[float, list[str]]) -> str:
    now = [0.0]
    deadline = Deadline(lambda: now[0])
    deadline.begin(said)
    for second, texts in reads:
        now[0] = second
        deadline.see(texts)

    return deadline.note()


@pytest.mark.parametrize(("said", "before", "after", "told"), [
    ("until 2:00:00 on the stream timer", "1:59:22", "1:59:32", "28 s are left until 2:00:00."),
    ("before 14:30", "2:29:30 PM", "2:29:40 PM", "20 s are left until 14:30."),
    ("by 12:00:00 p.m. Pacific", "11:59:55 AM", "12:00:05 PM", "12:00:00 p.m. passed 5 s ago."),
])
def test_the_seconds_to_the_hour_of_the_request_are_counted_by_the_clock_of_the_screen(
        said: str, before: str, after: str, told: str) -> None:
    note = _told(said, (0.0, ["Local time", before]), (10.0, ["Local time", after]))

    assert note == f"By the clock on the screen, {told}"


def test_the_seconds_go_on_when_the_clock_is_no_longer_shown() -> None:
    note = _told("before 9:42:00", (0.0, ["Now", "9:41:00"]), (5.0, ["Now", "9:41:05"]), (30.0, ["Order ticket"]))

    assert "30 s are left" in note


def test_nothing_is_told_by_a_clock_that_stopped() -> None:
    shown = ((0.0, "1:59:00"), (5.0, "1:59:05"), (10.0, "1:59:05"), (30.0, "1:59:05"))

    assert _told("before 2:00:00", *((second, ["Timer", clock]) for second, clock in shown)) == ""


@pytest.mark.parametrize(("said", "before", "after"), [
    ("before it fills", "9:41:00", "9:41:10"),
    ("between 9:42 and 9:50", "9:41:00", "9:41:10"),
    ("before 11:30", "9:41:00", "9:41:10"),
    ("before 9:42", "9:41:00", "9:41:00"),
    ("before 9:42", "9:31:00", "9:41:00"),
])
def test_nothing_is_told_without_one_near_hour_and_a_clock_that_goes_on_with_the_time(
        said: str, before: str, after: str) -> None:
    assert _told(said, (0.0, ["Now", before]), (10.0, ["Now", after])) == ""


def _stream_timer() -> Shown:
    return lambda now, ran: f"Timer | 1:59:{int(now):02d} | Chat"


def test_the_planner_on_watch_is_told_how_long_is_left() -> None:
    page = WatchedPage(TimedPlanner(lambda snapshot, turn: "done" if turn > 2 else WAITED_FOR), _stream_timer())

    page.ask("If somebody spoils it before 2:00:00 delete the message")

    assert any("s are left until 2:00:00" in note for note in page.brain.notes[2])


@pytest.mark.parametrize(("request_time", "before", "after"), [
    ("2:00 AM", "1:59:30 PM", "1:59:40 PM"),
    ("14:00", "01:59:30 AM", "01:59:40 AM"),
    ("12:00 p.m.", "23:59:30", "23:59:40"),
    ("14:00", "1:59:30 AM", "1:59:40 PM"),
    ("14:00", "01:59:30 PM", "01:59:40 AM"),
    ("14:00", "25:59:30", "25:59:40"),
    ("14:00", "13:59:60", "13:59:70"),
    ("13:60", "13:59:30", "13:59:40"),
    ("14:00 PM", "13:59:30", "13:59:40"),
])
def test_an_explicit_half_day_or_invalid_time_cannot_create_a_false_deadline(
        request_time: str, before: str, after: str) -> None:
    assert not _told(request_time, (0.0, [before]), (10.0, [after]))


@pytest.mark.parametrize(("request_time", "before", "after"), [
    ("12:00 AM", "11:59:55 PM", "12:00:05 AM"),
    ("00:00", "23:59:55", "00:00:05"),
    ("12:00 PM", "11:59:55 AM", "12:00:05 PM"),
])
def test_nearby_day_boundaries_still_have_the_correct_sign(request_time: str, before: str, after: str) -> None:
    assert "passed 5 s ago" in _told(request_time, (0.0, [before]), (10.0, [after]))


def test_restarting_a_watch_cannot_inherit_a_previous_deadline_clock() -> None:
    now = [0.0]
    deadline = Deadline(lambda: now[0])
    deadline.begin("9:10")
    deadline.see(["9:09:40"])
    now[0] = 10.0
    deadline.see(["9:09:50"])
    assert "10 s are left" in deadline.note()

    deadline.begin("9:11")
    assert deadline.note() == ""


def test_a_suffix_attached_to_the_clock_preserves_seconds_and_half_day() -> None:
    before = (0.0, ["1:59:30PM"])
    after = (10.0, ["1:59:40PM"])

    assert "20 s are left" in _told("by 2:00PM", before, after)
    assert not _told("by 2:00AM", before, after)
