from __future__ import annotations

import base64
import threading
from collections.abc import Callable

from runtime.realtime.schema import AudioOut, Speaker
from runtime.host.windows.voice import SoundDevicePlayer, WindowsVoice

PCM = b"\x01\x00\x02\x00"
RATE = 22050
WAIT = 2.0


class FakeTransport:
    def __init__(self, answers: dict[str, object] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.answers = answers if answers is not None else {}

    def call(self, operation: str, payload: dict[str, object]) -> object:
        self.calls.append((operation, payload))
        answer = self.answers.get(operation)

        if callable(answer):
            return answer(payload)

        return answer


class FakePlayer:
    def __init__(self, raises: Exception | None = None) -> None:
        self.blocking_calls: list[tuple[bytes, int]] = []
        self.queued_calls: list[tuple[bytes, int]] = []
        self.stop_calls = 0
        self.raises = raises

    def play_blocking(
        self,
        pcm: bytes,
        rate: int,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        if is_cancelled is not None and is_cancelled():
            return

        if self.raises is not None:
            raise self.raises

        self.blocking_calls.append((pcm, rate))

    def play(self, pcm: bytes, rate: int) -> None:
        if self.raises is not None:
            raise self.raises

        self.queued_calls.append((pcm, rate))

    def stop(self) -> None:
        if self.raises is not None:
            raise self.raises

        self.stop_calls += 1


def _synthesized(pcm: bytes = PCM, rate: int = RATE) -> dict[str, object]:
    return {"pcm": base64.b64encode(pcm).decode("ascii"), "rate": rate}


def test_windows_voice_implements_the_voice_and_realtime_protocols() -> None:
    voice = WindowsVoice(bridge=FakeTransport(), player=FakePlayer())

    assert all(hasattr(voice, name) for name in ("speaker", "audio_out", "voices"))
    assert isinstance(voice.speaker(), Speaker)
    assert isinstance(voice.audio_out(), AudioOut)


def test_say_synthesizes_with_the_language_and_plays_the_pcm_with_the_rate() -> None:
    transport = FakeTransport({"voice.synthesize": _synthesized()})
    player = FakePlayer()
    voice = WindowsVoice(bridge=transport, player=player)

    voice.speaker().say("hola", "es-AR")

    assert transport.calls == [
        ("voice.synthesize", {"text": "hola", "language": "es-AR", "rate": None}),
    ]
    assert player.blocking_calls == [(PCM, RATE)]
    assert player.queued_calls == []


def test_say_sends_null_for_an_empty_language() -> None:
    transport = FakeTransport({"voice.synthesize": _synthesized()})
    voice = WindowsVoice(bridge=transport, player=FakePlayer())

    voice.speaker().say("hello", "")

    assert transport.calls[0][1]["language"] is None


def test_say_with_empty_text_does_not_call_the_bridge() -> None:
    transport = FakeTransport({"voice.synthesize": _synthesized()})
    player = FakePlayer()
    voice = WindowsVoice(bridge=transport, player=player)

    voice.speaker().say("", "es-AR")
    voice.speaker().say("   ", "es-AR")

    assert transport.calls == []
    assert player.blocking_calls == []


def test_say_does_nothing_when_the_bridge_has_no_voice_or_fails() -> None:
    player = FakePlayer()

    for answer in (None, {}, {"pcm": "not base64!", "rate": RATE},
                   {"pcm": base64.b64encode(PCM).decode("ascii"), "rate": 0},
                   _synthesized(b"", RATE)):
        transport = FakeTransport({"voice.synthesize": answer})
        WindowsVoice(bridge=transport, player=player).speaker().say("hola", "es-AR")

    def fail(_payload: dict[str, object]) -> object:
        raise OSError("bridge unavailable")

    failing = FakeTransport({"voice.synthesize": fail})
    WindowsVoice(bridge=failing, player=player).speaker().say("hola", "es-AR")

    assert player.blocking_calls == []
    assert failing.calls == [("voice.synthesize", {"text": "hola", "language": "es-AR", "rate": None})]


def test_say_does_not_raise_when_the_player_fails() -> None:
    transport = FakeTransport({"voice.synthesize": _synthesized()})
    player = FakePlayer(raises=OSError("audio device missing"))
    voice = WindowsVoice(bridge=transport, player=player)

    voice.speaker().say("hola", "es-AR")
    voice.speaker().stop()
    voice.audio_out().play(PCM, RATE)
    voice.audio_out().stop()


def test_voices_returns_the_language_tags_and_hides_bridge_failures() -> None:
    transport = FakeTransport({"voice.voices": ["es-AR", "en-US"]})
    voice = WindowsVoice(bridge=transport, player=FakePlayer())

    assert voice.voices() == ["es-AR", "en-US"]
    assert transport.calls == [("voice.voices", {})]

    malformed = FakeTransport({"voice.voices": ["es-AR", 7, None, ""]})
    assert WindowsVoice(bridge=malformed, player=FakePlayer()).voices() == ["es-AR"]

    wrong_shape = FakeTransport({"voice.voices": {"language": "es-AR"}})
    assert WindowsVoice(bridge=wrong_shape, player=FakePlayer()).voices() == []

    def fail(_payload: dict[str, object]) -> object:
        raise OSError("bridge unavailable")

    failing = FakeTransport({"voice.voices": fail})
    assert WindowsVoice(bridge=failing, player=FakePlayer()).voices() == []


def test_audio_out_forwards_pcm_to_the_non_blocking_player() -> None:
    player = FakePlayer()
    voice = WindowsVoice(bridge=FakeTransport(), player=player)

    voice.audio_out().play(PCM, RATE)

    assert player.queued_calls == [(PCM, RATE)]
    assert player.blocking_calls == []


def test_audio_out_uses_the_default_rate_when_none_is_given() -> None:
    player = FakePlayer()
    voice = WindowsVoice(bridge=FakeTransport(), player=player)

    voice.audio_out().play(PCM)

    assert player.queued_calls == [(PCM, 24000)]


def test_audio_out_ignores_empty_pcm_and_invalid_rates() -> None:
    player = FakePlayer()
    voice = WindowsVoice(bridge=FakeTransport(), player=player)

    voice.audio_out().play(b"", RATE)
    voice.audio_out().play(PCM, 0)
    voice.audio_out().play(PCM, True)
    voice.audio_out().play("not bytes", RATE)

    assert player.queued_calls == []


def test_say_skips_synthesis_and_playback_when_the_reply_is_already_cancelled() -> None:
    transport = FakeTransport({"voice.synthesize": _synthesized()})
    player = FakePlayer()
    voice = WindowsVoice(bridge=transport, player=player)

    voice.speaker().say("hola", "es-AR", is_cancelled=lambda: True)

    assert transport.calls == []
    assert player.blocking_calls == []


def test_stop_reaches_the_player() -> None:
    player = FakePlayer()
    voice = WindowsVoice(bridge=FakeTransport(), player=player)

    voice.speaker().stop()
    voice.audio_out().stop()

    assert player.stop_calls == 2


def test_creating_the_default_player_is_lazy_and_touches_no_audio_device() -> None:
    voice = WindowsVoice(bridge=FakeTransport({"voice.voices": ["es-AR"]}))

    assert voice.voices() == ["es-AR"]
    assert isinstance(SoundDevicePlayer(), SoundDevicePlayer)


def test_stop_during_synthesis_discards_the_late_pcm_and_plays_nothing() -> None:
    synthesis_started = threading.Event()
    release_synthesis = threading.Event()

    def synthesize(_payload: dict[str, object]) -> object:
        synthesis_started.set()
        assert release_synthesis.wait(WAIT)
        return _synthesized()

    transport = FakeTransport({"voice.synthesize": synthesize})
    player = FakePlayer()
    voice = WindowsVoice(bridge=transport, player=player)
    speaker = voice.speaker()
    finished = threading.Event()

    def speak() -> None:
        speaker.say("hola", "es-AR")
        finished.set()

    thread = threading.Thread(target=speak)
    thread.start()
    assert synthesis_started.wait(WAIT)

    speaker.stop()
    release_synthesis.set()

    assert finished.wait(WAIT)
    thread.join(WAIT)
    assert player.blocking_calls == []
    assert player.queued_calls == []


class BlockingPlayer(FakePlayer):
    def __init__(self) -> None:
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()

    def play_blocking(
        self,
        pcm: bytes,
        rate: int,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        if is_cancelled is not None and is_cancelled():
            return

        self.blocking_calls.append((pcm, rate))
        self.started.set()
        self.release.wait(WAIT)

    def stop(self) -> None:
        self.stop_calls += 1
        self.release.set()


def test_stop_interrupts_a_blocking_reply_at_once() -> None:
    transport = FakeTransport({"voice.synthesize": _synthesized()})
    player = BlockingPlayer()
    speaker = WindowsVoice(bridge=transport, player=player).speaker()
    finished = threading.Event()

    def speak() -> None:
        speaker.say("hola", "es-AR")
        finished.set()

    thread = threading.Thread(target=speak)
    thread.start()
    assert player.started.wait(WAIT)
    assert not finished.wait(0.05)

    speaker.stop()

    assert finished.wait(WAIT)
    thread.join(WAIT)
    assert player.stop_calls == 1
