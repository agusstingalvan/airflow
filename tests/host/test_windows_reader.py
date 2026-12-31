from __future__ import annotations

from runtime.host.windows.geometry import Desktop, Monitor
from runtime.host.windows.reader import WindowsReader

DESKTOP_ANSWER: dict[str, object] = {
    "virtual": [0, 0, 1920, 1080],
    "monitors": [{
        "rect": [0, 0, 1920, 1080],
        "work": [0, 0, 1920, 1040],
        "scale": 1.0,
        "primary": True,
    }],
}


def _desktop() -> Desktop:
    virtual = (-100.0, -50.0, 2000.0, 1000.0)
    return Desktop(
        monitors=(Monitor(rect=virtual, work=virtual, scale=2.0, primary=True),),
        virtual=virtual,
        scale=2.0,
    )


def _window_nodes() -> dict[int, dict[str, object]]:
    return {
        1: {
            "AXRole": "AXWindow",
            "AXTitle": "Notas",
            "AXFrame": [-100, -50, 800, 600],
            "AXChildren": [2],
        },
        2: {
            "AXRole": "AXGroup",
            "AXFrame": [-100, -50, 600, 400],
            "AXChildren": [3, 4],
        },
        3: {
            "AXRole": "AXButton",
            "AXTitle": "Guardar",
            "AXFrame": [0, 50, 160, 60],
            "AXEnabled": True,
        },
        4: {
            "AXRole": "AXTextField",
            "AXTitle": "hola",
            "AXValue": "hola",
            "AXFrame": [100, 100, 200, 40],
        },
    }


def _menu_nodes() -> dict[int, dict[str, object]]:
    return {
        10: {"AXRole": "AXMenuBar", "AXChildren": [11]},
        11: {
            "AXRole": "AXMenu",
            "AXTitle": "Archivo",
            "AXChildren": [12],
        },
        12: {
            "AXRole": "AXMenuItem",
            "AXTitle": "Guardar",
            "AXEnabled": True,
        },
    }


class FakeTransport:
    def __init__(
        self,
        nodes: dict[int, dict[str, object]] | None = None,
        raw: dict[tuple[int, str], object] | None = None,
        answers: dict[str, object] | None = None,
    ) -> None:
        self.nodes = nodes if nodes is not None else _window_nodes()
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.raw: dict[tuple[int, str], object] = {
            (100, "AXFocusedUIElement"): 3,
            (100, "AXFocusedWindow"): 1,
            (100, "AXMainWindow"): 1,
            (100, "AXWindows"): [1],
        }
        self.raw.update(raw or {})
        self.answers = answers or {}

    def call(self, operation: str, payload: dict[str, object]) -> object:
        self.calls.append((operation, payload))

        if operation in self.answers:
            answer = self.answers[operation]
            return answer(payload) if callable(answer) else answer

        if operation == "system.dpi":
            return True

        if operation == "system.monitors":
            return DESKTOP_ANSWER

        if operation == "screen.app_element":
            return 100

        if operation == "screen.attrs":
            node = self.nodes.get(int(payload["handle"]), {})
            return {name: node[name] for name in payload["names"] if name in node}

        if operation == "screen.attr_raw":
            key = (int(payload["handle"]), str(payload["name"]))
            return self.raw.get(key)

        return None


def _collect(nodes: list[dict]) -> list[dict]:
    found: list[dict] = []

    for node in nodes:
        found.append(node)
        found.extend(_collect(node.get("children") or []))
    return found


def test_window_walks_a_fake_tree_with_frames_in_canonical_points() -> None:
    reader = WindowsReader(bridge=FakeTransport(), desktop=_desktop())

    info, stats = reader.window(100)

    tree = info["tree"]
    assert info["title"] == "Notas"
    assert tree["role"] == "AXWindow"
    assert tree["title"] == "Notas"
    assert tree["frame"] == [0.0, 0.0, 400.0, 300.0]

    group = tree["children"][0]
    button, field = group["children"]
    assert group["role"] == "AXGroup"
    assert button["role"] == "AXButton"
    assert button["title"] == "Guardar"
    assert button["frame"] == [50.0, 50.0, 80.0, 30.0]
    assert field["role"] == "AXTextField"
    assert field["value"] == "hola"
    assert field["frame"] == [100.0, 75.0, 100.0, 20.0]

    assert stats["nodes"] > 0

    for key in ("nodes", "unread", "truncated", "deepest", "failed", "ms", "limits"):
        assert key in stats


