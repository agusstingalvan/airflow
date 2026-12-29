from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from benchmark.realtimebench.freeze import MODELS, describe
from benchmark.realtimebench.routing import pin_planner
from runtime import preferences
from runtime.escalation import can_escalate
from runtime.intelligence.policy import Policy
from runtime.judge import factory, questions, settings
from runtime.judge.schema import Evidence
from tests.planning.test_flash_models import Gateway
from tests.planning.test_sentinel import LIVE, QUIET

FLASH = "deepseek/deepseek-v4.1-flash-1214:nitro"
PREVIOUS = "openai/gpt-6.3-astra"


def test_the_previous_profile_cannot_authorize_another_model() -> None:
    saved = Policy(primary="key", profile="precise", limit_cents=100)
    frozen = describe("revision", preferences.current(), saved)

    assert frozen["models"] == {"fast": FLASH}
    assert frozen["profile"] == "fast"
    assert saved.profile == "precise"
    assert PREVIOUS not in MODELS.values()


def test_all_requests_use_flash_even_with_stale_routes_and_an_upgrade(tmp_path: Path) -> None:
    saved = Policy(primary="key", profile="precise", model=PREVIOUS, fallback="gemini", adaptive=True,
                   visual_model=PREVIOUS, complex_model=PREVIOUS, recovery_model=PREVIOUS)
    gateway = Gateway("openrouter", PREVIOUS, saved, tmp_path / "usage.sqlite3")
    planner = gateway.dispatch
    original = planner.primary
    planner.controls = replace(planner.controls, backup=lambda: original)
    try:
        pin_planner(planner)
        assert not can_escalate(planner) and planner.controls.backup is None
        assert original.model == PREVIOUS and saved.model == PREVIOUS
        planner.escalate(PREVIOUS)
        list(planner.plan("en", LIVE, None, []))
        list(planner.plan("en", LIVE, None, [], notes=[QUIET]))
        list(planner.plan("en", LIVE, None, [], picture="picture"))
        judge = factory.build(settings.JudgeSettings(), planner)
        judge.decide([questions.task_done()], Evidence(text="done"), 1.0)

        assert [json.loads(request.content)["model"] for request in gateway.requests] == [FLASH] * 4
    finally:
        gateway.close()


def test_another_provider_is_refused_before_any_request(tmp_path: Path) -> None:
    gateway = Gateway("gemini", "other", Policy(primary="gemini"), tmp_path / "usage.sqlite3")
    try:
        with pytest.raises(ValueError):
            pin_planner(gateway.dispatch)

        assert not gateway.requests
    finally:
        gateway.close()
