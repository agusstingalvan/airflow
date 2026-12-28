from __future__ import annotations

import pytest

from runtime.snapshot import Element
from tests.moving.fakes import scene
from tests.moving.worlds import LiveSession, page


@pytest.mark.parametrize(("label", "left", "is_refused"), [
    ("Delete everything", 580.0, True),
    ("Delete everything", 560.0, False),
    ("Details", 580.0, False),
])
def test_a_color_click_is_refused_only_over_a_risky_control(label: str, left: float, is_refused: bool) -> None:
    """The surface starts 120 points below the window's top."""
    control = Element(2, "AXButton", "button", label, frame=[left, 400.0, 40.0, 40.0], in_web=True, handle="button")
    session = LiveSession("hit #1 600 300 red", "done", shown=page(control), slow_turns=0,
                          draw=lambda _: scene((550, 370, 100, 100)))

    report = session.handle("when it turns red, click", "en")

    assert session.ex.sent == (0 if is_refused else 1)
    assert report.refused is is_refused
