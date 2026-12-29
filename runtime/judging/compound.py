from __future__ import annotations

from ..judge.questions import objective, task_done
from ..judge.schema import Evidence
from ..progress.tracker import Progress
from ..snapshot import quote_field
from ..wordwait.reads import is_complete
from .answer import model_answer
from .core import Judging
from .evidence import EvidenceRequest, evidence_for


def recheck(progress: Progress, request: EvidenceRequest, judging: Judging) -> bool:
    """Verify individual clauses and their joint constraints against the same current evidence."""
    goals = progress.objectives
    if progress.awaiting_effect or progress.has_pending_edits:
        return progress.request_finish()

    if request.snapshot is None or not is_complete(request.snapshot, request.snapshot):
        return goals.recheck(progress.history)

    original = evidence_for(request)
    fingerprint = hash((original.text, original.picture))
    if goals.last_check == fingerprint or not goals.verified.issuperset(goals.local):
        return goals.recheck(progress.history)

    goals.last_check = fingerprint
    numbered = list(enumerate(goals.parts, 1))
    questions = [task_done(), *(objective(index) for index, _ in numbered)]
    labels = [f'Outcome {index}: "{quote_field(part)}"' for index, part in numbered]
    evidence = Evidence("\n".join([*labels, original.text]), original.picture)
    answers = judging.answers(questions, evidence, judging.done_timeout_in_seconds)
    verified = {index for index, question in enumerate(questions)
                if (answer := model_answer(answers, question.name)) and answer.probability >= judging.done_threshold}
    goals.verified = (verified - {0}).union(goals.local)
    if len(verified) == len(questions):
        progress.report.finished = True
        return False

    judging.record_objection()
    return goals.recheck(progress.history)
