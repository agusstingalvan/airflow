from dataclasses import replace

import pytest

from benchmark.desktop import DesktopTab, delegate
from runtime import axtree, surface
from runtime.actions import Action, parse_line
from runtime.snapshot import Snapshot
from tests.accessibility.test_controls import window
from tests.benchmarks.test_desktop import PROMPT, TAB, DocumentSession
from tests.support.axfakes import CountingAX, FakeReader
from tests.support.longtask_fakes import Planner


def test_only_the_bound_document_can_supply_a_turn() -> None:
    session = DocumentSession("press #1", other=True)
    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not session.brain.turns
    assert not session.ex.ran


@pytest.mark.parametrize("line", ["press #1", 'type #1 "text"', "key return", "scroll down", "drag #1 #2"])
def test_actions_require_a_page_control_or_page_focus(line: str) -> None:
    session = DocumentSession(line, in_web=False)
    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not session.ex.ran


class ChangingSession(DocumentSession):
    def _read_front(self, heard: object) -> Snapshot:
        self.other = bool(self.ex.ran)
        return super()._read_front(heard)


def test_the_same_document_is_required_on_subsequent_turns() -> None:
    session = ChangingSession(Planner(["press #1", "press #2", "done"]))
    report = delegate(session, PROMPT, lambda: True, tab=TAB)

    assert report.stopped
    assert session.ex.ran == ["press #1"]
    assert len(session.brain.turns) == 1
    assert session._boundary is None


@pytest.mark.parametrize("parent", ["page", "window", None])
def test_keys_follow_the_focus_chain(parent: str | None) -> None:
    nodes = {"app": {"AXFocusedUIElement": "focused"}, "focused": {"AXParent": parent}}
    reader = FakeReader(CountingAX(nodes))
    snapshot = DocumentSession("done")._read_front(None)

    assert TAB.allows(snapshot, Action("key", text="left"), reader) is (parent == "page")


def test_drag_requires_two_page_controls() -> None:
    session = DocumentSession("done")
    snapshot = session._read_front(None)
    action = Action("drag", target=1, target2=2)
    assert TAB.allows(snapshot, action, session.reader)

    changed = replace(snapshot, elements=[snapshot.get(1), replace(snapshot.get(2), in_web=False)])
    assert not TAB.allows(changed, action, session.reader)


@pytest.mark.parametrize("layout", ["single", "nested", "siblings"])
def test_only_one_top_level_document_can_supply_the_task(layout: str) -> None:
    nodes = window(["page", "frame"] if layout == "siblings" else ["page"])
    nodes["page"] = {"AXRole": "AXWebArea", "AXURL": TAB.binding.url, "AXFrame": [0, 0, 450, 600],
                     "AXChildren": ["frame"] if layout == "nested" else []}
    if layout != "single":
        left = 450 if layout == "siblings" else 20
        nodes["frame"] = {"AXRole": "AXWebArea", "AXURL": TAB.binding.url, "AXFrame": [left, 30, 400, 400]}

    reader = FakeReader(CountingAX(nodes))
    snapshot = axtree.capture(reader, app={"pid": TAB.pid, "bundle_id": "com.google.Chrome"}, menus=False)
    tab = DesktopTab.from_snapshot(snapshot)

    if layout != "single":
        assert reader.ax.calls_for("frame") > 0

    if layout == "siblings":
        assert tab is None
    else:
        assert tab is not None and tab.binding.page == "page"


@pytest.mark.parametrize("handle", ["b1", "b2"])
def test_both_ends_of_a_drag_must_belong_to_the_bound_page_even_when_marked_web(handle: str) -> None:
    session = DocumentSession("done")
    snapshot = session._read_front(None)
    session.reader.ax.nodes[handle]["AXParent"] = "other"

    assert not TAB.allows(snapshot, parse_line("drag #1 #2"), session.reader)


@pytest.mark.parametrize("line", ["key tab", "scroll down"])
def test_one_focus_check_cannot_authorize_repeated_actions(line: str) -> None:
    session = DocumentSession("done")
    snapshot = session._read_front(None)

    assert TAB.allows(snapshot, parse_line(line), session.reader)
    assert not TAB.allows(snapshot, parse_line(f"{line} x2"), session.reader)


@pytest.mark.parametrize("line", ["steer #1 40 50", "aim #1 40 50 60 10", "place #1 40 2"])
def test_actions_that_send_arrows_need_page_focus_even_for_a_valid_control(line: str) -> None:
    session = DocumentSession("done")
    snapshot = session._read_front(None)
    canvas = replace(snapshot.get(1), role="AXImage", kind=surface.SURFACE_KIND, frame=[0, 0, 800, 600])
    snapshot = replace(snapshot, elements=[canvas])
    action = parse_line(line)

    assert TAB.allows(snapshot, action, session.reader)
    session.reader.ax.nodes["app"]["AXFocusedUIElement"] = "window"
    assert not TAB.allows(snapshot, action, session.reader)
