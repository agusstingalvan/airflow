from dataclasses import replace

from runtime.desktopstate.guard import REVISION_KEY, RecordedRevision
from runtime.desktopstate.schema import DesktopRevisions, StructuralRevision
from runtime.snapshot import Snapshot
from tests.support.watch_fakes import LIMITS, TURN_SECONDS
from tests.wordwait.test_session import CUE, PREPARED, QUIET, Page


def test_a_read_that_returns_after_the_wait_ceiling_cannot_release_an_action() -> None:
    page = Page(lambda now, ran: QUIET, PREPARED)
    read = page._window_only

    def slow_read() -> Snapshot:
        page.reader.now += LIMITS["wait_ceiling_s"] + TURN_SECONDS
        return replace(read(), texts=[CUE])

    page._window_only = slow_read
    page.ask_it()

    assert not page.ex.ran
    assert len(page.read_at) == 1


def test_a_partial_read_is_not_evidence_that_text_disappeared() -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        return replace(screen, texts=[], stats={"window": {"truncated": "nodes"}}) if now > 3 else screen

    page = Page(lambda now, ran: "Busy", 'wait gone "Busy"\npress #1', changed=changed)
    page.ask("When the notice is gone, press the button.")

    assert not page.ex.ran


def test_a_change_during_a_read_does_not_release_an_action_until_a_stable_read() -> None:
    revision = StructuralRevision(1, "window", DesktopRevisions())
    stale = {REVISION_KEY: RecordedRevision(revision, is_stale=True)}

    def changed(now: float, screen: Snapshot) -> Snapshot:
        return replace(screen, stats=stale) if 3 <= now < 5 else screen

    page = Page(lambda now, ran: QUIET if now < 3 else CUE, PREPARED, changed=changed)
    page.ask_it()

    assert len(page.ran_at) == 1
    assert 5 <= page.ran_at[0] < 5.4
