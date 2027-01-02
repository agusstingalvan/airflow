from __future__ import annotations

import threading
import time
from collections.abc import Callable

from runtime.host.windows.player import SoundDevicePlayer

PCM = b"\x01\x00\x02\x00"
NEXT = b"\x03\x00\x04\x00"
LAST = b"\x05\x00\x06\x00"
RATE = 22050
WAIT = 2.0


def _wait_until(predicate: Callable[[], bool]) -> None:
    deadline = time.monotonic() + WAIT

    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(0.005)


class FakeAudioStream:
    def __init__(
        self,
        rate: int,
        gate: threading.Event | None = None,
        drain_gate: threading.Event | None = None,
    ) -> None:
        self.rate = rate
        self.gate = gate
        self.drain_gate = drain_gate
        self.written: list[bytes] = []
        self.played: list[bytes] = []
        self.drains = 0
        self.is_aborted = False
        self.is_closed = False
        self.started = threading.Event()

    def write(self, pcm: bytes) -> None:
        self.started.set()
        if self.gate is not None:
            self.gate.wait(WAIT)
        if self.is_aborted:
            raise OSError("aborted")
        self.written.append(pcm)

    def drain(self) -> None:
        if self.drain_gate is not None:
            self.drain_gate.wait(WAIT)
        if self.is_aborted:
            raise OSError("aborted")
        self.drains += 1
        self.played.extend(self.written)

    def abort(self) -> None:
        self.is_aborted = True

    def close(self) -> None:
        self.is_closed = True


class FakeStreamOpener:
    def __init__(
        self,
        gate: threading.Event | None = None,
        drain_gate: threading.Event | None = None,
        open_gate: threading.Event | None = None,
    ) -> None:
        self.gate = gate
        self.drain_gate = drain_gate
        self.open_gate = open_gate
        self.open_started = threading.Event()
        self.streams: list[FakeAudioStream] = []

    def __call__(self, rate: int) -> FakeAudioStream:
        self.open_started.set()

        if self.open_gate is not None:
            self.open_gate.wait(WAIT)

        stream = FakeAudioStream(rate, self.gate, self.drain_gate)
        self.streams.append(stream)
        return stream


def test_consecutive_audio_fragments_queue_without_blocking_on_one_stream() -> None:
    gate = threading.Event()
    opener = FakeStreamOpener(gate)
    player = SoundDevicePlayer(open_stream=opener)
    player.play(PCM, RATE)
    _wait_until(lambda: bool(opener.streams) and opener.streams[0].started.is_set())
    started_at = time.monotonic()
    player.play(NEXT, RATE)
    assert time.monotonic() - started_at < 0.5
    gate.set()
    _wait_until(lambda: len(opener.streams[0].written) >= 2)
    assert len(opener.streams) == 1
    assert opener.streams[0].rate == RATE
    assert b"".join(opener.streams[0].written) == PCM + NEXT
    assert opener.streams[0].drains == 0
    assert not opener.streams[0].is_aborted


def test_stop_aborts_the_stream_and_discards_queued_fragments() -> None:
    gate = threading.Event()
    opener = FakeStreamOpener(gate)
    player = SoundDevicePlayer(open_stream=opener)
    player.play(PCM, RATE)
    _wait_until(lambda: bool(opener.streams) and opener.streams[0].started.is_set())
    player.play(NEXT, RATE)
    player.play(LAST, RATE)
    player.stop()
    assert opener.streams[0].is_aborted

    gate.set()
    _wait_until(lambda: opener.streams[0].is_closed)
    assert opener.streams[0].written == []
    player.play(NEXT, RATE)
    _wait_until(lambda: len(opener.streams) == 2 and opener.streams[1].written == [NEXT])
    assert opener.streams[1].rate == RATE


