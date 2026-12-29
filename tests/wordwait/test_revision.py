from dataclasses import replace

import pytest

from runtime.binding import Binding
from runtime.desktopstate.guard import REVISION_KEY, RecordedRevision
from runtime.desktopstate.schema import DesktopRevisions, StructuralRevision
from runtime.snapshot import Snapshot
from tests.support.watch_fakes import LIMITS, TURN_SECONDS
from tests.wordwait.test_session import CUE, CUE_AT, MOST_SECONDS_TO_ACT, PREPARED, QUIET, Page, cued

DOCUMENT = Binding("front", page="current")


def _revised(screen: Snapshot, *, stale: bool) -> Snapshot:
    token = StructuralRevision(screen.app["pid"], screen.window, DesktopRevisions())
    stats = {REVISION_KEY: RecordedRevision(token, is_stale=stale)}

    return replace(screen, binding=DOCUMENT, stats=stats)


def test_a_stale_first_read_can_be_replaced_before_waiting_on_a_redrawn_page() -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        revised = _revised(screen, stale=now < 2)
        controls = [replace(item, handle=object()) for item in revised.elements]
        return replace(revised, elements=controls, texts=[*screen.texts, f"Elapsed {now:.2f}"])

    page = Page(cued, PREPARED, changed=changed)
    page.ask_it()

    assert page.ex.ran == ["press #1"]
    assert 0 <= page.ran_at[0] - CUE_AT <= MOST_SECONDS_TO_ACT
    assert not any(0 < moment < page.ran_at[0] for moment in page.brain.asked_at)


@pytest.mark.parametrize("period", [0.05, 0.10, 0.15, 0.20])
def test_periodic_content_updates_cannot_keep_the_reader_locked_onto_the_same_tick(period: float) -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        tick = (now - TURN_SECONDS) / period
        return _revised(screen, stale=now > 0 and abs(tick - round(tick)) < 0.001)

    page = Page(cued, PREPARED, changed=changed)
    page.ask_it()

    assert page.ex.ran == ["press #1"]
    assert 0 <= page.ran_at[0] - CUE_AT <= MOST_SECONDS_TO_ACT


@pytest.mark.parametrize("other", [Binding("other", page="current"), Binding("front", page="other")])
def test_changing_the_window_or_document_even_briefly_stops_a_refresh(other: Binding) -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        revised = _revised(screen, stale=now < 2)
        return replace(revised, binding=other) if 1 <= now < 2 else revised

    page = Page(cued, PREPARED, changed=changed)
    page.ask_it()

    assert not page.ex.ran
    assert "another window" in page.history(1)


def test_a_new_baseline_needs_a_valid_revision_and_a_complete_read() -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        revised = _revised(screen, stale=now < 2)
        if 2 <= now < 4:
            return replace(revised, stats={})
        if 4 <= now < 6:
            revised.stats["window"] = {"unread": 1}
        return revised

    page = Page(lambda now, ran: QUIET if now < 5 else CUE, PREPARED, changed=changed)
    page.ask_it()

    assert not page.ex.ran
    assert "already said" in page.history(1)


def test_establishing_a_new_baseline_does_not_extend_the_wait() -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        return _revised(screen, stale=now < 4)

    deadline = TURN_SECONDS + LIMITS["wait_ceiling_s"]
    page = Page(lambda now, ran: QUIET if now < deadline else CUE, PREPARED, changed=changed)
    page.ask_it()

    assert not page.ex.ran
    assert page.brain.asked_at[1] == pytest.approx(deadline)


def test_the_same_wait_repeated_when_the_text_was_always_absent_never_runs_the_action() -> None:
    page = Page(lambda now, ran: QUIET, 'wait gone "Busy"\npress #1', "wait")
    page.ask("When the notice is gone, press the button.")

    assert not page.ex.ran


def test_a_replacement_baseline_cannot_borrow_the_previous_wait_for_the_same_words() -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        return _revised(screen, stale=0 < now < 3)

    page = Page(lambda now, ran: CUE if now < 5 else f"{CUE} | Another parcel was delivered",
                PREPARED, "wait", changed=changed)
    page.ask_it()

    assert not page.ex.ran
    assert "already said" in page.history(2)


def test_losing_revision_evidence_at_the_event_cannot_release_an_action() -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        revised = _revised(screen, stale=now < 2)
        return replace(revised, stats={}) if now >= CUE_AT else revised

    page = Page(cued, PREPARED, changed=changed)
    page.ask_it()

    assert not page.ex.ran


def test_an_ambiguous_document_during_refresh_cannot_release_an_action() -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        revised = _revised(screen, stale=now < 2)
        return replace(revised, binding=replace(DOCUMENT, multiple_pages=True)) if now >= 2 else revised

    page = Page(cued, PREPARED, changed=changed)
    page.ask_it()

    assert not page.ex.ran


def test_a_permanently_stale_baseline_never_offers_to_rearm_an_unverified_wait() -> None:
    page = Page(cued, PREPARED, changed=lambda now, screen: _revised(screen, stale=True))
    page.ask_it()

    assert not page.ex.ran
    assert "cannot verify" in page.history(1)
    assert page.brain.asked_at[1] == pytest.approx(TURN_SECONDS + LIMITS["wait_ceiling_s"])


@pytest.mark.parametrize("after", [TURN_SECONDS, TURN_SECONDS + 0.3])
def test_settling_after_an_action_cannot_drop_the_initial_revision_requirement(after: float) -> None:
    def changed(now: float, screen: Snapshot) -> Snapshot:
        revised = _revised(screen, stale=False)
        return revised if now <= after else replace(revised, stats={})

    page = Page(cued, f"press #2\n{PREPARED}", changed=changed)
    page.ask_it()

    assert page.ex.ran == ["press #2"]
