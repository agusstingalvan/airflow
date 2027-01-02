from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from runtime.host.files import LocalFiles
from runtime.host.windows.apps import WindowsApps
from runtime.host.windows.browser import WindowsBrowser
from runtime.host.windows.clipboard import WindowsClipboard
from runtime.host.windows.guards import WindowsGuards
from runtime.host.windows.host import WindowsHost
from runtime.host.windows.input import WindowsInput
from runtime.host.windows.permissions import WindowsPermissions
from runtime.host.windows.pixels import WindowsPixels
from runtime.host.windows.screen import WindowsScreenReader
from runtime.host.windows.secrets import WindowsSecrets
from runtime.host.windows.voice import WindowsVoice

ROOT = Path(__file__).resolve().parent.parent.parent

ADAPTER_TYPES = {
    "screen": WindowsScreenReader,
    "input": WindowsInput,
    "apps": WindowsApps,
    "browser": WindowsBrowser,
    "guards": WindowsGuards,
    "pixels": WindowsPixels,
    "clipboard": WindowsClipboard,
    "files": LocalFiles,
    "permissions": WindowsPermissions,
    "secrets": WindowsSecrets,
    "voice": WindowsVoice,
}

_LAZY_CONSTRUCTION_CHECK = """
import ctypes
def refuse(*args, **kwargs):
    raise AssertionError("WindowsHost construction loaded a native library")
for name in ("WinDLL", "OleDLL", "windll", "oledll"):
    if hasattr(ctypes, name):
        setattr(ctypes, name, refuse)
from runtime.host.windows.host import WindowsHost
host = WindowsHost()
assert callable(host.screen.front)
assert callable(host.voice.voices)
"""


def test_windows_host_exposes_each_adapter_with_its_expected_type() -> None:
    host = WindowsHost()

    for attribute, expected_type in ADAPTER_TYPES.items():
        assert isinstance(getattr(host, attribute), expected_type), attribute


def test_windows_host_exposes_the_audio_adapter_over_runtime_audio() -> None:
    audio = WindowsHost().audio

    assert callable(audio.mic)
    assert callable(audio.file_source)


def test_windows_host_construction_loads_no_native_library() -> None:
    result = subprocess.run(
        [sys.executable, "-c", _LAZY_CONSTRUCTION_CHECK],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout.strip() or result.stderr.strip()


def test_make_returns_a_windows_host_on_win32() -> None:
    from runtime import host

    assert isinstance(host._make("win32"), WindowsHost)


def test_make_refuses_linux_without_a_host() -> None:
    from runtime import host

    with pytest.raises(NotImplementedError) as raised:
        host._make("linux")

    message = str(raised.value)
    assert "linux" in message
    assert "PORTING.md" in message
