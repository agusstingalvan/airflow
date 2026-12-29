from __future__ import annotations

from copy import copy
from dataclasses import replace

from runtime import look
from runtime.intelligence.catalog import FAST
from runtime.intelligence.dispatch import VisualDispatch
from runtime.intelligence.policy import Policy, tier_model
from runtime.judge import settings
from runtime.planner import ChatBrain

FLASH = "deepseek/deepseek-v4.1-flash-1214:nitro"
MODELS = {FAST: FLASH}


def pin_policy(saved: Policy) -> Policy:
    """Preserve spending limits and pin every benchmark route, including the default judge."""
    if saved.primary != "key" or tier_model("key", FAST) != FLASH:
        raise ValueError("Realtime-Bench requires OpenRouter with DeepSeek V4.1 Flash 1214 Nitro.")
    if settings.current().model or look.model():
        raise ValueError("Remove picture and judge model overrides before the benchmark.")

    return Policy(primary="key", profile=FAST, model=FLASH, allow_recovery=False,
                  limit_cents=saved.limit_cents, alert_percent=saved.alert_percent)


def pin_planner(planner: object) -> ChatBrain:
    """Restrict the dedicated desktop process before planning, even without evidence enabled."""
    if not isinstance(planner, VisualDispatch) or not isinstance(planner.primary, ChatBrain):
        raise ValueError("A visual OpenRouter planner is required.")
    if planner.primary.provider != "openrouter":
        raise ValueError("Check the OpenRouter account.")

    policy = pin_policy(planner.controls.policy)
    primary = copy(planner.primary)
    primary.model = primary.selected_model = FLASH
    primary.is_latency_routed = False
    planner.primary = primary
    planner.controls = replace(planner.controls, policy=policy, backup=None)
    return primary
