from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

import pytest

from benchmark.desktop import DesktopTab, Template, delegate
from runtime.binding import Binding
from runtime.snapshot import Element, Snapshot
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


def test_counted_keys_are_checked_and_sent_one_at_a_time() -> None:
    session = DocumentSession("key left x2")

    report = delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not report.stopped
    assert session.ex.ran == ["key left", "key left"]


def test_counted_keys_stop_when_focus_leaves_the_document() -> None:
    session = DocumentSession("key left x3")

    def current() -> bool:
        if session.ex.ran:
            session.reader.ax = CountingAX({"app": {"AXFocusedUIElement": "window"}})
        return True

    delegate(session, PROMPT, current, tab=TAB)

    assert session.ex.ran == ["key left"]


def test_a_named_control_is_resolved_before_the_document_check() -> None:
    session = DocumentSession('press button "Control 1"')

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert session.ex.ran == ["press #1"]


def test_a_named_control_cannot_escape_the_document_check() -> None:
    session = DocumentSession('press button "Control 1"', in_web=False)

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not session.ex.ran


def test_lost_control_discards_the_reply_and_replans_in_the_same_document() -> None:
    session = DocumentSession(Planner(["press #999\npress #2", "press #1", "done"]))

    report = delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not report.stopped
    assert session.ex.ran == ["press #1"]
    assert len(session.brain.turns) >= 2


def test_the_planner_can_recover_from_an_unavailable_shortcut() -> None:
    planner = Planner(["key cmd+-", "press #1", "done"])
    session = DocumentSession(planner)

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert "current document only" in " ".join(planner.turns[0]["notes"])
    assert session.ex.ran == ["press #1"]


def test_document_guidance_offers_a_permitted_fresh_view_instead_of_page_text() -> None:
    planner = Planner(["read", "press #1", "done"])
    session = DocumentSession(planner)

    delegate(session, PROMPT, lambda: True, tab=TAB)

    guidance = " ".join(planner.turns[0]["notes"])
    assert "open, menu and read are unavailable" in guidance and "use look" in guidance
    assert session.ex.ran == ["press #1"]


WAIT = 'wait words "Upload" "finished"'
BUTTON = Element(1, "AXButton", "button", "Continue", handle="b1", in_web=True)
FIELD = Element(2, "AXTextField", "textfield", "Caption", handle="b2", in_web=True)


class ChangingDocument(DocumentSession):
    def __init__(self, plan: str | Planner, before: list[Element], after: list[Element]) -> None:
        super().__init__(plan)
        self.before, self.after, self.reads = before, after, 0

    def _window_only(self) -> Snapshot:
        self.reads += 1
        return self._read_front(None)

    def _read_front(self, heard: object) -> Snapshot:
        snapshot = super()._read_front(heard)
        if not self.reads:
            return replace(snapshot, elements=self.before, texts=["Uploading"])

        return replace(snapshot, elements=self.after, texts=["Upload finished"])


@pytest.mark.parametrize(("line", "expected"), [
    ('press button "Continue"', "press #1"),
    ('type textfield "Caption" "Sky"', 'type #2 "Sky"'),
])
def test_a_named_control_can_appear_with_the_awaited_text(line: str, expected: str) -> None:
    session = ChangingDocument(f"{WAIT}\n{line}", [], [BUTTON, FIELD])

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert session.ex.ran == [expected]


@pytest.mark.parametrize("line", ["press #1", 'press button "Continue"'])
def test_the_document_checks_the_relocated_control_instead_of_its_old_number(line: str) -> None:
    session = ChangingDocument(f"{WAIT}\n{line}", [BUTTON], [replace(BUTTON, id=2)])

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert session.ex.ran == ["press #2"]


@pytest.mark.parametrize("after", [
    [replace(BUTTON, handle="b2"), replace(BUTTON, id=2)],
    [replace(BUTTON, in_web=False)],
    [replace(BUTTON, secure=True)],
    [replace(BUTTON, handle="detached")],
    [replace(BUTTON, enabled=False)],
    [replace(BUTTON, offscreen=True)],
    [replace(BUTTON, selected=True)],
])
def test_a_named_control_after_a_wait_must_be_unique_and_inside_the_document(after: list[Element]) -> None:
    session = ChangingDocument(f'{WAIT}\npress button "Continue"', [BUTTON], after)

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not session.ex.ran


def test_a_reused_number_cannot_redirect_a_prepared_action() -> None:
    session = ChangingDocument(f"{WAIT}\npress #1", [BUTTON], [replace(BUTTON, label="Cancel", handle="b2")])

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert not session.ex.ran


def test_the_same_disabled_control_can_become_available_under_a_new_number() -> None:
    session = ChangingDocument('wait enabled "Continue"\npress button "Continue"',
                               [replace(BUTTON, enabled=False)], [replace(BUTTON, id=2)])

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert session.ex.ran == ["press #2"]


def test_a_prepared_number_is_checked_on_its_live_handle_even_when_the_old_id_is_outside() -> None:
    other = replace(BUTTON, label="Other", handle="other", in_web=False)
    session = ChangingDocument(f"{WAIT}\npress #1", [BUTTON], [other, replace(BUTTON, id=2)])

    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert session.ex.ran == ["press #2"]


def test_a_prepared_name_survives_an_intervening_turn_without_becoming_a_number() -> None:
    class InterruptedDocument(ChangingDocument):
        def _read_front(self, heard: object) -> Snapshot:
            snapshot = super()._read_front(heard)
            if 0 < self.reads < 3:
                return replace(snapshot, elements=[], texts=["Notice"])
            return snapshot

    planner = Planner([f'{WAIT}\npress button "Continue"', "wait", "done"])
    session = InterruptedDocument(planner, [], [BUTTON])
    delegate(session, PROMPT, lambda: True, tab=TAB)

    assert session.ex.ran == ["press #1"]
    assert len(planner.turns) >= 2
