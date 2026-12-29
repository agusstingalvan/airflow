from __future__ import annotations

from collections.abc import Sequence

import pytest

from runtime.judge.schema import Answer, Evidence, Question
from runtime.judging.completion import Completion, should_replan
from runtime.judging.evidence import EvidenceRequest
from runtime.progress.described import visible_goal
from runtime.progress.tracker import Progress, UNVERIFIED
from runtime.session_types import Report
from runtime.snapshot import Snapshot
from tests.planning.test_judging_completion import Judge, judging_for


@pytest.mark.parametrize(("language", "command"), [
    ("en", "wait until you see Alpha and wait until you see Beta"),
    ("es", "esperá hasta ver Alpha y esperá hasta ver Beta"),
])
def test_the_last_visible_result_cannot_close_both_goals(language: str, command: str) -> None:
    report = Report(language, command)
    progress = Progress(report, [], visible_goal(command, language))
    assert progress.observe(Snapshot({}, texts=["Beta"]))
    assert not report.finished
    assert any("1 pending" in note and "2 verified" in note for note in progress.planning(True))
    assert progress.observe(Snapshot({}, texts=["Alpha"]))
    assert progress.request_finish()
    assert not report.finished
    assert not progress.observe(Snapshot({}, texts=["Alpha", "Beta"]))
    assert report.finished


class Partial(Judge):
    def decide(self, questions: Sequence[Question], evidence: Evidence, timeout_in_seconds: float) -> list[Answer]:
        """Return a confident global result despite one outstanding item."""
        self.asked.append((questions[-1].name, timeout_in_seconds))
        return [Answer(question.name, self.probabilities.get(question.name, 1.0), backend=self.name)
                for question in questions]


def test_one_partial_item_blocks_a_repeat_even_after_global_approval() -> None:
    judge = Partial({"objective_2": 0.1})
    checking = judging_for(judge)
    report = Report("en", "reserve two seats and book one room")
    progress = Progress(report, [], None)
    screen = Snapshot({}, texts=["Two seats confirmed", "Room pending"])
    progress.observe(screen)
    completion = Completion(progress, EvidenceRequest(report, screen))
    assert should_replan(completion, checking)
    assert any("1 verified" in note and "2 pending" in note for note in progress.planning(True))
    assert not should_replan(completion, checking)
    assert not report.finished and report.error == UNVERIFIED


def test_a_new_check_can_verify_all_items() -> None:
    judge = Partial({"objective_1": 0.2})
    checking = judging_for(judge)
    report = Report("es", "reservá dos plazas y comprá un pase")
    progress = Progress(report, [], None)
    for expected, status in [(True, "Pendiente"), (False, "Confirmado")]:
        screen = Snapshot({}, texts=[status])
        progress.observe(screen)
        assert should_replan(Completion(progress, EvidenceRequest(report, screen)), checking) is expected
        judge.probabilities.clear()
    assert report.finished and len(judge.asked) == 2


def test_quoted_instructions_remain_one_task() -> None:
    report = Report("en", 'write "reserve two seats and book one room"')
    assert not Progress(report, [], None).planning(True)


def test_a_global_judgment_cannot_override_a_missing_visible_clause() -> None:
    judge = Partial({})
    report = Report("en", "reserve two seats and wait until you see Orion")
    progress = Progress(report, [], None)
    screen = Snapshot({}, texts=["Seats confirmed"])
    progress.observe(screen)
    assert should_replan(Completion(progress, EvidenceRequest(report, screen)), judging_for(judge))
    assert not report.finished


def test_uncertain_compound_results_cannot_be_approved_by_repeating_the_same_evidence() -> None:
    judge = Partial({"objective_1": 0.2})
    report = Report("en", "reserve two seats and book one room")
    progress = Progress(report, [], None)
    screen = Snapshot({}, texts=["Seats pending", "Room confirmed"])
    progress.observe(screen)
    completion = Completion(progress, EvidenceRequest(report, screen))
    assert should_replan(completion, judging_for(judge))
    judge.probabilities.clear()
    assert not should_replan(completion, judging_for(judge))
    assert not report.finished and report.error == UNVERIFIED


def test_an_incomplete_view_cannot_approve_a_compound_claim() -> None:
    judge = Partial({})
    report = Report("en", "reserve two seats and book one room")
    progress = Progress(report, [], None)
    screen = Snapshot({}, texts=["Complete"], stats={"window": {"truncated": True}})
    progress.observe(screen)
    assert should_replan(Completion(progress, EvidenceRequest(report, screen)), judging_for(judge))
    assert not report.finished and not judge.asked
    assert progress.needs_fresh_read
