from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import replace
from threading import Condition, Thread

import httpx

from runtime.actions import LineStream
from runtime.planner import Call
from runtime.replythought import AnswerText
from runtime.usage import fields, read_chat_usage

from .billing import Attempt

MAXIMUM_RECORD_BYTES = 1_048_576
NANOSECONDS_PER_MILLISECOND = 1_000_000
DRAIN_SECONDS = 1.0
MAXIMUM_QUEUED_BYTES = 4 * MAXIMUM_RECORD_BYTES
MAXIMUM_CHUNKS = 8192


class _Buffer:
    def __init__(self) -> None:
        self._lock = Condition()
        self._chunks: deque[bytes] = deque()
        self._size = 0
        self._ended = False
        self._failure: Exception | None = None
        self._deadline: float | None = None

    def offer(self, chunk: bytes) -> bool:
        """Never delay the next network read while a local action runs."""
        with self._lock:
            if self._deadline is not None:
                return time.monotonic() < self._deadline
            if self._size + len(chunk) > MAXIMUM_QUEUED_BYTES or len(self._chunks) >= MAXIMUM_CHUNKS:
                raise httpx.ReadError("Planner stream exceeded its buffer")
            self._chunks.append(chunk)
            self._size += len(chunk)
            self._lock.notify()
            return True

    def end(self, failure: Exception | None) -> None:
        """Notify the reader even when the network stream failed."""
        with self._lock:
            self._failure = failure
            self._ended = True
            self._lock.notify_all()

    def leave(self) -> None:
        """Discard unread output and allow a short interval for usage to arrive."""
        with self._lock:
            self._chunks.clear()
            self._deadline = time.monotonic() + DRAIN_SECONDS
            self._lock.notify_all()

    def __iter__(self) -> Iterator[bytes]:
        while True:
            with self._lock:
                self._lock.wait_for(lambda: self._chunks or self._ended or self._deadline is not None)
                if not self._chunks:
                    break
                chunk = self._chunks.popleft()
                self._size -= len(chunk)
            yield chunk

        if self._failure is not None:
            raise self._failure


class Receipt(httpx.SyncByteStream):
    def __init__(self, response: httpx.Response, attempt: Attempt, finish: Callable[[Attempt], None]) -> None:
        self.response = response
        self.attempt = replace(attempt, status=response.status_code)
        self._finish = finish
        self._usage = Call()
        self._pending = bytearray()
        self._closed = False
        self._valid = response.status_code == 200
        self._chunks = response.iter_bytes()
        self._answer = AnswerText()
        self._lines = LineStream()
        self._buffer = _Buffer() if self._valid and self.attempt.role == "planner" else None
        if self._buffer is not None:
            Thread(target=self._transfer, args=(self._buffer,), name="airflow-billing", daemon=True).start()

    def __iter__(self) -> Iterator[bytes]:
        yield from self._buffer if self._buffer is not None else self._chunks

    def planner_reply(self) -> httpx.Response:
        """Forward the planner stream as soon as the provider sends headers."""
        return self._forward(self)

    def _forward(self, stream: httpx.SyncByteStream) -> httpx.Response:
        headers = self.response.headers.copy()
        headers.pop("Content-Encoding", None)
        headers.pop("Content-Length", None)
        return httpx.Response(self.response.status_code, headers=headers, stream=stream)

    def judge_reply(self, deadline: float) -> httpx.Response:
        """Read a single bounded JSON reply even when the judge already fell back."""
        try:
            self._read_judge(deadline)
            if self._valid:
                self._event(self._pending)
                self._end(complete=True)

            return self._forward(httpx.ByteStream(bytes(self._pending)))
        finally:
            self._release()

    def _read_judge(self, deadline: float) -> None:
        while time.monotonic() <= deadline:
            chunk = next(self._chunks, None)
            if chunk is None:
                break
            if len(self._pending) + len(chunk) > MAXIMUM_RECORD_BYTES:
                raise httpx.ReadError("Judge reply exceeded its buffer")
            self._pending.extend(chunk)

        if time.monotonic() > deadline:
            raise httpx.ReadTimeout("Judge receipt arrived too late")

    def _transfer(self, buffer: _Buffer) -> None:
        failure: Exception | None = httpx.ReadError("Interrupted planner stream")
        try:
            self._receive(buffer)
            failure = None
        except (httpx.HTTPError, httpx.StreamError, OSError, ValueError) as error:
            failure = error
        finally:
            buffer.end(failure)

    def _receive(self, buffer: _Buffer) -> None:
        try:
            for chunk in self._chunks:
                if not buffer.offer(chunk):
                    break
                if self._valid and not self._closed:
                    self._read(chunk)
        finally:
            self._release()

    def _read(self, chunk: bytes) -> None:
        if len(self._pending) + len(chunk) > MAXIMUM_RECORD_BYTES:
            self._valid = False
            return

        self._pending.extend(chunk)
        while not self._closed and (end := self._pending.find(b"\n")) >= 0:
            line = self._pending[:end].rstrip(b"\r")
            del self._pending[:end + 1]
            if line.startswith(b"data:"):
                self._event(line[5:].strip())

    def _event(self, payload: bytearray) -> None:
        if payload == b"[DONE]":
            self._end(complete=True)
            return

        try:
            event = fields(json.loads(payload))
        except (ValueError, RecursionError):
            self._valid = False
            return

        if not event or event.get("error") is not None:
            self._valid = False
            return
        read_chat_usage(self._usage, event)
        choices = event.get("choices")
        if self.attempt.first_line_ms is None and isinstance(choices, list) and choices:
            self._time_line(fields(fields(choices[0]).get("delta")).get("content"))

    def _time_line(self, content: object) -> None:
        if not isinstance(content, str) or not content:
            return
        elapsed = self._elapsed()
        if self.attempt.first_token_ms is None:
            self.attempt = replace(self.attempt, first_token_ms=elapsed)
        if self._lines.feed(self._answer.feed(content)):
            self.attempt = replace(self.attempt, first_line_ms=elapsed)

    def _elapsed(self) -> int:
        return (time.monotonic_ns() - self.attempt.started_monotonic_ns) // NANOSECONDS_PER_MILLISECOND

    def _end(self, *, complete: bool) -> None:
        if self._closed:
            return
        self._closed = True
        call = self._usage
        elapsed = self._elapsed()
        if complete and self.attempt.first_line_ms is None and self.attempt.first_token_ms is not None:
            if self._lines.feed(self._answer.finish()) or self._lines.finish():
                self.attempt = replace(self.attempt, first_line_ms=elapsed)
        self._finish(replace(
            self.attempt, elapsed_ms=elapsed,
            prompt_tokens=call.prompt_tokens if call.usage_reported else None,
            completion_tokens=call.completion_tokens if call.usage_reported else None,
            cached_tokens=call.cached_tokens if call.usage_reported else None,
            reasoning_tokens=call.reasoning_tokens,
            cost_usd=call.cost_usd if complete and self._valid else None,
        ))

    def close(self) -> None:
        """Read trailing billing events off the action path when the planner stops early."""
        if self._buffer is not None:
            self._buffer.leave()
            return

        self._release()

    def _release(self) -> None:
        try:
            self.response.close()
        finally:
            self._end(complete=False)
