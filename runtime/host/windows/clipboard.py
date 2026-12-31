from __future__ import annotations

from typing import Any

CF_TEXT = 1
CF_BITMAP = 2
CF_OEMTEXT = 7
CF_DIB = 8
CF_UNICODETEXT = 13
CF_HDROP = 15
CF_LOCALE = 16
GMEM_MOVEABLE = 0x0002
TEXT_FORMATS = frozenset({CF_TEXT, CF_OEMTEXT, CF_UNICODETEXT, CF_LOCALE})


def _declare_prototypes(ctypes: Any, user32: Any, kernel32: Any) -> None:
    handle = ctypes.c_void_p

    user32.OpenClipboard.argtypes = [handle]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint32]
    user32.IsClipboardFormatAvailable.restype = ctypes.c_int
    user32.GetClipboardData.argtypes = [ctypes.c_uint32]
    user32.GetClipboardData.restype = handle
    user32.SetClipboardData.argtypes = [ctypes.c_uint32, handle]
    user32.SetClipboardData.restype = handle
    user32.GetClipboardSequenceNumber.argtypes = []
    user32.GetClipboardSequenceNumber.restype = ctypes.c_uint32
    user32.EnumClipboardFormats.argtypes = [ctypes.c_uint32]
    user32.EnumClipboardFormats.restype = ctypes.c_uint32
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint32, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = handle
    kernel32.GlobalLock.argtypes = [handle]
    kernel32.GlobalLock.restype = handle
    kernel32.GlobalUnlock.argtypes = [handle]
    kernel32.GlobalUnlock.restype = ctypes.c_int
    kernel32.GlobalFree.argtypes = [handle]
    kernel32.GlobalFree.restype = handle


def _read_clipboard_text(ctypes: Any, user32: Any, kernel32: Any) -> str | None:
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None

    handle = user32.GetClipboardData(CF_UNICODETEXT)
    if not handle:
        return None

    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        return None

    try:
        return ctypes.wstring_at(pointer) or None
    finally:
        kernel32.GlobalUnlock(handle)


def _write_clipboard_text(ctypes: Any, user32: Any, kernel32: Any, text: str) -> bool:
    if not user32.EmptyClipboard():
        return False

    encoded = text.encode("utf-16-le") + b"\x00\x00"
    size = max((len(text) + 1) * 2, len(encoded))
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
    if not handle:
        return False

    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        return False

    ctypes.memmove(pointer, encoded, len(encoded))
    kernel32.GlobalUnlock(handle)
    if not user32.SetClipboardData(CF_UNICODETEXT, handle):
        kernel32.GlobalFree(handle)
        return False

    return True


def _collect_formats(user32: Any) -> list[int]:
    formats: list[int] = []
    current = 0

    while True:
        current = int(user32.EnumClipboardFormats(current))
        if current == 0:
            return formats
        formats.append(current)


class WindowsClipboardApi:
    def __init__(self) -> None:
        self._user32: Any = None
        self._kernel32: Any = None

    def _libraries(self) -> tuple[Any, Any]:
        if self._user32 is None or self._kernel32 is None:
            import ctypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            _declare_prototypes(ctypes, user32, kernel32)
            self._user32 = user32
            self._kernel32 = kernel32

        return self._user32, self._kernel32

    def get_text(self) -> str | None:
        """The clipboard's Unicode text, or None when there is none or it cannot be read."""
        try:
            import ctypes

            user32, kernel32 = self._libraries()
            if not user32.OpenClipboard(None):
                return None

            try:
                return _read_clipboard_text(ctypes, user32, kernel32)
            finally:
                user32.CloseClipboard()
        except Exception:  # noqa: BLE001  an unavailable clipboard is no text
            return None

    def set_text(self, text: str) -> bool:
        """Replace the clipboard with `text`; True only when every step succeeded."""
        try:
            import ctypes

            user32, kernel32 = self._libraries()
            if not user32.OpenClipboard(None):
                return False

            try:
                return _write_clipboard_text(ctypes, user32, kernel32, text)
            finally:
                user32.CloseClipboard()
        except Exception:  # noqa: BLE001  a failed clipboard write is False
            return False

    def change_count(self) -> int | None:
        """The clipboard sequence number, or None when Windows reports zero or fails."""
        try:
            user32, _ = self._libraries()
            count = int(user32.GetClipboardSequenceNumber())

            return count if count > 0 else None
        except Exception:  # noqa: BLE001  an unreadable sequence number is None
            return None

    def formats(self) -> list[int]:
        """The clipboard formats currently available, or [] when they cannot be listed."""
        try:
            user32, _ = self._libraries()
            if not user32.OpenClipboard(None):
                return []

            try:
                return _collect_formats(user32)
            finally:
                user32.CloseClipboard()
        except Exception:  # noqa: BLE001  unreadable formats count as none
            return []


class WindowsClipboard:
    def __init__(self, api: WindowsClipboardApi | None = None) -> None:
        self._api = api

    def _resolve_api(self) -> WindowsClipboardApi:
        if self._api is None:
            self._api = WindowsClipboardApi()

        return self._api

    def get(self) -> str | None:
        """The clipboard's text, or None when there is none or it cannot be read."""
        try:
            return self._resolve_api().get_text()
        except Exception:  # noqa: BLE001  an unavailable clipboard is no text
            return None

    def set(self, text: str) -> bool:
        """Replace the clipboard's contents with `text`; False when that failed."""
        if not isinstance(text, str):
            return False

        try:
            return bool(self._resolve_api().set_text(text))
        except Exception:  # noqa: BLE001  a failed clipboard write is False
            return False

    def change_count(self) -> int | None:
        """The clipboard revision, or None when it is unavailable or malformed."""
        try:
            count = self._resolve_api().change_count()
        except Exception:  # noqa: BLE001  an unreadable revision is None
            return None

        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            return None

        return count

    def holds_more_than_text(self) -> bool:
        """Whether the clipboard holds a file, a picture or anything else that is not text."""
        try:
            formats = self._resolve_api().formats()

            return any(format not in TEXT_FORMATS for format in formats)
        except Exception:  # noqa: BLE001  an unreadable clipboard counts as text only
            return False
