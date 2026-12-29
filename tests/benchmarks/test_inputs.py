from __future__ import annotations

from dataclasses import replace

import pytest

from benchmark.desktop import DesktopTab
from benchmark.realtimebench.inputs import PageExecutor
from runtime import surface
from runtime.actions import parse_line
from runtime.moving.rules import goes_at_once
from runtime.safety import DenyAll
from runtime.snapshot import Snapshot
from tests.benchmarks.test_desktop import TAB, DocumentSession
from tests.support.axfakes import CountingAX

PAGE = (0, 80, 900, 650)
CANVAS = [20, 100, 800, 600]


def bound_canvas() -> tuple[Snapshot, PageExecutor]:
    session = DocumentSession("done")
    hands = PageExecutor(session.reader, DenyAll(), dry_run=True)
    snapshot = session._read_front(None)
    binding = replace(TAB.binding, page_frame=PAGE)
    hands.tab = DesktopTab(TAB.pid, binding)
    canvas = replace(snapshot.get(1), role="AXImage", kind=surface.SURFACE_KIND, frame=CANVAS.copy(),
                     label=surface.surface_label(CANVAS))

    return replace(snapshot, binding=binding, elements=[canvas]), hands


@pytest.mark.parametrize("line", ["hit #1 100 100", "press #1 100 100"])
def test_only_a_bound_native_canvas_can_use_verified_timed_clicks(line: str) -> None:
    snapshot, hands = bound_canvas()
    action = parse_line(line)

    assert goes_at_once(action, snapshot, hands)
    snapshot.elements[0].role = "AXWebArea"
    assert not goes_at_once(action, snapshot, hands)
    snapshot.elements[0].role = "AXImage"
    hands.reader.ax = CountingAX({"b1": {"AXParent": "another page"}})
    assert not goes_at_once(action, snapshot, hands)


def test_overflowing_canvas_and_a_browser_toolbar_are_refused() -> None:
    snapshot, hands = bound_canvas()
    snapshot.elements[0].frame[1] = 20
    assert not hands.permits_canvas_input(parse_line("hit #1 20 20"), snapshot)


class CanvasAX(CountingAX):
    def element_at(self, pid: int, x: float, y: float) -> str:
        """Hit the original drawing surface on the fake page."""
        return "b1"


def test_timed_input_checks_live_position_and_size_when_frame_is_missing() -> None:
    from tests.support.axfakes import FakeReader

    snapshot, hands = bound_canvas()
    canvas = {"AXRole": "AXImage", "AXParent": "page", "AXPosition": CANVAS[:2], "AXSize": CANVAS[2:]}
    nodes = {"app": {"AXFocusedWindow": "window"}, "window": {"AXChildren": ["page"]},
             "page": {"AXFrame": list(PAGE), "AXURL": TAB.binding.url}, "b1": canvas}
    hands.reader = FakeReader(CanvasAX(nodes))
    hands.tab = DesktopTab(hands.reader.front()["pid"], snapshot.binding)
    hands.canvas = snapshot.get(1)

    assert hands._can_click(50, 120)
    canvas["AXSize"] = [790, 600]
    assert not hands._can_click(50, 120)
    canvas["AXSize"] = CANVAS[2:]
    canvas["AXPosition"] = [26, 100]
    assert not hands._can_click(50, 120)
    canvas["AXPosition"] = CANVAS[:2]
    canvas["AXTitle"] = "New control"
    assert not hands._can_click(50, 120)


@pytest.mark.parametrize("key", ["a", "7"])
def test_bare_printable_keys_need_live_page_focus_and_a_single_surface(key: str) -> None:
    from benchmark.desktop import delegate
    from tests.benchmarks.test_desktop import PROMPT

    class Drawing(DocumentSession):
        def _read_front(self, heard: object) -> Snapshot:
            return replace(super()._read_front(heard), elements=snapshot.elements)

    snapshot, hands = bound_canvas()
    drawing = Drawing(f"key {key}")
    drawing.reader.ax.nodes["app"]["AXFocusedUIElement"] = "page"
    delegate(drawing, PROMPT, lambda: True, tab=TAB)

    assert drawing.ex.ran == [f"key {key}"]
    hands.reader.ax.nodes["app"]["AXFocusedUIElement"] = "group"
    assert not hands.tab.allows(snapshot, parse_line(f"key {key}"), hands.reader)


@pytest.mark.parametrize("line", ["key a", "key 7", "key cmd+a", "key shift+a"])
def test_printable_keys_cannot_type_into_a_form_or_use_modifiers(line: str) -> None:
    from benchmark.desktop import delegate
    from tests.benchmarks.test_desktop import PROMPT

    session = DocumentSession(line)
    session.reader.ax.nodes["app"]["AXFocusedUIElement"] = "page"
    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not session.ex.ran
