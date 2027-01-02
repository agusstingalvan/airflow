from __future__ import annotations

from typing import Any

from runtime.host.base import (Apps, Audio, Browser, Clipboard, Guards, Input, Permissions, Pixels,
                               ScreenReader, Secrets, Voice)
from runtime.host.files import Files, LocalFiles

from .apps import WindowsApps
from .browser import WindowsBrowser
from .clipboard import WindowsClipboard
from .guards import WindowsGuards
from .input import WindowsInput
from .permissions import WindowsPermissions
from .pixels import WindowsPixels
from .screen import WindowsScreenReader
from .secrets import WindowsSecrets
from .voice import WindowsVoice


class _WindowsAudio:
    def mic(self, device: Any = None) -> Any:
        """The default input device as a stream of chunks."""
        from runtime.audio import Mic

        return Mic(device)

    def file_source(self, path: str, realtime: bool = True, tail_s: float = 1.5) -> Any:
        """A wav file as chunks, at real-time speed by default."""
        from runtime.audio import FileSource

        return FileSource(path, realtime, tail_s)


class WindowsHost:
    def __init__(self) -> None:
        self.screen: ScreenReader = WindowsScreenReader()
        self.input: Input = WindowsInput()
        self.apps: Apps = WindowsApps()
        self.browser: Browser = WindowsBrowser()
        self.guards: Guards = WindowsGuards()
        self.pixels: Pixels = WindowsPixels()
        self.clipboard: Clipboard = WindowsClipboard()
        self.files: Files = LocalFiles()
        self.permissions: Permissions = WindowsPermissions()
        self.secrets: Secrets = WindowsSecrets()
        self.audio: Audio = _WindowsAudio()
        self.voice: Voice = WindowsVoice()
