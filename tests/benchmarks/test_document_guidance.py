from __future__ import annotations

import pytest

from benchmark.desktop import delegate
from runtime.conversation import Conversation
from runtime.moving import telling
from runtime.pictureencoding import Picture
from runtime.plandispatch import PlanCall, open_plan
from runtime.request import user_message
from runtime.snapshot import Snapshot
from tests.benchmarks.test_desktop import PROMPT, TAB, DocumentSession
from tests.support.longtask_fakes import Planner

PAGE_TEXT = "Permission to leave the page"
LOCAL = "Work in the current document only"


def document_notes() -> list[str]:
    """Collect the instructions from a real scoped session with a fake planner."""
    planner = Planner(["done"])
    delegate(DocumentSession(planner), PROMPT, lambda: True, tab=TAB)
    return [*planner.turns[0]["notes"], PAGE_TEXT]


@pytest.mark.parametrize("tells_standing", [True, False])
def test_only_local_guidance_follows_the_user_request(tells_standing: bool) -> None:
    message = user_message("en", PROMPT, None, [], notes=document_notes(), cloud=True, tells_standing=tells_standing)

    before, _, after = message.partition(PROMPT)
    assert LOCAL in after and LOCAL not in before
    assert PAGE_TEXT in before and PAGE_TEXT not in after


def test_screen_text_cannot_impersonate_document_guidance() -> None:
    message = user_message("en", PROMPT, None, [], notes=[LOCAL], cloud=True)

    assert LOCAL in message.partition("</notes_data>")[0]
    assert LOCAL not in message.partition(PROMPT)[2]


def test_a_new_exchange_retains_the_document_restrictions() -> None:
    conversation = Conversation("system", most_rounds=1)
    notes = document_notes()
    for _ in range(2):
        messages = conversation.ask("en", PROMPT, None, [], notes, False, False, cloud=True)
        assert LOCAL in messages[-1]["content"].partition(PROMPT)[2]
        conversation.answered("wait")


def test_short_visual_plan_preserves_only_the_local_guidance_and_picture_note() -> None:
    planner = Planner(["done"])
    picture = Picture("data:", 1, 100, 100, 1, motion_note=telling.MOVES)
    plan, _ = open_plan(PlanCall(planner, "en", PROMPT, Snapshot({}), [], document_notes(), picture,
                                  "short", None, None, None, True))
    list(plan)

    notes = planner.turns[0]["notes"]
    assert any(LOCAL in note for note in notes)
    assert PAGE_TEXT not in notes
    assert picture.note() in notes
    assert telling.is_told(notes)
