from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Protocol

from runtime.realtime.schema import AudioOut, Speaker

from .bridge import Bridge, Transport

DEFAULT_PLAYBACK_RATE = 24000


class Player(Protocol):
    def play_blocking(self, pcm: bytes, rate: int) -> None:
        """Play 16-bit mono PCM and wait until it finishes."""

    def play(self, pcm: bytes, rate: int) -> None:
        """Queue 16-bit mono PCM for playback without blocking."""

    def stop(self) -> None:
        """Stop playback at once."""


class SoundDevicePlayer:
    def play_blocking(self, pcm: bytes, rate: int) -> None:
        """Play 16-bit mono PCM through sounddevice and wait until it ends."""
        self._play(pcm, rate, blocking=True)

    def play(self, pcm: bytes, rate: int) -> None:
        """Queue 16-bit mono PCM through sounddevice without blocking."""
        self._play(pcm, rate, blocking=False)

    def stop(self) -> None:
        """Stop sounddevice playback at once."""
        import sounddevice

        sounddevice.stop()

    def _play(self, pcm: bytes, rate: int, blocking: bool) -> None:
        import numpy
        import sounddevice

        samples = numpy.frombuffer(pcm, dtype=numpy.int16)
        sounddevice.play(samples, samplerate=rate, blocking=blocking)


class WindowsSpeaker:
    def __init__(self, voice: WindowsVoice) -> None:
        self._voice = voice

    def say(self, text: str, language: str) -> None:
        """Synthesize a short reply and play it to completion, silent on failure."""
        if not isinstance(text, str) or not text.strip():
            return

        try:
            synthesized = self._voice.synthesize(text, language)

            if synthesized is None:
                return

            pcm, rate = synthesized
            self._voice.player().play_blocking(pcm, rate)
        except Exception:  # noqa: BLE001  spoken output must never raise
            return

    def stop(self) -> None:
        """Stop speaking at once."""
        try:
            self._voice.player().stop()
        except Exception:  # noqa: BLE001  spoken output must never raise
            return


class WindowsAudioOut:
    def __init__(self, voice: WindowsVoice) -> None:
        self._voice = voice

    def play(self, pcm16: bytes, rate: int = DEFAULT_PLAYBACK_RATE) -> None:
        """Queue 16-bit mono PCM without blocking, silent on failure."""
        if not isinstance(pcm16, (bytes, bytearray, memoryview)):
            return

        pcm = bytes(pcm16)

        if not pcm or isinstance(rate, bool) or not isinstance(rate, int) or rate <= 0:
            return

        try:
            self._voice.player().play(pcm, rate)
        except Exception:  # noqa: BLE001  audio playback must never raise
            return

    def stop(self) -> None:
        """Drop queued audio and go silent at once."""
        try:
            self._voice.player().stop()
        except Exception:  # noqa: BLE001  audio playback must never raise
            return


class WindowsVoice:
    def __init__(self, bridge: Transport | None = None, player: Player | None = None) -> None:
        self._bridge = bridge
        self._player = player

    def speaker(self) -> Speaker:
        """Return a synthesizer for short spoken replies."""
        return WindowsSpeaker(self)

    def audio_out(self) -> AudioOut:
        """Return a player for 16-bit mono PCM from a realtime model."""
        return WindowsAudioOut(self)

    def voices(self) -> list[str]:
        """Return the language tags of the installed voices."""
        try:
            answer = self._transport().call("voice.voices", {})

            return _languages(answer)
        except Exception:  # noqa: BLE001  a broken bridge must never raise
            return []

    def synthesize(self, text: str, language: str | None) -> tuple[bytes, int] | None:
        """Synthesize base64 PCM through the native bridge, or None on failure."""
        try:
            answer = self._transport().call(
                "voice.synthesize",
                {
                    "text": text,
                    "language": language if isinstance(language, str) and language else None,
                    "rate": None,
                },
            )
        except Exception:  # noqa: BLE001  a broken bridge must never raise
            return None

        return _synthesis(answer)

    def player(self) -> Player:
        """Return the injected player or create the sounddevice player once."""
        if self._player is None:
            self._player = SoundDevicePlayer()

        return self._player

    def _transport(self) -> Transport:
        if self._bridge is None:
            self._bridge = Bridge()

        return self._bridge


def _synthesis(answer: object) -> tuple[bytes, int] | None:
    if not isinstance(answer, Mapping):
        return None

    encoded = answer.get("pcm")
    rate = answer.get("rate")

    if not isinstance(encoded, str) or isinstance(rate, bool) or not isinstance(rate, int) or rate <= 0:
        return None

    try:
        pcm = base64.b64decode(encoded, validate=True)
    except ValueError:
        return None

    if not pcm:
        return None

    return pcm, rate


def _languages(answer: object) -> list[str]:
    if not isinstance(answer, list):
        return []

    return [entry for entry in answer if isinstance(entry, str) and entry]
