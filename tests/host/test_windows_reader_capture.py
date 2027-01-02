from __future__ import annotations

import sys

import pytest

from runtime import axtree
from runtime.host.windows.accessibility import WindowsAccessibility
from runtime.host.windows.geometry import Desktop, Monitor
from runtime.host.windows.reader import WindowsReader, is_browser_app

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32",
    reason="the Windows safety overlay marks IsPassword secure",
)

FRONT_ANSWER: dict[str, object] = {
    "pid": 42,
    "name": "Notepad",
    "bundle_id": "notepad.exe",
    "path": "C:\\Windows\\notepad.exe",
}


def _desktop() -> Desktop:
    virtual = (0.0, 0.0, 1920.0, 1080.0)
    return Desktop(
        monitors=(Monitor(rect=virtual, work=virtual, scale=2.0, primary=True),),
        virtual=virtual,
        scale=2.0,
    )


def _nodes() -> dict[int, dict[str, object]]:
    return {
        1: {
            "AXRole": "AXWindow",
            "AXTitle": "Notas",
            "AXFrame": [100, 200, 800, 600],
            "AXChildren": [2, 3, 4],
        },
        2: {
            "AXRole": "AXButton",
            "AXTitle": "Guardar",
            "AXEnabled": True,
            "AXFrame": [200, 300, 160, 60],
        },
        3: {
            "AXRole": "AXTextField",
            "AXTitle": "Nombre",
            "AXValue": "hola",
            "AXEnabled": True,
            "AXFrame": [200, 400, 300, 40],
        },
        4: {
            "AXRole": "AXTextField",
            "AXSubrole": "IsPassword",
            "AXTitle": "Clave",
            "AXValue": "secreto",
            "AXEnabled": True,
            "AXFrame": [200, 500, 300, 40],
        },
    }


class FakeTransport:
    def __init__(self) -> None:
        self.nodes = _nodes()
        self.raw: dict[tuple[int, str], object] = {
            (100, "AXFocusedUIElement"): 3,
            (100, "AXFocusedWindow"): 1,
            (100, "AXMainWindow"): 1,
            (100, "AXWindows"): [1],
            (100, "AXMenuBar"): None,
        }

    def call(self, operation: str, payload: dict[str, object]) -> object:
        if operation == "system.dpi":
            return True

        if operation == "screen.front":
            return FRONT_ANSWER

        if operation == "screen.app_element":
            return 100

        if operation == "screen.pid_of":
            return 42

        if operation == "screen.attrs":
            node = self.nodes.get(int(payload["handle"]), {})
            return {name: node[name] for name in payload["names"] if name in node}

        if operation == "screen.attr_raw":
            return self.raw.get((int(payload["handle"]), str(payload["name"])))

        return None


def _reader() -> WindowsReader:
    reader = WindowsReader(bridge=FakeTransport(), desktop=_desktop())
    reader.ax = axtree._MainWindowBackend(reader.ax, lambda pid: is_browser_app(reader, pid))
    return reader


def _capture() -> axtree.Snapshot:
    return axtree.capture(_reader())


def test_make_reader_returns_the_wrapped_lazy_windows_reader_on_win32() -> None:
    reader = axtree.make_reader("win32")

    assert isinstance(reader, WindowsReader)
    assert isinstance(reader.ax, axtree._MainWindowBackend)
    assert isinstance(reader.ax.ax, WindowsAccessibility)


def test_capture_reads_the_windows_tree_into_a_snapshot_with_points_and_kinds() -> None:
    snapshot = _capture()

    assert snapshot.window == "Notas"
    assert snapshot.app["pid"] == 42

    elements = {(element.role, element.label): element for element in snapshot.elements}
    button = elements[("AXButton", "Guardar")]
    field = elements[("AXTextField", "Nombre")]
    assert button.kind == "button"
    assert button.frame == [100.0, 150.0, 80.0, 30.0]
    assert field.kind == "textfield"
    assert field.frame == [100.0, 200.0, 150.0, 20.0]
    assert field.value == "hola"
    assert field.focused is True
    assert any(
        element.role == "AXTextField"
        and element.subrole == "IsPassword"
        and element.frame == [100.0, 250.0, 150.0, 20.0]
        for element in snapshot.elements
    )


@WINDOWS_ONLY
def test_capture_marks_a_windows_password_field_secure_without_its_value() -> None:
    snapshot = _capture()

    password = next(element for element in snapshot.elements if element.subrole == "IsPassword")
    assert password.role == "AXTextField"
    assert password.kind == "securefield"
    assert password.secure is True
    assert password.value == ""


def test_is_browser_app_uses_the_reader_record_and_handles_a_missing_lookup() -> None:
    from runtime.fast import config

    bundles = config().get("browser_bundles") or []
    assert bundles

    class BrowserReader:
        def app_by_pid(self, pid: int) -> dict[str, str]:
            return {"bundle_id": bundles[0]}

    assert is_browser_app(BrowserReader(), 42) is True
    assert is_browser_app(object(), 42) is False
