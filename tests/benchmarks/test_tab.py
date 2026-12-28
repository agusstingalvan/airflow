from dataclasses import replace

import pytest

from benchmark.desktop import delegate
from runtime.actions import Action
from runtime.snapshot import Snapshot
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
    snapshot = DocumentSession("done")._read_front(None)
    action = Action("drag", target=1, target2=2)
    assert TAB.allows(snapshot, action, None)

    changed = replace(snapshot, elements=[snapshot.get(1), replace(snapshot.get(2), in_web=False)])
    assert not TAB.allows(changed, action, None)
