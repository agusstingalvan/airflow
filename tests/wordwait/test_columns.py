from dataclasses import replace

import pytest

from runtime.sightings import Sightings
from runtime.snapshot import Snapshot
from tests.accessibility.test_controls import read, window
from tests.wordwait.test_events import PREPARED, REQUEST
from tests.wordwait.test_session import CUE_AT, MOST_SECONDS_TO_ACT, Page

NAME = "Station Blue"
BEFORE = ("West", "Pending")
AFTER = ("West", "Ready")


def _table(cells: tuple[str, ...]) -> Snapshot:
    nodes = window(["button", "row"])
    nodes["button"] = {"AXRole": "AXButton", "AXTitle": "Continue", "AXFrame": [10, 10, 130, 30]}
    fields = (NAME, *cells)
    children = [f"cell{index}" for index in range(len(fields))]
    nodes["row"] = {"AXRole": "AXRow", "AXFrame": [10, 60, 850, 30], "AXChildren": children}
    for index, label in enumerate(fields):
        frame = [10 + index * 180, 60, 175, 30]
        child = f"text{index}"
        nodes[children[index]] = {"AXRole": "AXCell", "AXFrame": frame, "AXChildren": [child]}
        nodes[child] = {"AXRole": "AXStaticText", "AXValue": label, "AXFrame": frame}

    return read(nodes)


def test_changing_one_cell_in_a_visible_row_needs_no_additional_turn() -> None:
    before, after = _table(BEFORE), _table(AFTER)
    page = Page(lambda now, ran: "", PREPARED, changed=lambda now, screen: before if now < CUE_AT else after)

    page.ask(REQUEST)

    assert page.ex.ran == ["press #1"]
    assert 0 <= page.ran_at[0] - CUE_AT <= MOST_SECONDS_TO_ACT
    assert not any(0 < moment < page.ran_at[0] for moment in page.brain.asked_at)


@pytest.mark.parametrize("cells", [
    ("East", "Ready"), ("Ready", "West"), ("West", "Ready", "Ready"), ("Ready",), ("West", "Not ready"),
])
def test_a_changed_layout_or_multiple_changes_cannot_trigger_a_row_action(cells: tuple[str, ...]) -> None:
    before, after = _table(BEFORE), _table(cells)
    page = Page(lambda now, ran: "", PREPARED, changed=lambda now, screen: before if now < CUE_AT else after)

    page.ask(REQUEST)

    assert not page.ex.ran


def test_unreadable_status_never_allows_an_unrelated_notice_to_imply_a_match() -> None:
    before = _table(("West", ""))
    after = replace(before, whole_texts=(*before.whole_texts, "Station Blue Ready"))
    page = Page(lambda now, ran: "", PREPARED, changed=lambda now, screen: before if now < CUE_AT else after)

    page.ask(REQUEST)

    assert not page.ex.ran


def test_sightings_associate_a_status_change_with_its_full_row() -> None:
    sightings = Sightings(lambda: 0.0)
    sightings.see("quick", _table(BEFORE))
    sightings.see("quick", _table(AFTER))

    assert "Station Blue West Ready" in sightings.note()
