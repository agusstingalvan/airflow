from dataclasses import replace

import pytest

from runtime.binding import Binding
from runtime.snapshot import Snapshot
from tests.support.watch_fakes import TURN_SECONDS
from tests.wordwait.test_session import CUE_AT, MOST_SECONDS_TO_ACT, Page

REQUEST = "When the progress crosses the threshold, press the button."
NAME = "Upload"
WAIT = 'wait words "Upload" "{condition}"\npress #1'


def _monitor(condition: str, before: tuple[str, ...], after: tuple[str, ...]) -> Page:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        row = (NAME, *(before if now < CUE_AT else after))
        return replace(screen, binding=Binding("window"), texts=list(row), status_rows=(row,))

    page = Page(lambda now, ran: "", WAIT.format(condition=condition), changed=changed)
    page.ask(REQUEST)

    return page


@pytest.mark.parametrize(("condition", "before", "after"), [
    (">= 80%", "79.9%", "80%"), ("> 80%", "80%", "80.1%"), ("< 30", "30.00", "29.9"),
    ("<= $10.50", "$11", "$10.50"), ("> -2", "-2.1", "-1.9"), (">= 9", "8.9", "10"),
])
def test_a_unique_numeric_crossing_releases_the_action_in_the_same_turn(
        condition: str, before: str, after: str) -> None:
    page = _monitor(condition, ("Sending", before), ("Sending", after))

    assert page.ex.ran == ["press #1"]
    assert after in page.history(1)
    assert 0 <= page.ran_at[0] - CUE_AT <= MOST_SECONDS_TO_ACT
    assert not any(0 < moment < page.ran_at[0] for moment in page.brain.asked_at)


@pytest.mark.parametrize(("condition", "before", "after"), [
    ("> 80", ("75",), ("80",)), ("< 80", ("86",), ("80",)), ("<= 80", ("79",), ("76",)),
    ("> 80%", ("76%",), ("81",)), ("> 80", ("76",), ("81%",)), ("> 80", ("76", "10"), ("81", "10")),
    ("> 80", ("76",), ("81 of 100",)), ("> 80", ("76",), ("81,1",)), ("> 80", ("76",), ("NaN",)),
    ("> 80", ("West", "76"), ("East", "81")), ("< $80", ("$85",), ("€79",)),
])
def test_the_wrong_boundary_or_an_ambiguous_read_never_releases_the_action(
        condition: str, before: tuple[str, ...], after: tuple[str, ...]) -> None:
    page = _monitor(condition, before, after)

    assert not page.ex.ran


@pytest.mark.parametrize("condition", ["> 80", ">> 80", "<=80%", "=80", ">80?", "≥ 80"])
def test_comparison_lines_do_not_fall_back_to_matching_words_in_a_notice(condition: str) -> None:
    page = Page(lambda now, ran: "Upload 80" if now >= CUE_AT else "Busy", WAIT.format(condition=condition))

    page.ask(REQUEST)

    assert not page.ex.ran


@pytest.mark.parametrize("cells", [("76", "4"), ("76%",), ("76 of 100",)])
def test_an_unverifiable_comparison_suggests_observing_without_a_queued_action(cells: tuple[str, ...]) -> None:
    page = _monitor("> 80", cells, ("81",))

    assert not page.ex.ran
    assert "one numeric cell" in page.history(1)
    assert 'wait "what must change"' in page.history(1)
    assert "not run" in page.history(1)


def test_a_threshold_already_met_requires_a_fresh_decision() -> None:
    page = _monitor("> 80", ("81",), ("82",))

    assert not page.ex.ran
    assert "already met" in page.history(1)
    assert "Name words" not in page.history(1)


@pytest.mark.parametrize(("reply", "expected"), [
    ("wait", []),
    ('wait words "Upload" "> 80%"', []),
    ('wait words "Upload" "> 80%"\npress #2', ["press #2"]),
])
def test_a_later_crossing_requires_a_new_action_after_a_satisfied_read(reply: str, expected: list[str]) -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        value = "79%" if TURN_SECONDS <= now < CUE_AT else "82%"
        row = (NAME, value)
        return replace(screen, binding=Binding("window"), texts=list(row), status_rows=(row,))

    page = Page(lambda now, ran: "", WAIT.format(condition="> 80%"), reply, changed=changed)
    page.ask(REQUEST)

    assert "already met" in page.history(1)
    assert page.ex.ran == expected
