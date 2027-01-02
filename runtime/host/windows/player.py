from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from threading import Condition, Event, Thread
from typing import Protocol

FRAME_SECONDS = 0.02
BYTES_PER_SAMPLE = 2


class AudioStream(Protocol):
    def write(self, pcm: bytes) -> None:
        """Write 16-bit mono PCM to the stream buffer."""

    def drain(self) -> None:
        """Wait until the device has played all written audio."""

    def abort(self) -> None:
        """Stop playback at once and discard buffered audio."""

    def close(self) -> None:
        """Release the stream."""


class SoundDeviceStream:
    def __init__(self, rate: int) -> None:
        import sounddevice

        self._is_aborted = False
        self._stream = sounddevice.OutputStream(samplerate=rate, channels=1, dtype="int16")
        self._stream.start()

    def write(self, pcm: bytes) -> None:
        """Write 16-bit mono PCM to the stream buffer."""
        if self._is_aborted:
            raise RuntimeError("the audio stream was aborted")

        import numpy

        samples = numpy.frombuffer(pcm, dtype=numpy.int16)
        self._stream.write(samples)

    def drain(self) -> None:
        """Wait until the device has played all written audio."""
        if self._is_aborted:
            return

        self._stream.stop()

        if self._is_aborted:
            return

        self._stream.start()

    def abort(self) -> None:
        """Stop playback at once and discard buffered audio."""
        self._is_aborted = True
        self._stream.abort()

    def close(self) -> None:
        """Release the stream."""
        self._stream.close()


def _open_sounddevice_stream(rate: int) -> AudioStream:
    return SoundDeviceStream(rate)


@dataclass
class _QueuedPcm:
    pcm: bytes
    rate: int
    generation: int
    blocking: bool
    finished: Event = field(default_factory=Event)


class SoundDevicePlayer:
    def __init__(self, open_stream: Callable[[int], AudioStream] | None = None) -> None:
        self._open_stream = open_stream or _open_sounddevice_stream
        self._condition = Condition()
        self._pending: deque[_QueuedPcm] = deque()
        self._current: _QueuedPcm | None = None
        self._stream: AudioStream | None = None
        self._stream_rate = 0
        self._stream_generation = 0
        self._generation = 0
        self._worker: Thread | None = None

    def play_blocking(self, pcm: bytes, rate: int, is_cancelled: Callable[[], bool] | None = None) -> None:
        """Play 16-bit mono PCM through sounddevice and wait until it ends."""
        self._enqueue(pcm, rate, blocking=True, is_cancelled=is_cancelled).wait()

    def play(self, pcm: bytes, rate: int) -> None:
        """Queue 16-bit mono PCM through sounddevice without blocking."""
        self._enqueue(pcm, rate, blocking=False)

    def stop(self) -> None:
        """Drop queued audio and stop sounddevice playback at once."""
        with self._condition:
            self._generation += 1

            for queued in self._pending:
                queued.finished.set()

            self._pending.clear()

            if self._current is not None:
                self._current.finished.set()

            self._abort_stream_locked()
            self._condition.notify_all()

    def _enqueue(self, pcm: bytes, rate: int, blocking: bool, is_cancelled: Callable[[], bool] | None = None) -> Event:
        while True:
            with self._condition:
                generation = self._generation

            if is_cancelled is not None and is_cancelled():
                cancelled = Event()
                cancelled.set()
                return cancelled

            queued = _QueuedPcm(pcm=pcm, rate=rate, generation=generation, blocking=blocking)

            with self._condition:
                if queued.generation != self._generation:
                    continue

                self._pending.append(queued)

                if self._worker is None:
                    self._worker = Thread(target=self._run, daemon=True)
                    self._worker.start()

                self._condition.notify_all()

                return queued.finished

    def _run(self) -> None:
        while True:
            with self._condition:
                while not self._pending:
                    self._condition.wait()

                queued = self._pending.popleft()

                if queued.generation != self._generation:
                    queued.finished.set()
                    continue

                self._current = queued

            try:
                if self._write_chunk(queued) and queued.blocking:
                    self._drain_stream(queued)
            finally:
                with self._condition:
                    retired = self._detach_retired_stream_locked()
                    queued.finished.set()
                    self._current = None

                self._close_stream(retired)

    def _write_chunk(self, queued: _QueuedPcm) -> bool:
        stream = self._open_or_reuse_stream(queued)

        if stream is None:
            return False

        wrote = False

        for frame in _frames(queued.pcm, queued.rate):
            with self._condition:
                if queued.generation != self._generation:
                    return False

            try:
                stream.write(frame)
            except Exception:  # noqa: BLE001  a stopped or lost audio device must not crash playback
                self._discard_stream(stream)
                return False

            wrote = True

        return wrote

    def _drain_stream(self, queued: _QueuedPcm) -> None:
        with self._condition:
            if queued.generation != self._generation:
                return

            stream = self._stream

        if stream is None:
            return

        try:
            stream.drain()
        except Exception:  # noqa: BLE001  a stopped or lost audio device must not crash playback
            self._discard_stream(stream)
            return

    def _open_or_reuse_stream(self, queued: _QueuedPcm) -> AudioStream | None:
        reusable, retired = self._detach_reusable_stream(queued)
        self._close_stream(retired)

        if reusable is not None:
            return reusable

        if not self._is_generation_current(queued.generation):
            return None

        try:
            opened = self._open_stream(queued.rate)
        except Exception:  # noqa: BLE001  a missing audio device must not crash playback
            return None

        published = self._publish_stream(queued.generation, queued.rate, opened)

        if published is None:
            self._close_stream(opened)

        return published

    def _detach_reusable_stream(self, queued: _QueuedPcm) -> tuple[AudioStream | None, AudioStream | None]:
        with self._condition:
            if queued.generation != self._generation or self._stream is None:
                return None, None

            if self._stream_generation == self._generation and self._stream_rate == queued.rate:
                return self._stream, None

            retired = self._stream
            self._stream = None
            self._stream_rate = 0

            return None, retired

    def _is_generation_current(self, generation: int) -> bool:
        with self._condition:
            return generation == self._generation

    def _publish_stream(self, generation: int, rate: int, stream: AudioStream) -> AudioStream | None:
        with self._condition:
            if generation != self._generation:
                return None

            self._stream = stream
            self._stream_rate = rate
            self._stream_generation = generation

            return stream

    def _discard_stream(self, stream: AudioStream) -> None:
        with self._condition:
            if self._stream is not stream:
                return

            self._stream = None
            self._stream_rate = 0

        self._close_stream(stream)

    def _detach_retired_stream_locked(self) -> AudioStream | None:
        if self._stream is None or self._stream_generation == self._generation:
            return None

        retired = self._stream
        self._stream = None
        self._stream_rate = 0

        return retired

    def _abort_stream_locked(self) -> None:
        if self._stream is None:
            return

        try:
            self._stream.abort()
        except Exception:  # noqa: BLE001  a stopped or missing audio device must not raise
            return

    def _close_stream(self, stream: AudioStream | None) -> None:
        if stream is None:
            return

        try:
            stream.close()
        except Exception:  # noqa: BLE001  a closed or missing audio device must not raise
            return


def _frames(pcm: bytes, rate: int) -> Iterator[bytes]:
    frame_bytes = max(BYTES_PER_SAMPLE, int(rate * FRAME_SECONDS) * BYTES_PER_SAMPLE)

    for start in range(0, len(pcm), frame_bytes):
        yield pcm[start:start + frame_bytes]
