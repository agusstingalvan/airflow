from __future__ import annotations

import pytest

from runtime.host.windows.geometry import Desktop, Monitor
from runtime.host.windows.input import (
    DRAG_STEPS,
    GLIDE_STEPS,
    WindowsInput,
    wheel_units,
)

DESKTOP_ANSWER: dict[str, object] = {
    "virtual": [0, 0, 1920, 1080],
    "monitors": [
        {
            "rect": [0, 0, 1920, 1080],
            "work": [0, 0, 1920, 1040],
            "scale": 1.0,
            "primary": True,
        }
    ],
}


def _default_answer(operation: str) -> object:
    if operation == "system.dpi":
        return True

    if operation == "system.monitors":
        return DESKTOP_ANSWER

    if operation == "input.resolve_key":
        return {"ok": True, "vk": 0x4C, "shift": False, "ctrl": False, "alt": False}

    if operation == "input.pointer":
        return {"x": 0, "y": 0}

    return None


class FakeTransport:
    def __init__(self, answers: dict[str, object] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.answers = answers if answers is not None else {}

    def call(self, operation: str, payload: dict[str, object]) -> object:
        self.calls.append((operation, payload))
        answer = self.answers[operation] if operation in self.answers else _default_answer(operation)

        if callable(answer):
            return answer(payload)

        return answer


def _desktop(
    scale: float = 1.0,
    virtual: tuple[float, float, float, float] = (0.0, 0.0, 1920.0, 1080.0),
) -> Desktop:
    return Desktop(
        monitors=(
            Monitor(
                rect=virtual,
                work=(virtual[0], virtual[1], virtual[2], virtual[3] - 40.0),
                scale=scale,
                primary=True,
            ),
        ),
        virtual=virtual,
        scale=scale,
    )


def _input_calls(transport: FakeTransport) -> list[tuple[str, dict[str, object]]]:
    return [call for call in transport.calls if not call[0].startswith("system.")]


def test_press_shift_tab_holds_then_releases_in_reverse_order() -> None:
    transport = FakeTransport()
    device = WindowsInput(bridge=transport, desktop=_desktop())

    result = device.press("shift+tab")

    assert result is True
    assert _input_calls(transport) == [
        ("input.key", {"vk": 0x10, "down": True}),
        ("input.key", {"vk": 0x09, "down": True}),
        ("input.key", {"vk": 0x09, "down": False}),
        ("input.key", {"vk": 0x10, "down": False}),
    ]


def test_press_does_nothing_when_stopped() -> None:
    transport = FakeTransport()
    device = WindowsInput(bridge=transport, desktop=_desktop())

    result = device.press("enter", should_stop=lambda: True)

    assert result is False
    assert transport.calls == []


def test_press_propagates_a_native_input_error() -> None:
    def fail_key(payload: dict[str, object]) -> object:
        raise OSError("key was rejected")

    transport = FakeTransport({"input.key": fail_key})
    device = WindowsInput(bridge=transport, desktop=_desktop())

    with pytest.raises(OSError):
        device.press("enter")


def test_type_text_splits_into_sixteen_character_chunks() -> None:
    text = "a" * 16 + "b" * 16 + "c" * 8
    transport = FakeTransport()

    result = WindowsInput(bridge=transport, desktop=_desktop()).type_text(text)

    chunks = [payload["text"] for operation, payload in transport.calls if operation == "input.text"]
    assert result is True
    assert chunks == [text[:16], text[16:32], text[32:]]


def test_type_text_returns_false_when_stopped_between_chunks() -> None:
    checks: list[bool] = []

    def should_stop() -> bool:
        checks.append(True)
        return len(checks) > 1

    transport = FakeTransport()

    result = WindowsInput(bridge=transport, desktop=_desktop()).type_text("x" * 40, should_stop)

    chunks = [payload["text"] for operation, payload in transport.calls if operation == "input.text"]
    assert result is False
    assert chunks == ["x" * 16]


def test_type_text_preserves_non_ascii_text() -> None:
    text = "abrí la ventana ñ"
    transport = FakeTransport()

    result = WindowsInput(bridge=transport, desktop=_desktop()).type_text(text)

    chunks = [payload["text"] for operation, payload in transport.calls if operation == "input.text"]
    assert result is True
    assert "".join(str(chunk) for chunk in chunks) == text


def test_click_double_uses_the_desktop_scale_for_every_click() -> None:
    transport = FakeTransport()
    desktop = _desktop(scale=2.0, virtual=(0.0, 0.0, 3840.0, 2160.0))
    device = WindowsInput(bridge=transport, desktop=desktop)

    result = device.click(10.0, 20.0, count=2, settle_s=0.0)

    assert result is True
    assert _input_calls(transport) == [
        ("input.move", {"x": 20, "y": 40}),
        ("input.button", {"button": "left", "down": True}),
        ("input.button", {"button": "left", "down": False}),
        ("input.move", {"x": 20, "y": 40}),
        ("input.button", {"button": "left", "down": True}),
        ("input.button", {"button": "left", "down": False}),
    ]


def test_move_pointer_sends_the_converted_point() -> None:
    transport = FakeTransport()
    desktop = _desktop(scale=2.0, virtual=(0.0, 0.0, 3840.0, 2160.0))

    WindowsInput(bridge=transport, desktop=desktop).move_pointer(10.0, 20.0)

    assert _input_calls(transport) == [("input.move", {"x": 20, "y": 40})]


def test_screen_height_is_the_virtual_desktop_height_in_points() -> None:
    desktop = _desktop(scale=2.0, virtual=(0.0, 0.0, 3840.0, 2160.0))

    assert WindowsInput(bridge=FakeTransport(), desktop=desktop).screen_height() == 1080.0


def test_screen_height_falls_back_to_zero_when_the_desktop_cannot_be_read() -> None:
    def fail(_payload: dict[str, object]) -> object:
        raise OSError("monitor query failed")

    transport = FakeTransport({"system.monitors": fail})

    assert WindowsInput(bridge=transport).screen_height() == 0.0


def test_click_with_right_button_uses_the_right_button() -> None:
    transport = FakeTransport()
    device = WindowsInput(bridge=transport, desktop=_desktop())

    result = device.click(1.0, 2.0, button="right", settle_s=0.0)

    buttons = [payload for operation, payload in transport.calls if operation == "input.button"]
    assert result is True
    assert buttons == [
        {"button": "right", "down": True},
        {"button": "right", "down": False},
    ]

