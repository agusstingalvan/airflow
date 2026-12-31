from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from runtime.host.windows.hooks import (
    HookEvent,
    LLKHF_INJECTED,
    LLMHF_INJECTED,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_LBUTTONDOWN,
    WM_LBUTTONUP,
    WM_MBUTTONDOWN,
    WM_MBUTTONUP,
    WM_MOUSEMOVE,
    WM_MOUSEWHEEL,
    WM_MOUSEHWHEEL,
    WM_RBUTTONDOWN,
    WM_RBUTTONUP,
    WM_SYSKEYDOWN,
    WM_SYSKEYUP,
    WindowsHooks,
    classify_keyboard,
    classify_mouse,
)


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        (WM_KEYDOWN, "key_down"),
        (WM_SYSKEYDOWN, "key_down"),
        (WM_KEYUP, "key_up"),
        (WM_SYSKEYUP, "key_up"),
    ],
)
def test_keyboard_messages_classify_into_down_and_up(message: int, kind: str) -> None:
    event = classify_keyboard(message, 0x1B, 0)

    assert event == HookEvent(kind, 0x1B, False, 0, 0)


@pytest.mark.parametrize("message", [WM_KEYDOWN, WM_KEYUP])
def test_injected_keyboard_flag_is_recorded(message: int) -> None:
    event = classify_keyboard(message, 65, LLKHF_INJECTED)

    assert event is not None and event.injected is True


def test_unknown_keyboard_message_is_ignored() -> None:
    assert classify_keyboard(0x999, 65, 0) is None


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        (WM_LBUTTONDOWN, "mouse_down"),
        (WM_RBUTTONDOWN, "mouse_down"),
        (WM_MBUTTONDOWN, "mouse_down"),
        (WM_LBUTTONUP, "mouse_up"),
        (WM_RBUTTONUP, "mouse_up"),
        (WM_MBUTTONUP, "mouse_up"),
        (WM_MOUSEWHEEL, "wheel"),
        (WM_MOUSEHWHEEL, "wheel"),
        (WM_MOUSEMOVE, "move"),
    ],
)
def test_mouse_messages_classify_with_their_coordinates(message: int, kind: str) -> None:
    event = classify_mouse(message, 10, 20, 120, 0)

    assert event == HookEvent(kind, 0, False, 10, 20)


@pytest.mark.parametrize("message", [WM_LBUTTONDOWN, WM_MOUSEMOVE, WM_MOUSEWHEEL])
def test_injected_mouse_flag_is_recorded(message: int) -> None:
    event = classify_mouse(message, 1, 2, 0, LLMHF_INJECTED)

    assert event is not None and event.injected is True


def test_unknown_mouse_message_is_ignored() -> None:
    assert classify_mouse(0x999, 1, 2, 0, 0) is None


def test_hook_event_is_frozen() -> None:
    event = HookEvent("key_down", 27, False, 0, 0)

    with pytest.raises(FrozenInstanceError):
        setattr(event, "kind", "key_up")


def test_windows_hooks_constructs_without_win32_and_stops_without_a_thread() -> None:
    hooks = WindowsHooks()

    assert hooks.installed is False
    assert hooks.is_running is False
    assert hooks.stop() is True
