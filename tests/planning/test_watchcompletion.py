from __future__ import annotations

import pytest

from runtime.judging.completion import NOT_DONE
from tests.support.watch_fakes import TimedPlanner, WatchedPage

REQUEST = "Open the queue. When processing ends, archive the report."
PREPARE = 'press #1\nwait "processing ends"'
CLAIM = 'answer "Archived."'


@pytest.mark.parametrize("claim", [CLAIM, CLAIM + "\ndone", "done"])
def test_a_watch_reminder_cannot_replace_the_check_after_partial_work(claim: str) -> None:
    replies = [PREPARE, claim, claim, "press #2", "done", "done"]
    page = WatchedPage(TimedPlanner(lambda screen, turn: replies[turn] if turn < len(replies) else "done"),
                       lambda now, ran: "Archived" if "press #2" in ran else "Processing ended",
                       probability_done=0.1)
    page.seeing = True

    report = page.ask(REQUEST)

    assert page.ex.ran == ["press #1", "press #2"]
    assert any(NOT_DONE in line for line in page.brain.turns[3]["history"])
    assert report.finished and not report.error


def test_an_unmet_watch_that_did_no_work_can_report_why_it_ended() -> None:
    replies = ['wait "processing ends"', 'answer "The job was canceled."']
    page = WatchedPage(TimedPlanner(lambda screen, turn: replies[min(turn, 1)]),
                       lambda now, ran: "Canceled", probability_done=0.0)
    page.seeing = True

    report = page.ask("When processing ends, archive the report.")

    assert report.finished and report.answer == "The job was canceled."
    assert not page.ex.ran and not page.judge.asked
