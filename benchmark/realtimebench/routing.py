from __future__ import annotations

from copy import copy
from dataclasses import replace

from runtime import look
from runtime.guide.gate import GuideBrain
from runtime.intelligence.catalog import FAST, THINKING
from runtime.intelligence.dispatch import VisualDispatch
from runtime.intelligence.policy import Policy, recommended, supports_picture, tier_model
from runtime.judge import settings
from runtime.planner import ChatBrain

FLASH = "deepseek/deepseek-v4.1-flash-1214:nitro"
SOL = "openai/gpt-6.2-sol"
SONNET = "anthropic/claude-sonnet-5.6"
MODELS = {FAST: FLASH, "balanced": SOL, "recovery": SONNET}


def pin_policy(saved: Policy) -> Policy:
    """Preserve spending limits and pin every benchmark route, including the default judge."""
    if saved.primary != "key" or any(tier_model("key", tier) != FLASH for tier in (FAST, THINKING)):
        raise ValueError("Realtime-Bench requires OpenRouter with DeepSeek V4.1 Flash 1214 Nitro.")
    if recommended("key", "balanced") != SOL or not all(supports_picture("key", name) for name in MODELS.values()):
        raise ValueError("The visual planner catalog changed.")
    if settings.current().model or look.model():
        raise ValueError("Remove picture and judge model overrides before the benchmark.")

    return Policy(primary="key", profile="balanced", recovery_model=SONNET,
                  limit_cents=saved.limit_cents, alert_percent=saved.alert_percent)


def pin_planner(planner: object) -> ChatBrain:
    """Restrict the dedicated desktop process before planning, even without evidence enabled."""
    if isinstance(planner, GuideBrain):
        planner = planner.planner
    if not isinstance(planner, VisualDispatch) or not isinstance(planner.primary, ChatBrain):
        raise ValueError("A visual OpenRouter planner is required.")
    if planner.primary.provider != "openrouter":
        raise ValueError("Check the OpenRouter account.")

    policy = pin_policy(planner.controls.policy)
    primary = copy(planner.primary)
    primary.model = primary.selected_model = FLASH
    primary.restore()
    primary.is_latency_routed = primary.automatic_priority = False
    planner.primary = primary
    planner.controls = replace(planner.controls, policy=policy, backup=None)
    return primary
