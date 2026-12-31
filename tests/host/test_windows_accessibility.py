from __future__ import annotations

import pytest

from runtime.host.windows.accessibility import SYSTEMWIDE, WindowsAccessibility
from runtime.host.windows.geometry import Desktop, Monitor

DESKTOP_ANSWER: dict[str, object] = {
    "virtual": [0, 0, 1920, 1080],
    "monitors": [{
        "rect": [0, 0, 1920, 1080],
        "work": [0, 0, 1920, 1040],
        "scale": 1.0,
        "primary": True,
    }],
}


def _default_answer(operation: str) -> object:
    if operation == "system.dpi":
        return True

    if operation == "system.monitors":
        return DESKTOP_ANSWER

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
    scale: float = 2.0,
    virtual: tuple[float, float, float, float] = (-1920.0, -1080.0, 3840.0, 2160.0),
) -> Desktop:
    monitor = Monitor(
        rect=virtual,
        work=(virtual[0], virtual[1], virtual[2], virtual[3] - 40.0),
        scale=scale,
        primary=True,
    )
    return Desktop(monitors=(monitor,), virtual=virtual, scale=scale)


def test_attrs_requests_the_names_and_fills_missing_values_with_none() -> None:
    transport = FakeTransport(
        {"screen.attrs": {"AXRole": "AXButton", "AXChildren": [4, 5]}}
    )
    accessibility = WindowsAccessibility(bridge=transport, desktop=_desktop())

    result = accessibility.attrs(7, ["AXRole", "AXTitle", "AXChildren", "AXEnabled"])

    assert transport.calls[-1] == (
        "screen.attrs",
        {"handle": 7, "names": ["AXRole", "AXTitle", "AXChildren", "AXEnabled"]},
    )
    assert result == {
        "AXRole": "AXButton",
        "AXTitle": None,
        "AXChildren": [4, 5],
        "AXEnabled": None,
    }
    assert accessibility.last_error == 0


def test_attrs_converts_frames_with_negative_origin_and_passes_other_values() -> None:
    transport = FakeTransport(
        {
            "screen.attrs": {
                "AXFrame": [100, 200, 400, 300],
                "AXPosition": [100, 200],
                "AXSize": [400, 300],
                "AXEnabled": True,
                "AXRole": "AXButton",
                "AXChildren": [2, 3],
            }
        }
    )
    accessibility = WindowsAccessibility(bridge=transport, desktop=_desktop())

    result = accessibility.attrs(
        7, ["AXFrame", "AXPosition", "AXSize", "AXEnabled", "AXRole", "AXChildren"]
    )

    assert result["AXFrame"] == [1010.0, 640.0, 200.0, 150.0]
    assert result["AXPosition"] == (1010.0, 640.0)
    assert result["AXSize"] == [200.0, 150.0]
    assert result["AXEnabled"] is True
    assert result["AXRole"] == "AXButton"
    assert result["AXChildren"] == [2, 3]


def test_attrs_returns_none_for_malformed_frames() -> None:
    transport = FakeTransport(
        {
            "screen.attrs": {
                "AXFrame": [1, 2, 3],
                "AXPosition": ["x", 2],
                "AXSize": True,
            }
        }
    )
    accessibility = WindowsAccessibility(bridge=transport, desktop=_desktop())

    result = accessibility.attrs(7, ["AXFrame", "AXPosition", "AXSize"])

    assert result == {"AXFrame": None, "AXPosition": None, "AXSize": None}


def test_attrs_loads_the_desktop_lazily_when_a_frame_arrives() -> None:
    transport = FakeTransport({"screen.attrs": {"AXFrame": [10, 20, 30, 40]}})
    accessibility = WindowsAccessibility(bridge=transport)

    result = accessibility.attrs(7, ["AXFrame"])

    assert result == {"AXFrame": [10.0, 20.0, 30.0, 40.0]}
    assert [operation for operation, _ in transport.calls] == [
        "screen.attrs",
        "system.dpi",
        "system.monitors",
    ]


def test_attr_raw_converts_frames_and_passes_other_values() -> None:
    transport = FakeTransport(
        {
            "screen.attr_raw": lambda payload: [100, 200, 400, 300]
            if payload["name"] == "AXFrame"
            else "Guardar"
        }
    )
    accessibility = WindowsAccessibility(bridge=transport, desktop=_desktop())

    frame = accessibility.attr_raw(7, "AXFrame")
    title = accessibility.attr_raw(7, "AXTitle")

    assert frame == [1010.0, 640.0, 200.0, 150.0]
    assert title == "Guardar"
    assert accessibility.last_error == 0


def test_failures_never_raise_and_mark_last_error() -> None:
    def fail(payload: dict[str, object]) -> object:
        raise OSError("bridge unavailable")

    accessibility = WindowsAccessibility(
        bridge=FakeTransport({operation: fail for operation in ["screen.attrs"]}),
        desktop=_desktop(),
    )
    transport = accessibility._transport()
    transport.answers.update(
        {
            "screen.attr_raw": fail,
            "screen.perform": fail,
            "screen.set_attr": fail,
            "screen.actions": fail,
            "screen.app_element": fail,
            "screen.pid_of": fail,
            "screen.element_at": fail,
        }
    )

    assert accessibility.attrs(1, ["AXRole"]) == {"AXRole": None}
    assert accessibility.last_error == 1
    assert accessibility.attr_raw(1, "AXRole") is None
    assert accessibility.last_error == 1
    assert accessibility.perform(1, "AXPress") == 1
    assert accessibility.last_error == 1
    assert accessibility.set_attr(1, "AXFocused", True) == 1
    assert accessibility.last_error == 1
    assert accessibility.action_names(1) == []
    assert accessibility.last_error == 1
    assert accessibility.app_element(10) is None
    assert accessibility.last_error == 1
    assert accessibility.pid_of(1) is None
    assert accessibility.last_error == 1
    assert accessibility.element_at(1, 1.0, 2.0) is None
    assert accessibility.last_error == 1


