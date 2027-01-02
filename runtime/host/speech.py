from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Iterable
from typing import Protocol

import numpy as np

from ..realtime.schema import AudioOut, Speaker

DEFAULT_RATE = 0.5
DEFAULT_WORDS_PER_MINUTE = 175.0
MAXIMUM_QUEUED_SECONDS = 300.0  # a reply arrives faster than it plays: a lower cap cuts its start


class OutputStream(Protocol):
    @property
    def active(self) -> bool: ...

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def close(self) -> None: ...


class PlatformVoice(Protocol):
    def language(self) -> str: ...


OutputFill = Callable[[np.ndarray], None]
OutputStreamFactory = Callable[[int, OutputFill], OutputStream]


def _default_output_stream(rate: int, fill: OutputFill) -> OutputStream:
    import sounddevice

    def deliver(outdata: np.ndarray, frames: int, time_info: object, status: object) -> None:
        fill(outdata[:, 0])

    return sounddevice.OutputStream(samplerate=rate, channels=1, dtype="int16", callback=deliver)


class MacAudioOut:
    def __init__(self, stream_factory: OutputStreamFactory = _default_output_stream) -> None:
        """Use `stream_factory` to open the playback stream; tests pass a fake, so no device opens."""
        self._stream_factory = stream_factory
        self._buffers: deque[np.ndarray] = deque()
        self._lock = threading.Lock()
        self._stream: OutputStream | None = None
        self._rate = 0

    def play(self, pcm16: bytes, rate: int) -> None:
        """Queue 16-bit mono PCM for playback without blocking; the stream callback takes it out."""
        samples = np.frombuffer(pcm16, dtype=np.int16)
        if samples.size == 0 or rate <= 0:
            return

        self._open_stream(rate)
        with self._lock:
            self._buffers.append(samples.copy())
            self._trim_to_budget(rate)

    def stop(self) -> None:
        """Drop queued audio and close the stream, going silent at once."""
        with self._lock:
            self._buffers.clear()
        self._close_stream()

    def _trim_to_budget(self, rate: int) -> None:
        budget = int(MAXIMUM_QUEUED_SECONDS * rate)
        while self._buffers and sum(buffer.size for buffer in self._buffers) > budget:
            self._buffers.popleft()

    def _fill(self, outdata: np.ndarray) -> None:
        outdata[:] = 0
        position = 0
        with self._lock:
            while position < outdata.shape[0] and self._buffers:
                buffer = self._buffers[0]
                taken = min(outdata.shape[0] - position, buffer.size)
                outdata[position:position + taken] = buffer[:taken]
                position += taken
                if taken < buffer.size:
                    self._buffers[0] = buffer[taken:]
                    break
                self._buffers.popleft()

    def _open_stream(self, rate: int) -> None:
        if self._stream is not None and rate == self._rate:
            return

        self._close_stream()
        self._stream = self._stream_factory(rate, self._fill)
        self._rate = rate
        self._stream.start()

    def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        self._rate = 0
        if stream is None:
            return

        stream.stop()
        stream.close()


class MacSynthesizer(Protocol):
    def speak(self, text: str, language: str, rate: float) -> None: ...

    def stop(self) -> None: ...


class _AVFoundationSynthesizer:
    def __init__(self) -> None:
        from AVFoundation import AVSpeechSynthesizer
        self._synthesizer = AVSpeechSynthesizer.alloc().init()

    def speak(self, text: str, language: str, rate: float) -> None:
        from AVFoundation import AVSpeechSynthesisVoice, AVSpeechUtterance
        utterance = AVSpeechUtterance.speechUtteranceWithString_(text)
        voice = AVSpeechSynthesisVoice.voiceWithLanguage_(language) if language else None
        if voice is not None:
            utterance.setVoice_(voice)
        utterance.setRate_(rate)
        self._synthesizer.speakUtterance_(utterance)

    def stop(self) -> None:
        from AVFoundation import AVSpeechBoundaryImmediate
        self._synthesizer.stopSpeakingAtBoundary_(AVSpeechBoundaryImmediate)


