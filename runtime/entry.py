from __future__ import annotations

import re
import sys

_URL_IN_TEXT = re.compile(r"https?://[^\s)\]}>\"']+")
_LOCAL_BRAINS = ("", "auto", "mlx")
_DRY_RUN_BRAIN_ERROR = "dry run cannot use a remote brain; use the automatic local selector, mlx, or local on this Mac"
WINDOWS_LOCAL_BRAIN_ERROR = (
    "the local selector is not available on Windows: MLX runs only on Apple Silicon. "
    "Use --brain openrouter (cloud planner) or --brain local (localhost endpoint)"
)
WINDOWS_LISTENING_ERROR = (
    "local listening is not available on Windows: the local speech model needs MLX on Apple Silicon. "
    "Use --text \"...\" or the real-time conversation"
)


def is_windows(platform: str | None = None) -> bool:
    """Whether the platform is Windows, the real one when omitted."""
    return (sys.platform if platform is None else platform) == "win32"


def _chosen_brain(requested: str | None) -> str:
    from . import environment

    return requested or environment.variable("BRAIN") or ""


def _dry_run_brain_error(requested: str | None) -> str | None:
    chosen = _chosen_brain(requested)
    if chosen in _LOCAL_BRAINS:
        return None
    if chosen != "local":
        return _DRY_RUN_BRAIN_ERROR

    from . import environment
    from .local_endpoint import is_trusted_local_endpoint
    from .planner import PROVIDERS
    endpoint = environment.variable("BASE_URL") or PROVIDERS["local"]["base_url"]
    return None if is_trusted_local_endpoint(endpoint) else _DRY_RUN_BRAIN_ERROR


def dry_run_planner_error(brain: object) -> str | None:
    """The refusal when a built planner would contact a remote model during a dry run, else None."""
    return _DRY_RUN_BRAIN_ERROR if bool(getattr(brain, "cloud", True)) else None


def local_brain_error(platform: str | None, requested: str | None) -> str | None:
    """The refusal when Windows has no local selector for the chosen brain, else None."""
    if not is_windows(platform):
        return None
    return WINDOWS_LOCAL_BRAIN_ERROR if _chosen_brain(requested) in _LOCAL_BRAINS else None


def service_error(platform: str | None) -> str | None:
    """The refusal when this platform has no local listening service, else None."""
    return WINDOWS_LISTENING_ERROR if is_windows(platform) else None


def _display_text(value: object, *, is_misfire: bool = False) -> str:
    from .session import keep_words, redact_line
    text = str(value or "")
    if keep_words():
        return text
    if is_misfire and text.startswith("@brain"):
        return "@brain"

    return _URL_IN_TEXT.sub('"…"', redact_line(text))
