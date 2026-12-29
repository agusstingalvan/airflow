from __future__ import annotations

from dataclasses import replace

import pytest

from runtime.binding import Binding
from runtime.progress.tracker import Progress
from runtime.session_types import Report
from runtime.snapshot import Snapshot
from runtime.wordwait.rows import changed_status
from runtime.wordwait.words import AwaitedWords
from tests.accessibility.test_controls import read, window
from tests.wordwait.test_session import CUE_AT, Page
from tests.wordwait.test_threshold import REQUEST


def table(headings: tuple[str, ...], values: tuple[str, ...]) -> Snapshot:
    """Build a single visible table with typed column headers."""
    nodes = window(["button", "table"])
    nodes["button"] = {"AXRole": "AXButton", "AXTitle": "Continue", "AXFrame": [10, 10, 100, 25]}
    nodes["table"] = {"AXRole": "AXTable", "AXChildren": ["header", "row"], "AXFrame": [10, 50, 820, 120]}
    for group, top, cells in (("header", 50, headings), ("row", 90, values)):
        children = [f"{group}{index}" for index in range(len(cells))]
        nodes[group] = {"AXRole": "AXRow", "AXChildren": children, "AXFrame": [10, top, 820, 30]}
        for index, name in enumerate(children):
            frame = [10 + index * 150, top, 145, 30]
            nodes[name] = {"AXRole": "AXCell", "AXFrame": frame, "AXChildren": [name + "text"],
                           "AXSubrole": "AXColumnHeader" if group == "header" else ""}
            nodes[name + "text"] = {"AXRole": "AXStaticText", "AXValue": cells[index], "AXFrame": frame}

    return read(nodes)


def test_a_column_follows_its_header_after_reordering() -> None:
    before = table(("Name", "Level", "Count"), ("Tank", "68%", "45"))
    after = table(("Name", "Count", "Level"), ("Tank", "45", "70%"))
    page = Page(lambda now, ran: "", 'wait words "Tank" "Level" ">= 70%"\npress #1',
                changed=lambda now, screen: before if now < CUE_AT else after)
    page.ask(REQUEST)
    assert page.ex.ran == ["press #1"]


@pytest.mark.parametrize(("headers", "values"), [
    (("Name", "Count", "Level"), ("Tank", "78%", "68%")),
    (("Name", "Level", "Level"), ("Tank", "78%", "68%")),
    (("Name", "Count", "Level"), ("Tank", "45", "78")),
    (("Name", "Other", "Level"), ("Tank", "45", "78%")),
    (("Name", "Count", "Level"), ("Tank", "46", "78%")),
])
def test_ambiguous_or_unrelated_changes_do_not_release_a_line(headers: tuple[str, ...], values: tuple[str, ...]) -> None:
    before = table(("Name", "Level", "Count"), ("Tank", "68%", "45"))
    words = AwaitedWords(("Tank", "Level", ">= 70%"), "en")
    assert changed_status(before, table(headers, values), words) is None


@pytest.mark.parametrize(("language", "command", "headers"), [
    ("en", "order 12 bolts", ("Item", "Confirmed", "Pending")),
    ("es", "pedí 12 bolts", ("Artículo", "Confirmado", "Pendiente")),
])
def test_outstanding_units_are_not_ordered_twice(language: str, command: str, headers: tuple[str, ...]) -> None:
    progress = Progress(Report(language, command), [], None)
    screen = table(headers, ("Bolts", "4", "5"))
    progress.observe(screen)
    assert any("4 confirmed, 5 pending, 3 remaining" in note for note in progress.planning(True))
    assert "bolts" not in " ".join(progress.planning(False))
    assert progress.request_finish()
    progress.observe(table(headers, ("Bolts", "4", "10")))
    assert any("2 over" in note for note in progress.planning(True))
    progress.observe(table(headers, ("Bolts", "12", "0")))
    assert not progress.request_finish()
    assert progress.report.finished


def test_ambiguous_amounts_are_not_guessed() -> None:
    screen = table(("Item", "Completed", "Pending"), ("Bolts", "4", "5"))
    progress = Progress(Report("en", "order 12 bolts or 20 bolts"), [], None)
    progress.observe(replace(screen, duplicate_row_names=frozenset({"bolts"})))
    assert not progress.planning(True)


def test_a_different_window_cannot_settle_the_same_item() -> None:
    headers = ("Item", "Confirmed", "Pending")
    progress = Progress(Report("en", "order 12 bolts"), [], None)
    progress.observe(table(headers, ("Bolts", "4", "8")))
    other = replace(table(headers, ("Bolts", "12", "0")), binding=Binding("other"))
    progress.observe(other)
    assert progress.request_finish()
    assert not progress.report.finished


def test_a_partial_quantity_cannot_become_a_final_result_when_the_row_disappears() -> None:
    headers = ("Item", "Confirmed", "Pending")
    progress = Progress(Report("en", "order 12 bolts"), [], None)
    progress.observe(table(headers, ("Bolts", "4", "8")))
    progress.observe(Snapshot({}, texts=["New form"]))
    assert progress.request_finish()
    assert not progress.request_finish()
    assert progress.report.error and not progress.report.finished
