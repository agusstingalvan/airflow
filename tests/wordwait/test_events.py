from dataclasses import replace

import pytest

from runtime.binding import Binding
from runtime.sightings import Sightings
from runtime.snapshot import Element, Snapshot
from tests.accessibility.test_controls import read, window
from tests.wordwait.test_session import CUE_AT, MOST_SECONDS_TO_ACT, Page

REQUEST = "When Station Blue is ready, press the button"
PREPARED = 'wait words "Station Blue" "Ready"\npress #1'
PENDING = ("Station Blue", "Pending")
READY = ("Station Blue", "Ready")


def test_a_label_and_text_changing_in_one_read_are_both_remembered() -> None:
    sightings = Sightings(lambda: 0.0)
    sightings.see("quick", Snapshot(app={}))
    button = Element(1, "AXButton", "button", "Collect")
    sightings.see("quick", Snapshot(app={}, texts=["Arrived"], elements=[button]))

    assert "Collect" in sightings.note() and "Arrived" in sightings.note()


def test_a_retained_action_cannot_be_rearmed_in_another_document() -> None:
    def changed(now: float, snapshot: Snapshot) -> Snapshot:
        return replace(snapshot, binding=Binding("first" if now < 4 else "second"))

    page = Page(lambda now, ran: "Station Blue Ready" if now >= CUE_AT else "Loading", PREPARED, "wait", changed=changed)
    page.ask(REQUEST)

    assert not page.ex.ran
    assert "to go on with it" not in page.history(1).lower()


def test_an_accessibility_row_keeps_the_two_visible_texts_together() -> None:
    nodes = window(["row"])
    nodes["row"] = {"AXRole": "AXRow", "AXTitle": "Item", "AXChildren": ["name", "state"], "AXFrame": [0, 0, 500, 30]}
    nodes["name"] = {"AXRole": "AXStaticText", "AXValue": "Station Blue", "AXFrame": [0, 0, 200, 30]}
    nodes["state"] = {"AXRole": "AXStaticText", "AXValue": "Pending", "AXFrame": [220, 0, 100, 30]}

    assert read(nodes).status_rows == (PENDING,)


def _reading(snapshot: Snapshot, rows: tuple[tuple[str, str], ...]) -> Snapshot:
    texts = list(dict.fromkeys(text for row in rows for text in row))
    return replace(snapshot, texts=texts, status_rows=rows, binding=Binding("window"))


def test_a_unique_row_change_runs_the_prepared_action_without_another_turn() -> None:
    def changed(now: float, snapshot: Snapshot) -> Snapshot:
        return _reading(snapshot, (PENDING if now < CUE_AT else READY, ("Station Red", "Ready")))

    page = Page(lambda now, ran: "", PREPARED, changed=changed)
    page.ask(REQUEST)

    assert page.ex.ran == ["press #1"]
    assert 0 <= page.ran_at[0] - CUE_AT <= MOST_SECONDS_TO_ACT
    assert not any(0 < moment < page.ran_at[0] for moment in page.brain.asked_at)


@pytest.mark.parametrize("after", [
    (PENDING, ("Station Red", "Ready")), (READY, PENDING), (("Station Blue", "Not ready"),),
    (("Station Blue", "Ready tomorrow"),), (("Station Blue 2", "Ready"),),
])
def test_a_different_or_ambiguous_row_does_not_run_the_action(after: tuple[tuple[str, str], ...]) -> None:
    def changed(now: float, snapshot: Snapshot) -> Snapshot:
        return _reading(snapshot, (PENDING,) if now < CUE_AT else after)

    page = Page(lambda now, ran: "", PREPARED, changed=changed)
    page.ask(REQUEST)

    assert not page.ex.ran
    assert page.brain.turns


def test_a_reordered_pair_of_statuses_is_visible_even_when_the_set_of_words_is_unchanged() -> None:
    sightings = Sightings(lambda: 0.0)
    sightings.see("quick", _reading(Snapshot(app={}), (PENDING, ("Station Red", "Ready"))))
    sightings.see("quick", _reading(Snapshot(app={}), (READY, ("Station Red", "Pending"))))

    assert "Station Blue Ready" in sightings.note()
    assert "Station Red Pending" in sightings.note()


def test_a_cue_during_replanning_is_checked_again_before_running_the_retained_action() -> None:
    def shown(now: float, ran: list[str]) -> str:
        if now >= 6:
            return "Notice | Station Blue Ready"
        return "Notice" if now >= 5 else "Loading"

    page = Page(shown, PREPARED, "wait")
    page.ask(REQUEST)

    assert page.ex.ran == ["press #1"]
    assert 6 <= page.ran_at[0] < 7