def test_malformed_answers_never_raise_and_return_empty_values() -> None:
    transport = FakeTransport(
        {
            "screen.attrs": "not a mapping",
            "screen.perform": "one",
            "screen.set_attr": True,
            "screen.actions": {"AXPress": True},
            "screen.app_element": True,
            "screen.pid_of": "seven",
            "screen.element_at": "ten",
        }
    )
    accessibility = WindowsAccessibility(bridge=transport, desktop=_desktop())

    assert accessibility.attrs(1, ["AXRole"]) == {"AXRole": None}
    assert accessibility.perform(1, "AXPress") == 1
    assert accessibility.set_attr(1, "AXFocused", True) == 1
    assert accessibility.action_names(1) == []
    assert accessibility.app_element(10) is None
    assert accessibility.pid_of(1) is None
    assert accessibility.element_at(1, 1.0, 2.0) is None
    assert accessibility.last_error == 1


def test_set_attr_action_names_and_perform_return_native_answers() -> None:
    transport = FakeTransport(
        {
            "screen.set_attr": 0,
            "screen.actions": ["AXPress", "AXScrollToVisible"],
            "screen.perform": 0,
            "screen.app_element": 12,
            "screen.pid_of": 34,
        }
    )
    accessibility = WindowsAccessibility(bridge=transport, desktop=_desktop())

    assert accessibility.set_attr(5, "AXValue", "hola") == 0
    assert accessibility.action_names(5) == ["AXPress", "AXScrollToVisible"]
    assert accessibility.perform(5, "AXPress") == 0
    assert accessibility.app_element(44) == 12
    assert accessibility.pid_of(5) == 34
    assert transport.calls[0] == (
        "screen.set_attr",
        {"handle": 5, "name": "AXValue", "value": "hola"},
    )
    assert transport.calls[1] == ("screen.actions", {"handle": 5})
    assert transport.calls[2] == ("screen.perform", {"handle": 5, "action": "AXPress"})
    assert accessibility.systemwide == SYSTEMWIDE


def test_element_at_converts_points_to_pixels_before_the_native_call() -> None:
    transport = FakeTransport({"screen.element_at": 55})
    accessibility = WindowsAccessibility(bridge=transport, desktop=_desktop())

    result = accessibility.element_at(77, 10.0, 20.0)

    assert result == 55
    assert transport.calls == [
        ("screen.element_at", {"handle": 77, "x": -1900, "y": -1040})
    ]


def test_actions_protocol_returns_pyobjc_shaped_tuples() -> None:
    transport = FakeTransport(
        {
            "screen.perform": 0,
            "screen.actions": lambda payload: ["AXPress"]
            if payload["handle"] == 1
            else [],
            "screen.attr_raw": lambda payload: "hola"
            if payload["name"] == "AXValue"
            else None,
            "screen.element_at": lambda payload: 88 if payload["handle"] == 77 else None,
        }
    )
    accessibility = WindowsAccessibility(bridge=transport, desktop=_desktop())
    actions = accessibility.AS

    assert actions.AXUIElementPerformAction(1, "AXPress") == 0
    assert actions.AXUIElementCopyActionNames(1, None) == (0, ["AXPress"])
    assert actions.AXUIElementCopyActionNames(2, None) == (1, [])
    assert actions.AXUIElementCopyAttributeValue(1, "AXValue", None) == (0, "hola")
    assert actions.AXUIElementCopyAttributeValue(1, "AXTitle", None) == (1, None)
    assert actions.AXUIElementCopyElementAtPosition(77, 10.0, 20.0, None) == (0, 88)
    assert actions.AXUIElementCopyElementAtPosition(99, 10.0, 20.0, None) == (1, None)


def test_front_validates_the_native_record_and_marks_failures() -> None:
    answer = {"pid": 42, "name": "Nota", "bundle_id": "notepad.exe", "path": "C:\n.exe"}
    accessibility = WindowsAccessibility(bridge=FakeTransport({"screen.front": answer}))

    assert accessibility.front() == answer
    assert accessibility.last_error == 0
    fallback = WindowsAccessibility(
        bridge=FakeTransport({"screen.front": {"pid": 7, "name": 1, "bundle_id": None}})
    )
    assert fallback.front() == {"name": "", "bundle_id": "", "pid": 7, "path": ""}

    for bad in (None, "not a mapping", {"pid": 0}, {"pid": True}, {"pid": "7"}):
        rejected = WindowsAccessibility(bridge=FakeTransport({"screen.front": bad}))
        assert rejected.front() is None
        assert rejected.last_error == 1

    def fail(payload: dict[str, object]) -> object:
        raise OSError("bridge down")
    broken = WindowsAccessibility(bridge=FakeTransport({"screen.front": fail}))
    assert broken.front() is None
    assert broken.last_error == 1
