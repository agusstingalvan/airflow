from __future__ import annotations

import pytest

from runtime.host.windows.apps import WindowsApps

NOTEPAD_PATH = "C:\\Windows\\System32\\notepad.exe"
CHROME_PATH = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
CALCULATOR_PATH = "C:\\Windows\\System32\\calc.exe"


class FakeTransport:
    def __init__(self, answers: dict[str, object] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.answers = answers if answers is not None else {}

    def call(self, operation: str, payload: dict[str, object]) -> object:
        self.calls.append((operation, payload))
        answer = self.answers.get(operation)

        if callable(answer):
            return answer(payload)

        return answer


def _apps(entries: list[dict[str, object]]) -> tuple[WindowsApps, FakeTransport]:
    transport = FakeTransport({"apps.index": entries})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    return apps, transport


def test_index_folds_names_and_adds_the_stem_without_overwriting_a_name() -> None:
    transport = FakeTransport({
        "apps.index": [
            {"name": "Calc", "path": "C:\\Tools\\other.exe"},
            {"name": "Bloc de notas", "path": NOTEPAD_PATH},
            {"name": "Calculadora", "path": CALCULATOR_PATH},
        ]
    })
    apps = WindowsApps(bridge=transport, browser_bundles=())

    index = apps.index()

    assert index == {
        "calc": "C:\\Tools\\other.exe",
        "other": "C:\\Tools\\other.exe",
        "bloc de notas": NOTEPAD_PATH,
        "notepad": NOTEPAD_PATH,
        "calculadora": CALCULATOR_PATH,
    }
    assert transport.calls == [("apps.index", {})]


def test_index_ignores_entries_with_an_empty_name_or_path() -> None:
    apps, _transport = _apps([
        {"name": "", "path": "C:\\Windows\\empty-name.exe"},
        {"name": "Sin ruta", "path": ""},
        {"name": "Valid", "path": "C:\\Valid\\tool.exe"},
    ])

    assert apps.index() == {"valid": "C:\\Valid\\tool.exe", "tool": "C:\\Valid\\tool.exe"}


@pytest.mark.parametrize("answer", [
    {"name": "App", "path": "C:\\App.exe"},
    ["not a dict"],
    [{"name": "App"}],
    [{"name": "App", "path": 3}],
    [{"name": 3, "path": "C:\\App.exe"}],
])
def test_index_returns_empty_for_an_invalid_native_shape(answer: object) -> None:
    transport = FakeTransport({"apps.index": answer})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    assert apps.index() == {}


def test_index_returns_empty_when_the_bridge_fails() -> None:
    def fail(_payload: dict[str, object]) -> object:
        raise OSError("native call failed")

    transport = FakeTransport({"apps.index": fail})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    assert apps.index() == {}


def test_index_is_requested_once_across_repeated_calls_and_resolve() -> None:
    apps, transport = _apps([{"name": "Bloc de notas", "path": NOTEPAD_PATH}])

    first = apps.index()
    second = apps.index()
    resolved = apps.resolve("Bloc de notas")

    assert first == second
    assert resolved == (NOTEPAD_PATH, "exact")
    assert [call for call in transport.calls if call[0] == "apps.index"] == [
        ("apps.index", {})
    ]


def test_resolve_matches_the_exact_name_and_drops_a_spoken_exe_suffix() -> None:
    apps, _transport = _apps([{"name": "Bloc de notas", "path": NOTEPAD_PATH}])

    assert apps.resolve("Bloc de Notas") == (NOTEPAD_PATH, "exact")
    assert apps.resolve("bloc de notas.exe") == (NOTEPAD_PATH, "exact")


def test_resolve_reports_a_unique_prefix() -> None:
    apps, _transport = _apps([
        {"name": "Chrome", "path": CHROME_PATH},
        {"name": "Calculadora", "path": CALCULATOR_PATH},
    ])

    assert apps.resolve("chro") == (CHROME_PATH, "prefix")


def test_resolve_uses_fuzzy_matching_for_a_misspelled_invented_name() -> None:
    path = "C:\\Program Files\\Espotifon\\espotifon.exe"
    apps, _transport = _apps([{"name": "Espotifon", "path": path}])

    assert apps.resolve("espotifai") == (path, "fuzzy")


def test_launch_returns_true_for_an_accepted_launch_and_sends_the_path() -> None:
    transport = FakeTransport({"apps.launch": True})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    result = apps.launch(NOTEPAD_PATH)

    assert result is True
    assert transport.calls == [("apps.launch", {"path": NOTEPAD_PATH})]


@pytest.mark.parametrize("answer", [False, 1, "true", None])
def test_launch_returns_false_for_anything_but_exact_true(answer: object) -> None:
    transport = FakeTransport({"apps.launch": answer})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    assert apps.launch(NOTEPAD_PATH) is False


def test_launch_returns_false_when_the_bridge_fails() -> None:
    def fail(_payload: dict[str, object]) -> object:
        raise OSError("launch failed")

    transport = FakeTransport({"apps.launch": fail})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    assert apps.launch(NOTEPAD_PATH) is False


def test_is_browser_reads_the_win32_bundles_from_the_data_overlay() -> None:
    apps = WindowsApps(bridge=FakeTransport())

    assert apps.is_browser(CHROME_PATH) is True
    assert apps.is_browser("C:/Program Files/Google/Chrome/Application/CHROME.EXE") is True
    assert apps.is_browser("C:\\Windows\\notepad.exe") is False
    assert apps.is_browser("") is False


def test_is_browser_uses_injected_bundle_ids() -> None:
    apps = WindowsApps(bridge=FakeTransport(), browser_bundles=["Custom.EXE"])

    assert apps.is_browser("C:\\Tools\\custom.exe") is True
    assert apps.is_browser(CHROME_PATH) is False


def test_default_browser_returns_the_native_string_and_asks_with_no_payload() -> None:
    transport = FakeTransport({"apps.default_browser": CHROME_PATH})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    result = apps.default_browser()

    assert result == CHROME_PATH
    assert transport.calls == [("apps.default_browser", {})]


@pytest.mark.parametrize("answer", [None, "", 7])
def test_default_browser_returns_none_for_missing_or_malformed_answers(answer: object) -> None:
    transport = FakeTransport({"apps.default_browser": answer})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    assert apps.default_browser() is None


def test_default_browser_returns_none_when_the_bridge_fails() -> None:
    def fail(_payload: dict[str, object]) -> object:
        raise OSError("registry read failed")

    transport = FakeTransport({"apps.default_browser": fail})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    assert apps.default_browser() is None


def test_default_for_path_returns_the_native_string_and_sends_the_path() -> None:
    transport = FakeTransport({"apps.default_for_path": NOTEPAD_PATH})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    result = apps.default_for_path("C:\\Users\\ana\\Notes\\todo.txt")

    assert result == NOTEPAD_PATH
    assert transport.calls == [
        ("apps.default_for_path", {"path": "C:\\Users\\ana\\Notes\\todo.txt"})
    ]


@pytest.mark.parametrize("answer", [None, "", 7])
def test_default_for_path_returns_none_for_missing_or_malformed_answers(answer: object) -> None:
    transport = FakeTransport({"apps.default_for_path": answer})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    assert apps.default_for_path("todo.txt") is None


def test_default_for_path_returns_none_when_the_bridge_fails() -> None:
    def fail(_payload: dict[str, object]) -> object:
        raise OSError("association lookup failed")

    transport = FakeTransport({"apps.default_for_path": fail})
    apps = WindowsApps(bridge=transport, browser_bundles=())

    assert apps.default_for_path("todo.txt") is None