def test_an_ambiguous_row_cannot_trigger_through_its_derived_label() -> None:
    def changed(now: float, snapshot: Snapshot) -> Snapshot:
        state = READY if now >= CUE_AT else PENDING
        row = Element(12, "AXRow", "row", " | ".join(state), child_derived=True)
        return _reading(replace(snapshot, elements=[*snapshot.elements, row]), (state, PENDING))

    page = Page(lambda now, ran: "", PREPARED, changed=changed)
    page.ask(REQUEST)

    assert not page.ex.ran


def test_a_changed_row_and_a_newly_enabled_button_are_both_reported() -> None:
    sightings = Sightings(lambda: 0.0)
    first = Element(1, "AXButton", "button", "Proceed", enabled=False)
    sightings.see("quick", _reading(Snapshot(app={}, elements=[first]), (PENDING,)))
    after = replace(first, enabled=True)
    sightings.see("quick", _reading(Snapshot(app={}, elements=[after]), (READY,)))

    assert "Station Blue Ready" in sightings.note()
    assert "Proceed" in sightings.note()


@pytest.mark.parametrize("bad", ["offscreen", "secure", "unread", "children_dropped"])
def test_incomplete_or_hidden_cells_are_never_used_as_statuses(bad: str) -> None:
    from runtime.ax_labels import StaticText

    row = {"role": "AXRow", "children": [{"role": "AXStaticText", "value": "Blue"},
                                        {"role": "AXStaticText", "value": "Ready", bad: True}]}
    screen = StaticText()
    screen.add_row(row, frozenset())

    assert not screen.rows


@pytest.mark.parametrize("stats", [{"truncated": "nodes"}, {"failed": 1}, {"unread": 1}])
def test_a_partial_read_cannot_authorize_a_row_action(stats: dict[str, object]) -> None:
    def changed(now: float, snapshot: Snapshot) -> Snapshot:
        if now < CUE_AT:
            return _reading(snapshot, (PENDING,))
        return _reading(replace(snapshot, stats={"window": stats}), (READY,))

    page = Page(lambda now, ran: "", PREPARED, changed=changed)
    page.ask(REQUEST)

    assert not page.ex.ran


def test_a_notice_about_a_different_station_cannot_override_a_visible_row() -> None:
    def changed(now: float, snapshot: Snapshot) -> Snapshot:
        row = _reading(snapshot, (PENDING,))
        if now >= CUE_AT:
            row.texts.append("Station Blue 2 Ready")
        return row

    page = Page(lambda now, ran: "", PREPARED, changed=changed)
    page.ask(REQUEST)

    assert not page.ex.ran


def test_a_list_item_subrole_is_evidence_but_a_plain_group_is_not() -> None:
    nodes = window(["group"])
    nodes["group"] = {"AXRole": "AXGroup", "AXChildren": ["name", "state"], "AXFrame": [0, 0, 500, 30]}
    nodes["name"] = {"AXRole": "AXStaticText", "AXValue": "Station Blue", "AXFrame": [0, 0, 200, 30]}
    nodes["state"] = {"AXRole": "AXStaticText", "AXValue": "Pending", "AXFrame": [220, 0, 100, 30]}

    assert not read(nodes).status_rows
    nodes["group"]["AXSubrole"] = "AXListItem"
    assert read(nodes).status_rows == (PENDING,)


def test_a_temporary_switch_during_settling_ends_the_wait() -> None:
    from runtime.moving.pace import Pace
    from runtime.wordwait.enums import Ending, Mode
    from runtime.wordwait.trap import WordTrap
    from runtime.wordwait.words import AwaitedWords
    from tests.support.longtask_fakes import Quiet

    before = Snapshot(app={}, binding=Binding("first"))
    other = Snapshot(app={}, binding=Binding("second"), texts=["Elsewhere"])
    reads = iter((other, before, before))
    trap = WordTrap(AwaitedWords(READY, "en"), Mode.WORDS, Pace(lambda: 0.0, Quiet(), lambda: False),
                    lambda: next(reads))

    outcome = trap.begin(before, is_known=False, has_acted=True)

    assert outcome is not None and outcome.ending is Ending.LOST
    assert next(reads) is before


@pytest.mark.parametrize("role", ["AXRow", "AXListItem"])
@pytest.mark.parametrize("mode", ["enabled", "gone"])
def test_a_row_named_by_its_children_can_become_enabled_or_disappear(role: str, mode: str) -> None:
    def changed(now: float, snapshot: Snapshot) -> Snapshot:
        if mode == "gone" and now >= CUE_AT:
            return snapshot

        row = Element(12, role, "row", " | ".join(PENDING), child_derived=True, enabled=mode == "gone" or now >= CUE_AT)
        return replace(snapshot, elements=[*snapshot.elements, row], texts=list(PENDING))

    page = Page(lambda now, ran: "", f'wait {mode} "Station Blue" "Pending"\npress #1', changed=changed)
    page.ask("When the row changes, press the button")

    assert page.ex.ran == ["press #1"]
    assert 0 <= page.ran_at[0] - CUE_AT <= MOST_SECONDS_TO_ACT
