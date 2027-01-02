"""The host: the one place the engine asks the operating system to do something.

    host = runtime.host.current()
    app = host.screen.front()
    host.input.click(120, 340)

`current()` returns the host for `sys.platform` and keeps it; `set_host` replaces it (tests).
macOS (`runtime/host/mac.py`) and Windows (`runtime/host/windows/host.py`) are implemented; any
other platform raises with a pointer to `documentation/PORTING.md`, where the Linux (AT-SPI) host
is described.

The protocols live in `runtime/host/base.py` and are re-exported here for convenience.
"""
from __future__ import annotations

import sys

from .base import (Apps, Audio, Browser, Clipboard, Files, Guards, Input, Permissions, Pixels,
                   ScreenReader, Secrets, Voice)
from .schema import Host

__all__ = ["Apps", "Audio", "Browser", "Clipboard", "Files", "Guards", "Host", "Input", "Permissions",
           "Pixels", "ScreenReader", "Secrets", "Voice", "current", "set_host"]

_HOST: Host | None = None


def current() -> Host:
    """The host for this platform, made once and kept."""
    global _HOST
    if _HOST is None:
        _HOST = _make(sys.platform)
    return _HOST


def set_host(host: Host | None) -> None:
    """Use `host` from now on; None makes the next `current()` choose again (tests)."""
    global _HOST
    _HOST = host


def _make(platform: str) -> Host:
    """The host for `platform`, or a message that says how to write it."""
    if platform == "darwin":
        from .mac import MacHost
        return MacHost()
    if platform == "win32":
        from .windows.host import WindowsHost
        return WindowsHost()
    raise NotImplementedError(
        f"Airflow has no host for {platform!r} yet: only macOS (darwin) and Windows (win32) are implemented. "
        "Write one for Linux (AT-SPI); see documentation/PORTING.md.")
