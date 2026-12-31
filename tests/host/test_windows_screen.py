from __future__ import annotations

from runtime.host.windows.geometry import Desktop, Monitor
from runtime.host.windows.reader import WindowsReader
from runtime.host.windows.screen import WindowsScreenReader


class FakeAccessibility:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object, object]] = []
        self.app_handle: object = 77

    def attrs(self, handle: object, names: object) -> dict:
        self.calls.append(("attrs", handle, list(names)))
        return {"AXRole": "AXButton"}

    def attr_raw(self, handle: object, name: str) -> object:
        self.calls.append(("attr_raw", handle, name))
        return "Guardar"

    def set_attr(self, handle: object, name: str, value: object) -> int:
        self.calls.append(("set_attr", handle, (name, value)))
        return 0

    def app_element(self, pid: int) -> object:
        self.calls.append(("app_element", pid, None))
        return self.app_handle

    def perform(self, handle: object, action: str) -> int:
        self.calls.append(("perform", handle, action))
        return 0

    def element_at(self, app_handle: object, x: float, y: float) -> object:
        self.calls.append(("element_at", app_handle, (x, y)))
        return 88


class FakeReader:
    def __init__(self) -> None:
        self.ax = FakeAccessibility()
        self.calls: list[tuple[str, object, object]] = []
        self.front_answer: dict | None = {
            "name": "Notas",
            "bundle_id": "notepad.exe",
            "pid": 10,
            "path": "C:\\notepad.exe",
            "regular": True,
            "via": "foreground",
        }

    def front(self) -> dict | None:
        self.calls.append(("front", None, None))
        return self.front_answer

    def window(self, pid: int, limits: object = None) -> tuple[dict, dict]:
        self.calls.append(("window", pid, limits))
        return {"title": "Notas", "tree": {}, "focused": None}, {"nodes": 3}

    def menu_tree(self, pid: int, limits: object = None) -> tuple[dict | None, dict]:
        self.calls.append(("menu_tree", pid, limits))
        return {"role": "AXMenuBar"}, {"nodes": 2}

    def set_app_flag(self, pid: int, flag: str, value: bool) -> int:
        self.calls.append(("set_app_flag", pid, (flag, value)))
        return 0

    def pump(self, seconds: float = 0.05) -> None:
        self.calls.append(("pump", seconds, None))


class FakeTransport:
    def __init__(self, answers: dict[str, object]) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.answers = answers

    def call(self, operation: str, payload: dict[str, object]) -> object:
        self.calls.append((operation, payload))
        return self.answers.get(operation)


def _desktop() -> Desktop:
    virtual = (-1920.0, -1080.0, 3840.0, 2160.0)
    return Desktop(
        monitors=(Monitor(rect=virtual, work=virtual, scale=2.0, primary=True),),
        virtual=virtual,
        scale=2.0,
    )


def test_screen_reader_delegates_every_protocol_call_to_the_reader() -> None:
    reader = FakeReader()
    screen = WindowsScreenReader(reader=reader)
    limits = object()

    assert screen.front() == reader.front_answer
    assert screen.window(10, limits) == (
        {"title": "Notas", "tree": {}, "focused": None},
        {"nodes": 3},
    )
    assert screen.menu_tree(10, limits) == ({"role": "AXMenuBar"}, {"nodes": 2})
    assert screen.attrs(5, ["AXRole"]) == {"AXRole": "AXButton"}
    assert screen.attr_raw(5, "AXTitle") == "Guardar"
    assert screen.set_attr(5, "AXFocused", True) == 0
    assert screen.app_element(10) == 77
    assert screen.perform(5, "AXPress") == 0
    assert screen.set_app_flag(10, "AXManualAccessibility", True) == 0
    screen.pump(0)

    assert reader.calls == [
        ("front", None, None),
        ("window", 10, limits),
        ("menu_tree", 10, limits),
        ("set_app_flag", 10, ("AXManualAccessibility", True)),
        ("pump", 0, None),
    ]
    assert reader.ax.calls == [
        ("attrs", 5, ["AXRole"]),
        ("attr_raw", 5, "AXTitle"),
        ("set_attr", 5, ("AXFocused", True)),
        ("app_element", 10, None),
        ("perform", 5, "AXPress"),
    ]


def test_element_at_resolves_the_app_handle_and_converts_the_point() -> None:
    reader = FakeReader()
    screen = WindowsScreenReader(reader=reader)

    assert screen.element_at(10, 12.0, 34.0) == 88

    assert reader.ax.calls == [
        ("app_element", 10, None),
        ("element_at", 77, (12.0, 34.0)),
    ]


def test_element_at_rejects_invalid_pids_and_missing_apps() -> None:
    reader = FakeReader()
    screen = WindowsScreenReader(reader=reader)

    assert screen.element_at(True, 1.0, 2.0) is None
    assert screen.element_at("10", 1.0, 2.0) is None
    assert reader.ax.calls == []

    reader.ax.app_handle = None
    assert screen.element_at(10, 1.0, 2.0) is None
    assert reader.ax.calls == [("app_element", 10, None)]


def test_element_at_with_the_real_reader_converts_points_to_native_pixels() -> None:
    transport = FakeTransport(
        {"screen.app_element": 77, "screen.element_at": 555}
    )
    reader = WindowsReader(bridge=transport, desktop=_desktop())
    screen = WindowsScreenReader(reader=reader)

    result = screen.element_at(42, 10.0, 20.0)

    assert result == 555
    assert transport.calls == [
        ("screen.app_element", {"pid": 42}),
        ("screen.element_at", {"handle": 77, "x": -1900, "y": -1040}),
    ]


def test_element_at_without_an_app_returns_none() -> None:
    transport = FakeTransport({"screen.app_element": None})
    reader = WindowsReader(bridge=transport, desktop=_desktop())
    screen = WindowsScreenReader(reader=reader)

    assert screen.element_at(42, 10.0, 20.0) is None
    assert transport.calls == [("screen.app_element", {"pid": 42})]


def test_surface_properties_report_windows_truths() -> None:
    screen = WindowsScreenReader(reader=FakeReader())

    assert screen.panel_field_identifier("name") == ""
    assert screen.trusted() is True
    assert screen.prompt_trust() is True
    assert screen.set_app_flag(10, "AXManualAccessibility", True) == 0