def test_play_blocking_waits_until_the_fragment_finishes() -> None:
    gate = threading.Event()
    opener = FakeStreamOpener(gate)
    player = SoundDevicePlayer(open_stream=opener)
    finished = threading.Event()

    def blocking() -> None:
        player.play_blocking(PCM, RATE)
        finished.set()

    thread = threading.Thread(target=blocking)
    thread.start()
    _wait_until(lambda: bool(opener.streams) and opener.streams[0].started.is_set())
    assert not finished.wait(0.05)

    gate.set()
    assert finished.wait(WAIT)
    thread.join()


def test_play_blocking_waits_for_playback_without_interrupting_queued_audio() -> None:
    drain_gate = threading.Event()
    opener = FakeStreamOpener(drain_gate=drain_gate)
    player = SoundDevicePlayer(open_stream=opener)
    finished = threading.Event()

    def blocking() -> None:
        player.play_blocking(PCM, RATE)
        finished.set()

    thread = threading.Thread(target=blocking)
    thread.start()
    _wait_until(lambda: bool(opener.streams) and opener.streams[0].written == [PCM])
    assert opener.streams[0].played == []
    assert not finished.wait(0.05)

    player.play(NEXT, RATE)
    assert not finished.wait(0.05)
    assert not opener.streams[0].is_aborted
    assert not opener.streams[0].is_closed

    drain_gate.set()
    assert finished.wait(WAIT)
    thread.join()
    _wait_until(lambda: opener.streams[0].written == [PCM, NEXT])
    assert opener.streams[0].played == [PCM]
    assert opener.streams[0].drains == 1
    assert len(opener.streams) == 1
    assert not opener.streams[0].is_aborted
    assert not opener.streams[0].is_closed


def test_a_slow_opener_does_not_block_later_playback_and_plays_it_once_open() -> None:
    open_gate = threading.Event()
    opener = FakeStreamOpener(open_gate=open_gate)
    player = SoundDevicePlayer(open_stream=opener)
    player.play(PCM, RATE)
    assert opener.open_started.wait(WAIT)

    started_at = time.monotonic()
    player.play(NEXT, RATE)
    assert time.monotonic() - started_at < 0.5

    open_gate.set()
    _wait_until(lambda: bool(opener.streams) and opener.streams[0].written == [PCM, NEXT])
    assert len(opener.streams) == 1


def test_play_blocking_rechecks_cancellation_after_a_stop_without_holding_the_player_condition() -> None:
    opener = FakeStreamOpener()
    player = SoundDevicePlayer(open_stream=opener)
    checking = threading.Event()
    stop_finished = threading.Event()
    answers: list[bool] = []

    def is_cancelled() -> bool:
        if not answers:
            checking.set()
            assert stop_finished.wait(WAIT)
            answers.append(False)
            return False

        answers.append(True)
        return True

    def stop_player() -> None:
        assert checking.wait(WAIT)
        player.stop()
        stop_finished.set()

    stopper = threading.Thread(target=stop_player)
    stopper.start()
    player.play_blocking(PCM, RATE, is_cancelled=is_cancelled)
    stopper.join(WAIT)

    assert answers == [False, True]
    assert opener.streams == []
    assert not stopper.is_alive()


def test_stop_while_the_device_is_opening_returns_at_once_and_discards_the_stale_stream() -> None:
    open_gate = threading.Event()
    opener = FakeStreamOpener(open_gate=open_gate)
    player = SoundDevicePlayer(open_stream=opener)
    player.play(PCM, RATE)
    assert opener.open_started.wait(WAIT)

    started_at = time.monotonic()
    player.stop()
    assert time.monotonic() - started_at < 0.5

    started_at = time.monotonic()
    player.play(NEXT, RATE)
    assert time.monotonic() - started_at < 0.5

    open_gate.set()
    _wait_until(lambda: bool(opener.streams) and opener.streams[0].is_closed)
    assert opener.streams[0].written == []
    _wait_until(lambda: len(opener.streams) == 2 and opener.streams[1].written == [NEXT])
    assert len(opener.streams) == 2
