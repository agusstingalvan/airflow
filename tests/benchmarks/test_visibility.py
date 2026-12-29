from __future__ import annotations

import pytest

from runtime import axtree, documentview
from runtime.snapshot import Snapshot
from tests.accessibility.test_controls import Nodes, window
from tests.benchmarks.test_document import Browser
from tests.support.axfakes import CountingAX

PRIVATE = "Private label"
VISIBLE = "Visible status"


def _window() -> Nodes:
    nodes = window(["location", "page"])
    nodes["location"] = {"AXRole": "AXTextField", "AXFrame": [10, 10, 200, 20], "AXValue": "Address"}
    nodes["page"] = {"AXRole": "AXWebArea", "AXURL": "https://example.com/", "AXFrame": [0, 50, 900, 550],
                     "AXChildren": ["group", "message", "button"]}
    nodes["group"] = {"AXRole": "AXGroup", "AXFrame": [10, 60, 400, 200], "AXChildren": ["text"]}
    nodes["text"] = {"AXRole": "AXStaticText", "AXFrame": [30, 80, 100, 20], "AXValue": PRIVATE}
    nodes["message"] = {"AXRole": "AXStaticText", "AXFrame": [30, 300, 150, 20], "AXValue": VISIBLE}
    nodes["button"] = {"AXRole": "AXButton", "AXFrame": [40, 340, 70, 25], "AXTitle": "Continue"}

    return nodes


def _assert_visible_only(snapshot: Snapshot) -> None:
    assert snapshot.binding is not None and snapshot.binding.path == (1,)
    assert VISIBLE in snapshot.document_texts()
    assert "Continue" in snapshot.serialize(values=True)
    assert PRIVATE not in snapshot.serialize(values=True)
    assert PRIVATE not in (*snapshot.texts, *snapshot.whole_texts, *snapshot.texts_out_of_view)
    assert not any(PRIVATE in row for row in snapshot.status_rows)
    assert not any(PRIVATE in mark.text for mark in snapshot.placed)


@pytest.mark.parametrize(("handle", "attribute", "reported"), [
    ("text", "AXHidden", True),
    ("group", "AXHidden", 1),
    ("group", "AXVisibleChildren", []),
    ("page", "AXVisibleChildren", ["message", "button"]),
    ("group", "AXVisibleChildren", ["different"]),
    ("text", "AXFrame", [30, 35, 100, 20]),
    ("text", "AXFrame", [30, 800, 100, 20]),
    ("text", "AXFrame", None),
])
@pytest.mark.parametrize("quick", [False, True])
def test_hidden_text_never_enters_the_document_projection(
        handle: str, attribute: str, reported: object, quick: bool) -> None:
    nodes = _window()
    nodes[handle][attribute] = reported
    snapshot = documentview.read(Browser(CountingAX(nodes)), quick=quick)

    _assert_visible_only(snapshot)


def test_a_hidden_cell_is_not_used_for_a_derived_label_or_a_status_change() -> None:
    nodes = _window()
    nodes["group"].update(AXRole="AXRow", AXChildren=["name", "text"])
    nodes["name"] = {"AXRole": "AXStaticText", "AXFrame": [10, 60, 100, 20], "AXValue": "Item"}
    nodes["text"]["AXHidden"] = True

    snapshot = documentview.read(Browser(CountingAX(nodes)))

    _assert_visible_only(snapshot)
    assert not snapshot.status_rows


def test_a_hidden_focused_field_cannot_be_added_back_as_an_unlisted_editor() -> None:
    nodes = _window()
    nodes["app"]["AXFocusedUIElement"] = "text"
    nodes["text"].update(AXRole="AXTextField", AXHidden=True, AXParent="group", AXTitle="Hidden field")
    nodes["group"]["AXParent"] = "page"
    snapshot = documentview.read(Browser(CountingAX(nodes)))

    _assert_visible_only(snapshot)
    assert not any(element.handle == "text" for element in snapshot.elements)


def test_a_hidden_document_is_not_a_target() -> None:
    nodes = _window()
    nodes["page"]["AXHidden"] = True

    snapshot = documentview.read(Browser(CountingAX(nodes)))

    assert not snapshot.binding and not snapshot.elements and not snapshot.texts


def test_visibility_uses_the_same_batched_reads_and_keeps_the_real_document_path() -> None:
    nodes = _window()
    nodes["win"]["AXVisibleChildren"] = ["page"]
    nodes["text"]["AXHidden"] = False
    nodes["group"]["AXVisibleChildren"] = ["text"]
    ordinary, restricted = CountingAX(nodes), CountingAX(nodes)

    axtree.capture(Browser(ordinary), menus=False)
    snapshot = documentview.read(Browser(restricted))

    assert snapshot.binding is not None and snapshot.binding.path == (1,)
    assert restricted.calls == ordinary.calls
    assert snapshot.binding.matches(restricted, 41)
    assert PRIVATE in snapshot.document_texts()
    assert not any("AXHidden" in names for _, names in ordinary.asked)
    assert all(any("AXHidden" in names for handle, names in restricted.asked if handle == node)
               for node in ("win", "page", "group", "text"))
    assert restricted.calls_for("text") == ordinary.calls_for("text") == 1


def test_a_focused_browser_field_is_not_projected_as_a_document_field() -> None:
    nodes = _window()
    nodes["app"]["AXFocusedUIElement"] = "location"
    nodes["location"]["AXValue"] = PRIVATE
    nodes["text"]["AXValue"] = VISIBLE

    snapshot = documentview.read(Browser(CountingAX(nodes)))

    _assert_visible_only(snapshot)
    assert all(element.handle != "location" for element in snapshot.elements)


def test_a_visible_focused_page_field_remains_usable() -> None:
    nodes = _window()
    nodes["app"]["AXFocusedUIElement"] = "text"
    nodes["text"].update(AXRole="AXTextField", AXHidden=False, AXTitle="Caption", AXValue="Shown")
    snapshot = documentview.read(Browser(CountingAX(nodes)))
    fields = [element for element in snapshot.elements if element.handle == "text"]

    assert len(fields) == 1 and fields[0].focused and fields[0].value == "Shown"


def test_a_control_above_the_document_is_not_visible_just_because_it_is_in_the_window() -> None:
    nodes = _window()
    nodes["text"].update(AXRole="AXButton", AXFrame=[20, 10, 120, 20], AXTitle=PRIVATE)

    snapshot = documentview.read(Browser(CountingAX(nodes)))

    _assert_visible_only(snapshot)
    assert not any(element.handle == "text" for element in snapshot.elements)


def test_text_outside_an_embedded_viewport_is_not_in_the_outer_document() -> None:
    nodes = _window()
    nodes["group"].update(AXRole="AXWebArea", AXFrame=[10, 180, 500, 100])

    snapshot = documentview.read(Browser(CountingAX(nodes)))

    _assert_visible_only(snapshot)