def test_keep_handles_keeps_the_native_handle_on_each_node_only_when_enabled() -> None:
    reader = WindowsReader(bridge=FakeTransport(), desktop=_desktop())

    reader.keep_handles = True
    info, _ = reader.window(100)
    kept = _collect([info["tree"]])
    assert {node["_ax"] for node in kept} == {1, 2, 3, 4}

    reader.keep_handles = False
    info, _ = reader.window(100)
    plain = _collect([info["tree"]])
    assert all("_ax" not in node for node in plain)


def test_focused_node_comes_from_the_focused_ui_element() -> None:
    reader = WindowsReader(bridge=FakeTransport(), desktop=_desktop())

    info, _ = reader.window(100)

    assert info["focused"]["role"] == "AXButton"
    assert info["focused"]["title"] == "Guardar"

    quiet = WindowsReader(
        bridge=FakeTransport(raw={(100, "AXFocusedUIElement"): None}),
        desktop=_desktop(),
    )
    info, _ = quiet.window(100)
    assert info["focused"] is None


def test_window_falls_back_from_focused_window_to_main_window_to_windows() -> None:
    main = WindowsReader(
        bridge=FakeTransport(
            raw={(100, "AXFocusedWindow"): None, (100, "AXMainWindow"): 1}
        ),
        desktop=_desktop(),
    )
    info, _ = main.window(100)
    assert info["title"] == "Notas"

    listed = WindowsReader(
        bridge=FakeTransport(
            raw={
                (100, "AXFocusedWindow"): None,
                (100, "AXMainWindow"): None,
                (100, "AXWindows"): [1],
            }
        ),
        desktop=_desktop(),
    )
    info, _ = listed.window(100)
    assert info["title"] == "Notas"


def test_window_without_a_window_or_app_returns_empty_info_with_an_error() -> None:
    missing = WindowsReader(
        bridge=FakeTransport(
            raw={
                (100, "AXFocusedUIElement"): None,
                (100, "AXFocusedWindow"): None,
                (100, "AXMainWindow"): None,
                (100, "AXWindows"): [],
            }
        ),
        desktop=_desktop(),
    )

    info, stats = missing.window(100)
    assert info == {"title": "", "tree": None, "focused": None}
    assert stats["error"] == "no window"

    no_app = WindowsReader(
        bridge=FakeTransport(answers={"screen.app_element": None}),
        desktop=_desktop(),
    )
    info, stats = no_app.window(100)
    assert info == {"title": "", "tree": None, "focused": None}
    assert stats["error"] == "no app"


def test_front_maps_the_native_record_and_rejects_missing_or_malformed_answers() -> None:
    answer = {
        "pid": 42,
        "name": "Notepad",
        "bundle_id": "notepad.exe",
        "path": "C:\\Windows\\notepad.exe",
    }
    reader = WindowsReader(bridge=FakeTransport(answers={"screen.front": answer}))

    assert reader.front() == {
        "name": "Notepad",
        "bundle_id": "notepad.exe",
        "pid": 42,
        "path": "C:\\Windows\\notepad.exe",
        "regular": True,
        "via": "foreground",
    }

    for bad in (None, "garbage", {"pid": 0}, {"pid": True}):
        rejected = WindowsReader(bridge=FakeTransport(answers={"screen.front": bad}))
        assert rejected.front() is None
        assert rejected.ax.last_error == 1


def test_menu_tree_walks_the_menu_bar_and_reports_missing_bars() -> None:
    reader = WindowsReader(
        bridge=FakeTransport(
            nodes=_menu_nodes(),
            raw={(100, "AXMenuBar"): 10},
        ),
        desktop=_desktop(),
    )

    tree, stats = reader.menu_tree(100)

    assert tree["role"] == "AXMenuBar"
    menu = tree["children"][0]
    item = menu["children"][0]
    assert menu["role"] == "AXMenu"
    assert menu["title"] == "Archivo"
    assert item["role"] == "AXMenuItem"
    assert item["title"] == "Guardar"
    assert item["enabled"] is True
    assert stats["nodes"] == 3

    no_bar = WindowsReader(
        bridge=FakeTransport(raw={(100, "AXMenuBar"): None}),
        desktop=_desktop(),
    )
    tree, stats = no_bar.menu_tree(100)
    assert tree is None
    assert stats["error"] == "no menu bar"

    no_app = WindowsReader(
        bridge=FakeTransport(answers={"screen.app_element": None}),
        desktop=_desktop(),
    )
    tree, stats = no_app.menu_tree(100)
    assert tree is None
    assert stats["error"] == "no app"


def test_pump_trust_and_app_flag_are_harmless() -> None:
    reader = WindowsReader(bridge=FakeTransport())

    reader.pump(0)

    assert reader.trusted() is True
    assert reader.prompt_trust() is True
    assert reader.set_app_flag(100, "AXManualAccessibility", True) == 0
