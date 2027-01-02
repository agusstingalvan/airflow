from __future__ import annotations

import inspect

from runtime.background.schema import Events
from runtime.host.windows.events import WindowsEvents
from runtime.host.windows.geometry import Desktop, Monitor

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

    if operation.startswith("events."):
        return True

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


def _parameters(method: object) -> list[tuple[str, object, object, object]]:
    parameters = list(inspect.signature(method).parameters.values())

    if parameters and parameters[0].name == "self":
        parameters = parameters[1:]

    return [(parameter.name, parameter.kind, parameter.default, parameter.annotation)
            for parameter in parameters]


def _event_calls(transport: FakeTransport) -> list[tuple[str, dict[str, object]]]:
    return [call for call in transport.calls if call[0].startswith("events.")]


def test_windows_events_matches_every_protocol_signature() -> None:
    events = WindowsEvents()

    for name in ("press", "type_text", "click", "wheel", "screen_height"):
        assert _parameters(getattr(events, name)) == _parameters(getattr(Events, name))


def test_press_ctrl_l_holds_then_releases_in_reverse_order() -> None:
    transport = FakeTransport()
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    result = events.press("ctrl+l", 42)

    assert result is True
    assert _event_calls(transport) == [
        ("events.key", {"pid": 42, "vk": 0x11, "down": True}),
        ("events.key", {"pid": 42, "vk": 0x4C, "down": True}),
        ("events.key", {"pid": 42, "vk": 0x4C, "down": False}),
        ("events.key", {"pid": 42, "vk": 0x11, "down": False}),
    ]


def test_invalid_combo_returns_false_without_calls() -> None:
    transport = FakeTransport()
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    assert events.press("bogus+l", 42) is False
    assert events.press("ctrl+ab", 42) is False
    assert transport.calls == []


def test_unknown_character_returns_false_without_posting() -> None:
    transport = FakeTransport({
        "input.resolve_key": {"ok": False, "vk": 0, "shift": False, "ctrl": False, "alt": False},
    })
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    assert events.press("ctrl+q", 42) is False
    assert _event_calls(transport) == []


def test_press_releases_the_modifiers_when_the_main_key_is_rejected() -> None:
    answers = iter([True, False, True])
    transport = FakeTransport({"events.key": lambda _payload: next(answers)})
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    result = events.press("ctrl+l", 42)

    assert result is False
    assert _event_calls(transport) == [
        ("events.key", {"pid": 42, "vk": 0x11, "down": True}),
        ("events.key", {"pid": 42, "vk": 0x4C, "down": True}),
        ("events.key", {"pid": 42, "vk": 0x11, "down": False}),
    ]


def test_type_text_posts_the_text_for_the_process() -> None:
    transport = FakeTransport()
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    result = events.type_text("abrí la ventana ñ", 42)

    assert result is True
    assert transport.calls == [("events.text", {"pid": 42, "text": "abrí la ventana ñ"})]


def test_click_converts_the_point_and_passes_count_and_button() -> None:
    transport = FakeTransport()
    desktop = _desktop(scale=2.0, virtual=(0.0, 0.0, 3840.0, 2160.0))
    events = WindowsEvents(bridge=transport, desktop=desktop)

    result = events.click(10.0, 20.0, 42, count=2, button="right")

    assert result is True
    assert _event_calls(transport) == [
        ("events.click", {"pid": 42, "x": 20, "y": 40, "button": "right", "count": 2}),
    ]


def test_click_defaults_to_a_single_left_click() -> None:
    transport = FakeTransport()
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    result = events.click(10.0, 20.0, 42)

    assert result is True
    assert _event_calls(transport) == [
        ("events.click", {"pid": 42, "x": 10, "y": 20, "button": "left", "count": 1}),
    ]


def test_wheel_converts_pixels_to_wheel_units() -> None:
    transport = FakeTransport()
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    result = events.wheel(400.0, 42)

    assert result is True
    assert _event_calls(transport) == [("events.wheel", {"pid": 42, "amount": 960})]


def test_wheel_of_zero_pixels_does_not_call_the_bridge() -> None:
    transport = FakeTransport()
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    assert events.wheel(0.0, 42) is False
    assert transport.calls == []


def test_screen_height_is_the_virtual_desktop_in_points() -> None:
    transport = FakeTransport()
    desktop = _desktop(scale=2.0, virtual=(0.0, 0.0, 3840.0, 2160.0))
    events = WindowsEvents(bridge=transport, desktop=desktop)

    assert events.screen_height() == 1080.0


def test_screen_height_loads_the_desktop_from_the_bridge() -> None:
    transport = FakeTransport()
    events = WindowsEvents(bridge=transport)

    assert events.screen_height() == 1080.0
    assert transport.calls == [("system.dpi", {}), ("system.monitors", {})]


def test_bridge_errors_return_false_or_zero() -> None:
    def fail(_payload: dict[str, object]) -> object:
        raise OSError("bridge unavailable")

    transport = FakeTransport({
        "system.monitors": fail,
        "input.resolve_key": fail,
        "events.key": fail,
        "events.text": fail,
        "events.click": fail,
        "events.wheel": fail,
    })
    events = WindowsEvents(bridge=transport)

    assert events.press("ctrl+l", 42) is False
    assert events.type_text("hola", 42) is False
    assert events.click(10.0, 20.0, 42) is False
    assert events.wheel(400.0, 42) is False
    assert events.screen_height() == 0.0


def test_non_boolean_bridge_answers_are_not_taken_as_posted() -> None:
    transport = FakeTransport({
        "events.text": None,
        "events.click": "true",
        "events.wheel": 1,
    })
    events = WindowsEvents(bridge=transport, desktop=_desktop())

    assert events.type_text("hola", 42) is False
    assert events.click(10.0, 20.0, 42) is False
    assert events.wheel(400.0, 42) is False
