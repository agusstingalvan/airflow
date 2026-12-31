from __future__ import annotations

from typing import Any

import pytest

from runtime.host.windows.clipboard import (
    CF_BITMAP,
    CF_DIB,
    CF_HDROP,
    CF_LOCALE,
    CF_OEMTEXT,
    CF_TEXT,
    CF_UNICODETEXT,
    GMEM_MOVEABLE,
    TEXT_FORMATS,
    WindowsClipboard,
)


class FakeClipboardApi:
    def __init__(
        self,
        text: str | None = None,
        writes: bool = True,
        count: Any = 7,
        formats: Any = None,
        raises: Exception | None = None,
    ) -> None:
        self.text = text
        self.writes = writes
        self.count = count
        self.formats_answer = [] if formats is None else formats
        self.raises = raises
        self.written: list[str] = []
        self.read_calls = 0
        self.count_calls = 0
        self.format_calls = 0

    def _check(self) -> None:
        if self.raises is not None:
            raise self.raises

    def get_text(self) -> str | None:
        self._check()
        self.read_calls += 1
        return self.text

    def set_text(self, text: str) -> bool:
        self._check()
        self.written.append(text)
        return self.writes

    def change_count(self) -> int | None:
        self._check()
        self.count_calls += 1
        return self.count

    def formats(self) -> list[int]:
        self._check()
        self.format_calls += 1
        return self.formats_answer


def test_constants_match_the_win32_clipboard_values() -> None:
    assert (
        CF_TEXT,
        CF_BITMAP,
        CF_OEMTEXT,
        CF_DIB,
        CF_UNICODETEXT,
        CF_HDROP,
        CF_LOCALE,
    ) == (1, 2, 7, 8, 13, 15, 16)
    assert GMEM_MOVEABLE == 0x0002
    assert TEXT_FORMATS == frozenset({CF_TEXT, CF_OEMTEXT, CF_UNICODETEXT, CF_LOCALE})


def test_get_returns_the_text_from_the_injected_api() -> None:
    api = FakeClipboardApi(text="hola")

    assert WindowsClipboard(api).get() == "hola"
    assert api.read_calls == 1


def test_get_returns_none_when_the_api_has_no_text() -> None:
    assert WindowsClipboard(FakeClipboardApi(text=None)).get() is None


def test_get_returns_none_when_the_api_raises() -> None:
    api = FakeClipboardApi(raises=RuntimeError("boom"))

    assert WindowsClipboard(api).get() is None


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("get", None),
        ("change_count", None),
        ("holds_more_than_text", False),
    ],
)
def test_readers_return_their_safe_value_when_the_api_raises(method: str, expected: object) -> None:
    clipboard = WindowsClipboard(FakeClipboardApi(raises=RuntimeError("boom")))

    assert getattr(clipboard, method)() == expected


def test_set_writes_valid_text_through_the_api_and_returns_its_answer() -> None:
    accepting = FakeClipboardApi(writes=True)
    refusing = FakeClipboardApi(writes=False)

    assert WindowsClipboard(accepting).set("hola") is True
    assert accepting.written == ["hola"]
    assert WindowsClipboard(refusing).set("hola") is False


def test_set_returns_false_when_the_api_raises() -> None:
    api = FakeClipboardApi(raises=RuntimeError("boom"))

    assert WindowsClipboard(api).set("hola") is False
    assert api.written == []


@pytest.mark.parametrize("value", [None, 5, ["x"], b"x"])
def test_set_rejects_non_string_input_without_calling_the_api(value: Any) -> None:
    api = FakeClipboardApi()
    clipboard = WindowsClipboard(api)

    assert clipboard.set(value) is False
    assert api.written == []


def test_change_count_returns_the_api_revision() -> None:
    api = FakeClipboardApi(count=7)

    assert WindowsClipboard(api).change_count() == 7
    assert api.count_calls == 1


@pytest.mark.parametrize("count", [None, True, False, -1, "7", 1.5])
def test_change_count_rejects_missing_malformed_or_negative_revisions(count: Any) -> None:
    clipboard = WindowsClipboard(FakeClipboardApi(count=count))

    assert clipboard.change_count() is None


@pytest.mark.parametrize(
    ("available", "expected"),
    [
        ([13, 16], False),
        ([13, 15], True),
        ([], False),
        ([2], True),
    ],
)
def test_holds_more_than_text_detects_non_text_formats(
    available: list[int], expected: bool
) -> None:
    api = FakeClipboardApi(formats=available)

    assert WindowsClipboard(api).holds_more_than_text() is expected