class _AppKitSynthesizer:
    def __init__(self) -> None:
        from AppKit import NSSpeechSynthesizer
        self._synthesizer = NSSpeechSynthesizer.alloc().init()

    def speak(self, text: str, language: str, rate: float) -> None:
        voice = _appkit_voice_for(language)
        if voice is not None:
            self._synthesizer.setVoice_(voice)
        self._synthesizer.setRate_(DEFAULT_WORDS_PER_MINUTE * rate / DEFAULT_RATE)
        self._synthesizer.startSpeakingString_(text)

    def stop(self) -> None:
        self._synthesizer.stopSpeaking()


def _open_mac_synthesizer() -> MacSynthesizer:
    try:
        return _AVFoundationSynthesizer()
    except ImportError:
        return _AppKitSynthesizer()


class MacSpeaker:
    def __init__(
        self,
        rate: float = DEFAULT_RATE,
        open_synthesizer: Callable[[], MacSynthesizer] | None = None,
    ) -> None:
        """`rate` is the synthesizer's speed on AVFoundation's 0 to 1 scale; tests inject `open_synthesizer`."""
        self._rate = rate
        self._open_synthesizer = open_synthesizer or _open_mac_synthesizer
        self._synthesizer: MacSynthesizer | None = None
        self._lock = threading.Lock()
        self._stop_generation = 0

    def say(
        self,
        text: str,
        language: str,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        """Speak `text` in `language` without blocking, AVFoundation first and AppKit otherwise."""
        with self._lock:
            stop_generation = self._stop_generation

        if is_cancelled is not None and is_cancelled():
            return

        with self._lock:
            if stop_generation != self._stop_generation:
                return

            synthesizer = self._synthesizer or self._open_synthesizer()
            self._synthesizer = synthesizer
            synthesizer.speak(text, language, self._rate)

    def stop(self) -> None:
        """Stop speaking at once and discard any reply that has not started."""
        with self._lock:
            self._stop_generation += 1
            if self._synthesizer is not None:
                self._synthesizer.stop()


def _appkit_voice_for(language: str) -> str | None:
    from AppKit import NSSpeechSynthesizer
    wanted = language.replace("-", "_").casefold()
    if not wanted:
        return None

    for identifier in NSSpeechSynthesizer.availableVoices():
        attributes = NSSpeechSynthesizer.attributesForVoice_(identifier)
        locale = str(attributes.get("VoiceLocaleIdentifier", "")).casefold()
        if locale.startswith(wanted):
            return identifier
    return None


class MacVoice:
    def speaker(self) -> Speaker:
        """A synthesizer for short spoken replies."""
        from ..speak import settings
        return MacSpeaker(rate=settings().rate)

    def audio_out(self) -> AudioOut:
        """A player for 16-bit mono PCM from a realtime model."""
        return MacAudioOut()

    def voices(self) -> list[str]:
        """The language codes of the installed voices."""
        return installed_voice_languages()


def installed_voice_languages() -> list[str]:
    """The language codes of the installed voices, AVFoundation first, AppKit as a fallback."""
    try:
        from AVFoundation import AVSpeechSynthesisVoice
    except ImportError:
        return _appkit_voice_languages()

    return voice_languages(AVSpeechSynthesisVoice.speechVoices())


def voice_languages(voices: Iterable[PlatformVoice]) -> list[str]:
    """The language codes of platform voices, each read with its own language method."""
    return sorted({str(voice.language()) for voice in voices})


def _appkit_voice_languages() -> list[str]:
    from AppKit import NSSpeechSynthesizer
    languages: set[str] = set()
    for identifier in NSSpeechSynthesizer.availableVoices():
        attributes = NSSpeechSynthesizer.attributesForVoice_(identifier)
        locale = str(attributes.get("VoiceLocaleIdentifier", ""))
        if locale:
            languages.add(locale.replace("_", "-"))
    return sorted(languages)
