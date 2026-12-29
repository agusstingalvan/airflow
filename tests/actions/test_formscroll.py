from __future__ import annotations

import pytest

from runtime.actions import Action
from runtime.binding import Binding
from runtime.result import DONE, FAILED, STOPPED
from runtime.snapshot import Element, Snapshot
from tests.actions.scroll_fakes import APP, FakeAX, FakePage, Keyboard, executor_for


class Panel(FakeAX):
    def __init__(self, page: FakePage, mode: str) -> None:
        super().__init__(page.ax.nodes)
        self.AS = self
        self.mode = mode
        self.events: list[str] = []
        self.nodes["inner"] = {"AXRole": "AXScrollArea", "AXParent": "area", "AXVerticalScrollBar": "innerbar",
                               "AXFrame": [25, 50, 500, 250], "AXContents": ["content"]}
        self.nodes["area"]["AXParent"] = "win"
        self.nodes["content"] = {"AXFrame": [25, 50, 500, 750], "AXParent": "inner"}
        self.nodes["innerbar"] = {"AXValue": 0.0, "AXMinValue": 0.0, "AXMaxValue": 1.0}
        self.nodes["field"] = {"AXRole": "AXTextField", "AXFocused": True, "AXParent": "content", "AXValue": "draft"}

    def AXUIElementPerformAction(self, handle: str, action: str) -> int:
        """Simulate an inner scroll, ignored action or wrong panel."""
        self.events.append(handle)
        if self.mode == "moved":
            self.nodes["innerbar"]["AXValue"] = 0.5
        if self.mode == "outer":
            self.nodes["bar"]["AXValue"] = 0.7
            self.nodes["field"]["AXFocused"] = False
        return 0

    def set_attr(self, handle: str, name: str, value: float) -> int:
        """Accept a fallback on the inner bar only."""
        self.events.append(handle)
        assert handle == "innerbar" and name == "AXValue"
        self.nodes[handle][name] = value
        return 0


def _screen() -> Snapshot:
    field = Element(1, "AXTextField", "textfield", "Name", focused=True, handle="field", frame=[30, 70, 120, 25])
    return Snapshot(dict(APP), elements=[field], binding=Binding("win"))


@pytest.mark.parametrize(("mode", "expected"), [("moved", ["inner"]), ("ignored", ["inner", "innerbar"])])
def test_form_scroll_stays_inside_the_focused_panel(mode: str, expected: list[str]) -> None:
    page, keyboard = FakePage(), Keyboard()
    page.ax = panel = Panel(page, mode)
    result = executor_for(page, keyboard).run(Action("scroll", text="down"), _screen(), "en")
    assert result.status == DONE and panel.events == expected
    assert panel.nodes["innerbar"]["AXValue"] == 0.5 and page.place == 0.0
    assert not keyboard.codes and panel.nodes["field"]["AXValue"] == "draft"


def test_a_change_elsewhere_or_lost_focus_cannot_prove_the_scroll() -> None:
    page = FakePage()
    page.ax = panel = Panel(page, "outer")
    result = executor_for(page, Keyboard()).run(Action("scroll", text="down"), _screen(), "en")
    assert result.status == FAILED and panel.events == ["inner"]


def test_a_stop_prevents_the_panel_action() -> None:
    page = FakePage()
    page.ax = panel = Panel(page, "moved")
    executor = executor_for(page, Keyboard())
    executor.stop.set()
    assert executor.run(Action("scroll", text="down"), _screen(), "en").status == STOPPED
    assert not panel.events


def test_a_lost_focus_before_dispatch_must_not_scroll_the_outer_page() -> None:
    page = FakePage()
    page.ax = panel = Panel(page, "moved")
    panel.nodes["field"]["AXFocused"] = False
    result = executor_for(page, Keyboard()).run(Action("scroll", text="down"), _screen(), "en")
    assert result.status == FAILED and page.place == 0.0 and not panel.events


class ReplacedBar(Panel):
    def attr_raw(self, handle: object, name: str) -> object:
        """Rebuild the inner panel while the fallback estimates its scroll distance."""
        if name == "AXContents":
            self.nodes["inner"]["AXVerticalScrollBar"] = "replacement"

        return super().attr_raw(handle, name)

    def set_attr(self, handle: str, name: str, value: float) -> int:
        """Record any attempt to write to the changed panel."""
        self.events.append(handle)
        return 0


def test_a_changed_bar_cannot_receive_a_fallback_for_its_predecessor() -> None:
    page = FakePage()
    page.ax = panel = ReplacedBar(page, "ignored")
    result = executor_for(page, Keyboard()).run(Action("scroll", text="down"), _screen(), "en")

    assert result.status == FAILED and panel.events == ["inner"]
