from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

import pytest

from benchmark.desktop import DesktopTab, Template, delegate
from runtime.binding import Binding
from runtime.snapshot import Snapshot
from tests.support.axfakes import CountingAX, FakeReader
from tests.support.longtask_fakes import BoardSession, Planner

RULES = "\n\nKeep this tab open. Do not start the next task. The example mentions checkout."
TEMPLATE = Template(len(RULES), sha256(RULES.encode()).hexdigest())
TASK = "Draw a square on the board."
PROMPT = TASK + RULES
DOCUMENT = Binding("window", (0,), "page", "https://realtimeagents.org/arena/run/test")
TAB = DesktopTab(3, DOCUMENT)


class DocumentSession(BoardSession):
    def __init__(self, line: str | Planner, *, in_web: bool = True, other: bool = False) -> None:
        super().__init__(line if isinstance(line, Planner) else Planner([line, "done"]))
        self.other, self.in_web = other, in_web
        parent = "page" if in_web else "window"
        self.reader.ax = CountingAX({"app": {"AXFocusedUIElement": "group"}, "b1": {"AXParent": "group"},
                                    "group": {"AXParent": parent}, "b2": {"AXParent": parent}})

    def _read_front(self, heard: object) -> Snapshot:
        snap = super()._read_front(heard)
        binding = replace(DOCUMENT, page="other") if self.other else DOCUMENT
        return replace(snap, binding=binding, elements=[replace(e, in_web=self.in_web) for e in snap.elements])


def test_a_fixed_suffix_never_authenticates_an_ambiguous_task() -> None:
    assert TEMPLATE.accepts(PROMPT)
    assert not TEMPLATE.accepts("Do not delete that." + RULES)
    assert not TEMPLATE.accepts("Do not proceed, send it." + RULES)
    assert not TEMPLATE.accepts(" " + RULES)
    assert not TEMPLATE.accepts(PROMPT + " extra")
    assert not TEMPLATE.accepts(PROMPT.replace("checkout", "anything"))


def test_the_planner_gets_the_whole_launcher_prompt() -> None:
    planner = Planner(["done"])
    session = DocumentSession(planner)

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert planner.turns[0]["transcript"] == PROMPT


@pytest.mark.parametrize("line", ['open_url "https://example.com"', "key cmd+l", "key cmd+w", 'open_app "Notes"'])
def test_a_launcher_task_cannot_request_navigation_or_an_app(line: str) -> None:
    session = DocumentSession(Planner([line]))

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not session.ex.ran


def test_a_lost_tab_blocks_the_planned_action() -> None:
    session = DocumentSession(Planner(["press #1"]))

    delegate(session, PROMPT, lambda: False, tab=TAB)

    assert not session.ex.ran


def test_a_page_action_is_still_available_in_the_original_tab() -> None:
    session = DocumentSession(Planner(["press #1", "done"]))

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert session.ex.ran == ["press #1"]


@pytest.mark.parametrize("url", ["http://realtimeagents.org/", "https://realtimeagents.org.example.com/",
                                  "https://realtimeagents.org@other.test/", "https://other.test/"])
def test_another_origin_cannot_receive_the_simulation_instructions(url: str) -> None:
    snapshot = Snapshot(app={"pid": 3, "bundle_id": "com.google.Chrome"}, binding=Binding("window", (), "tab", url))

    assert DesktopTab.from_snapshot(snapshot) is None


def test_losing_the_tab_stops_the_episode_before_the_next_planner_turn() -> None:
    planner = Planner(["press #1", "done"])
    session = DocumentSession(planner)

    report = delegate(session, PROMPT, lambda: False, tab=TAB)

    assert report.stopped and not planner.turns
    assert not session.ex.stop.is_set()


def test_the_same_address_in_a_different_tab_is_not_the_original_document() -> None:
    url = "https://realtimeagents.org/arena/run/test"
    tab = DesktopTab(41, Binding("window", (0,), "first", url))
    nodes = {"app": {"AXFocusedWindow": "window"}, "window": {"AXChildren": ["first"]},
             "first": {"AXURL": url}, "second": {"AXURL": url}}
    reader = FakeReader(CountingAX(nodes))

    assert tab.current(reader, reader.ax)
    nodes["window"]["AXChildren"] = ["second"]
    assert not tab.current(reader, reader.ax)


def test_action_timing_never_includes_a_payload_or_error_detail(capsys: pytest.CaptureFixture[str]) -> None:
    from benchmark.desktop import trace_action

    trace_action('  done     type #5 "secret" (details)')
    trace_action('  failed   unexpected "private"')
    trace_action('  other    press #1')

    timestamp, status, verb = capsys.readouterr().out.split()
    assert float(timestamp) > 0
    assert (status, verb) == ("done", "type")
