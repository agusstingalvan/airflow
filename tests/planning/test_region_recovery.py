from __future__ import annotations

import pytest

from runtime.escalation import Escalation
from runtime.revision import why_stale
from tests.planning.test_escalation import FakeProgress, Planner, progressed

FIRST = "press #4 230 86"
SECOND = "press #4 270 92"


def missed(progress: FakeProgress, line: str, reason: str = "region") -> None:
    """Record a discarded line through the session's own reporting interface."""
    progress.report.drop_stale(line, 0, [], (reason, why_stale(reason)))


def test_consecutive_changed_points_get_one_fresh_plan_and_return_to_normal() -> None:
    progress = progressed()
    brain = Planner([])
    escalation = Escalation(brain, rounds=5)
    missed(progress, FIRST)
    assert not escalation.advance(progress)
    missed(progress, SECOND)

    assert escalation.advance(progress)
    assert brain.escalated and not progress.report.error
    escalation.planned()
    assert escalation.advance(progress)
    assert not brain.escalated and not progress.report.error
    assert not escalation.advance(progress)
    assert len(brain.escalations) == 1 and progress.report.stale_dropped == 2


@pytest.mark.parametrize("line,reason", [
    ("press #4", "region"), ("key down", "region"), ("type #4 \"value\"", "region"),
    ("press #5 270 92", "region"), (SECOND, "identity"), (SECOND, "capture_lost"), (SECOND, "generation"),
])
def test_an_unrelated_stale_step_is_not_a_repeated_moving_target(line: str, reason: str) -> None:
    progress = progressed()
    missed(progress, FIRST)
    missed(progress, line, reason)

    assert not Escalation(Planner([])).advance(progress)


@pytest.mark.parametrize("field", ["stopped", "refused", "finished"])
def test_a_terminal_state_always_overrides_reacquisition(field: str) -> None:
    progress = progressed(**{field: True})
    missed(progress, FIRST)
    missed(progress, SECOND)

    assert not Escalation(Planner([])).advance(progress)


@pytest.mark.parametrize("line", [None, "", "press #?", "press #2 not-a-point"])
def test_an_incomplete_record_cannot_trigger_visual_recovery(line: str | None) -> None:
    progress = progressed()
    missed(progress, FIRST)
    missed(progress, SECOND)
    if line is None:
        progress.report.actions[-1].pop("line")
    else:
        progress.report.actions[-1]["line"] = line
    brain = Planner([])

    assert not Escalation(brain).advance(progress)
    assert not brain.escalations and progress.report.stale_dropped == 2
