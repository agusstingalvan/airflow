from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from benchmark.realtimebench.freeze import MODELS, describe
from benchmark.realtimebench.routing import pin_planner
from runtime import preferences
from runtime.escalation import Escalation, can_escalate
from runtime.guide.gate import GuideBrain
from runtime.intelligence.policy import Policy
from runtime.judge import factory, questions, settings
from runtime.judge.schema import Evidence
from tests.planning.test_escalation import progressed
from tests.planning.test_flash_models import Gateway
from tests.planning.test_region_recovery import FIRST, SECOND, missed
from tests.planning.test_sentinel import LIVE, QUIET

FLASH = "deepseek/deepseek-v4.1-flash-1214:nitro"
SOL = "openai/gpt-6.2-sol"
SONNET = "anthropic/claude-sonnet-5.6"
PREVIOUS = "openai/gpt-6.3-astra"


def test_the_previous_profile_cannot_authorize_another_model() -> None:
    saved = Policy(primary="key", profile="precise", limit_cents=100)
    frozen = describe("revision", preferences.current(), saved)

    assert frozen["models"] == {"fast": FLASH, "balanced": SOL, "recovery": SONNET}
    assert frozen["profile"] == "balanced"
    assert saved.profile == "precise"
    assert PREVIOUS not in MODELS.values()


def test_only_the_frozen_routes_are_used_even_with_stale_settings_and_an_upgrade(tmp_path: Path) -> None:
    saved = Policy(primary="key", profile="precise", model=PREVIOUS, fallback="gemini", adaptive=True,
                   visual_model=PREVIOUS, complex_model=PREVIOUS, recovery_model=PREVIOUS)
    gateway = Gateway("openrouter", PREVIOUS, saved, tmp_path / "usage.sqlite3")
    planner = gateway.dispatch
    original = planner.primary
    planner.controls = replace(planner.controls, backup=lambda: original)
    try:
        pin_planner(planner)
        assert can_escalate(planner) and planner.controls.backup is None
        assert original.model == PREVIOUS and saved.model == PREVIOUS
        list(planner.plan("en", LIVE, None, []))
        list(planner.plan("en", LIVE, None, [], notes=[QUIET]))
        list(planner.plan("en", LIVE, None, [], picture="picture"))
        planner.escalate(PREVIOUS)
        list(planner.plan("en", LIVE, None, [], picture="picture"))
        judge = factory.build(settings.JudgeSettings(), planner)
        judge.decide([questions.task_done()], Evidence(text="done"), 1.0)

        assert [json.loads(request.content)["model"] for request in gateway.requests] == [SOL, FLASH, SOL, SOL, SONNET, FLASH]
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


def test_pinning_the_started_planner_keeps_the_guide_gate(tmp_path: Path) -> None:
    gateway = Gateway("openrouter", PREVIOUS, Policy(primary="key"), tmp_path / "usage.sqlite3")
    try:
        planner = GuideBrain(gateway.dispatch, lambda: True)

        primary = pin_planner(planner)
        list(planner.plan("en", LIVE, None, []))

        assert primary is gateway.dispatch.primary
        assert json.loads(gateway.requests[0].content)["model"] == SOL
        assert isinstance(planner, GuideBrain)
    finally:
        gateway.close()


def test_moment_near_keeps_the_approved_standard_tariff(tmp_path: Path) -> None:
    from tests.planning.test_sentinel import NEWS

    gateway = Gateway("openrouter", FLASH, Policy(primary="key"), tmp_path / "usage.sqlite3")
    try:
        pin_planner(gateway.dispatch)
        list(gateway.dispatch.plan("en", LIVE, None, [], notes=[NEWS], picture="picture"))
        body = json.loads(gateway.requests[0].content)
        assert body["model"] == SOL
        assert "service_tier" not in body
    finally:
        gateway.close()


def test_two_discarded_points_use_the_configured_recovery_route_once(tmp_path: Path) -> None:
    gateway = Gateway("openrouter", FLASH, Policy(primary="key"), tmp_path / "usage.sqlite3")
    try:
        planner = GuideBrain(gateway.dispatch, lambda: False)
        pin_planner(planner)
        progress = progressed()
        missed(progress, FIRST)
        missed(progress, SECOND)
        rescue = Escalation.for_request(planner, LIVE, "en")

        assert rescue and rescue.advance(progress)
        rescue.planned()
        list(planner.plan("en", LIVE, None, [], picture="picture"))
        assert rescue.advance(progress)
        list(planner.plan("en", LIVE, None, [], picture="picture"))

        assert [json.loads(request.content)["model"] for request in gateway.requests] == [SONNET, SOL]
    finally:
        gateway.close()
