from __future__ import annotations

import sys

from . import host
from .host import events


def on_windows(platform: str | None = None) -> bool:
    """Whether the platform is Windows, the real one when omitted."""
    return (sys.platform if platform is None else platform) == "win32"


def media(name: str, platform: str | None = None) -> None:
    """Post a system-wide media key pair."""
    if not on_windows(platform):
        events.media(name)


def warm(platform: str | None = None) -> None:
    """Resolve lazy bridge names before the watcher threads race on first use."""
    if not on_windows(platform):
        events.warm()


def is_hardware_app(platform: str | None = None) -> bool:
    """Check whether the app requires hardware-level delivery."""
    return not on_windows(platform) and events.is_hardware_app()


def is_ours(event: object, platform: str | None = None) -> bool:
    """Recognize events tagged by Airflow."""
    return not on_windows(platform) and events.is_ours(event)


def release_owned(platform: str | None = None) -> int:
    """Release only inputs held by Airflow during a takeover."""
    return 0 if on_windows(platform) else events.release_owned()


def pointer_position(platform: str | None = None) -> tuple[float, float]:
    """Read the global pointer position."""
    if on_windows(platform):
        return host.current().input.pointer_position()

    return events.pointer_position()


def release_modifiers(platform: str | None = None) -> None:
    """Explicitly release every modifier and the left mouse button."""
    if on_windows(platform):
        host.current().input.release_modifiers()
        return

    events.release_modifiers()
