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


def test_glide_to_moves_along_the_path_and_ends_at_the_destination() -> None:
    transport = FakeTransport({"input.pointer": {"x": 0, "y": 0}})
    desktop = _desktop(scale=2.0, virtual=(0.0, 0.0, 3840.0, 2160.0))
    device = WindowsInput(bridge=transport, desktop=desktop)

    result = device.glide_to(50.0, 75.0, ms=0)

    moves = [payload for operation, payload in transport.calls if operation == "input.move"]
    assert result is True
    assert len(moves) == GLIDE_STEPS
    assert moves[-1] == {"x": 100, "y": 150}


def test_glide_to_stops_early_when_interrupted() -> None:
    checks: list[bool] = []

    def should_stop() -> bool:
        checks.append(True)
        return len(checks) > 4

    transport = FakeTransport({"input.pointer": {"x": 0, "y": 0}})
    device = WindowsInput(bridge=transport, desktop=_desktop())

    result = device.glide_to(200.0, 300.0, ms=0, should_stop=should_stop)

    moves = [payload for operation, payload in transport.calls if operation == "input.move"]
    assert result is False
    assert len(moves) == 4
    assert len(moves) < GLIDE_STEPS


def test_drag_moves_with_the_button_held_then_releases() -> None:
    transport = FakeTransport()
    device = WindowsInput(bridge=transport, desktop=_desktop())

    result = device.drag(10.0, 10.0, 50.0, 30.0, ms=0)

    calls = _input_calls(transport)
    moves = [payload for operation, payload in calls if operation == "input.move"]
    assert result is True
    assert calls[0] == ("input.move", {"x": 10, "y": 10})
    assert calls[1] == ("input.button", {"button": "left", "down": True})
    assert calls[-1] == ("input.button", {"button": "left", "down": False})
    assert len(moves) == DRAG_STEPS + 1
    assert moves[-1] == {"x": 50, "y": 30}


def test_drag_releases_the_button_when_interrupted() -> None:
    checks: list[bool] = []

    def should_stop() -> bool:
        checks.append(True)
        return len(checks) > 2

    transport = FakeTransport()
    device = WindowsInput(bridge=transport, desktop=_desktop())

    result = device.drag(10.0, 10.0, 50.0, 30.0, ms=0, should_stop=should_stop)

    calls = _input_calls(transport)
    assert result is False
    assert ("input.button", {"button": "left", "down": True}) in calls
    assert calls[-1] == ("input.button", {"button": "left", "down": False})


def test_drag_releases_the_button_when_a_move_raises() -> None:
    move_count = 0

    def fail_second_move(payload: dict[str, object]) -> object:
        nonlocal move_count
        move_count += 1
        if move_count == 2:
            raise OSError("move was rejected")

        return None

    transport = FakeTransport({"input.move": fail_second_move})
    device = WindowsInput(bridge=transport, desktop=_desktop())

    with pytest.raises(OSError):
        device.drag(10.0, 10.0, 50.0, 30.0, ms=0)

    calls = _input_calls(transport)
    assert calls[-1] == ("input.button", {"button": "left", "down": False})


@pytest.mark.parametrize(
    ("dy", "expected"),
    [(0, 0), (400, 960), (-50, -120), (10, 120), (1, 120), (-25, -120)],
)
def test_wheel_units_convert_pixels_to_wheel_delta(dy: float, expected: int) -> None:
    assert wheel_units(dy) == expected


def test_wheel_skips_zero_and_sends_the_units_for_a_turn() -> None:
    transport = FakeTransport()
    device = WindowsInput(bridge=transport, desktop=_desktop())

    device.wheel(0)
    assert transport.calls == []

    device.wheel(400)
    assert transport.calls == [("input.wheel", {"amount": 960})]


def test_pointer_position_converts_pixels_to_points() -> None:
    transport = FakeTransport({"input.pointer": {"x": 100, "y": 50}})
    desktop = _desktop(scale=2.0, virtual=(0.0, 0.0, 3840.0, 2160.0))
    device = WindowsInput(bridge=transport, desktop=desktop)

    assert device.pointer_position() == (50.0, 25.0)


def test_release_modifiers_calls_the_release_operation() -> None:
    transport = FakeTransport()

    WindowsInput(bridge=transport, desktop=_desktop()).release_modifiers()

    assert transport.calls == [("input.release", {})]


def test_desktop_is_loaded_once_across_calls() -> None:
    transport = FakeTransport()
    device = WindowsInput(bridge=transport)

    device.pointer_position()
    device.click(1.0, 1.0, settle_s=0.0)

    operations = [operation for operation, _payload in transport.calls]
    assert operations.count("system.dpi") == 1
    assert operations.count("system.monitors") == 1
