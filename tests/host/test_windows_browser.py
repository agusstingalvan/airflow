from __future__ import annotations

from collections.abc import Sequence

import pytest

from runtime.host.windows.browser import MAXIMUM_TRAVERSAL_NODES, WindowsBrowser

CHROME_PATH = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
URL = "https://example.com/a"
CHROME_FRONT: dict[str, object] = {
    "name": "Chrome",
    "bundle_id": "chrome.exe",
    "pid": 42,
    "path": CHROME_PATH,
}


class FakeKeyboard:
    def __init__(self, error_at: int | None = None) -> None:
        self.events: list[tuple[str, str]] = []
        self.error_at = error_at

    def press(self, combo: str) -> None:
        self._record(("press", combo))

    def type_text(self, text: str) -> bool:
        self._record(("type", text))
        return True

    def _record(self, event: tuple[str, str]) -> None:
        self.events.append(event)

        if self.error_at is not None and len(self.events) - 1 == self.error_at:
            raise OSError("input failed")


class FakeAccessibility:
    def __init__(
        self,
        nodes: dict[object, dict[str, object]],
        window: int | None = 1,
        window_attribute: str = "AXFocusedWindow",
        app: int | None = 100,
        attrs_error: Exception | None = None,
        raw_error: Exception | None = None,
    ) -> None:
        self.nodes = nodes
        self.window = window
        self.window_attribute = window_attribute
        self.app = app
        self.attrs_error = attrs_error
        self.raw_error = raw_error
        self.requested_pids: list[int] = []

    def app_element(self, pid: int) -> object | None:
        self.requested_pids.append(pid)
        return self.app

    def attr_raw(self, _handle: object, name: str) -> object:
        if self.raw_error is not None:
            raise self.raw_error

        if name == self.window_attribute:
            return self.window

        return None

    def attrs(self, handle: object, names: Sequence[str]) -> object:
        if self.attrs_error is not None:
            raise self.attrs_error

        node = self.nodes.get(handle)

        if node is None:
            return {}

        return {name: node.get(name) for name in names}


class FakeReader:
    def __init__(self, front: dict | None, accessibility: FakeAccessibility) -> None:
        self._front = front
        self.ax = accessibility

    def front(self) -> dict | None:
        return self._front


def _address_nodes(
    value: str,
    title: str = "Address and search bar",
    role: str = "AXTextField",
    description: str = "",
) -> dict[int, dict[str, object]]:
    return {
        1: {"AXRole": "AXWindow", "AXChildren": [2]},

        2: {"AXRole": "AXGroup", "AXChildren": [3]},
        3: {
            "AXRole": role,
            "AXTitle": title,
            "AXDescription": description,
            "AXValue": value,
        },
    }


def _reader(
    value: str,
    title: str = "Address and search bar",
    role: str = "AXTextField",
    description: str = "",
) -> FakeReader:
    nodes = _address_nodes(value, title, role, description)
    accessibility = FakeAccessibility(nodes)

    return FakeReader(CHROME_FRONT, accessibility)


def test_navigate_focuses_the_address_bar_types_the_url_and_presses_enter() -> None:
    keyboard = FakeKeyboard()
    browser = WindowsBrowser(input_device=keyboard, bundle_ids=("chrome.exe",))

    result = browser.navigate(CHROME_PATH, URL)

    assert result == "same tab"
    assert keyboard.events == [("press", "ctrl+l"), ("type", URL), ("press", "enter")]


def test_navigate_returns_none_for_an_empty_url_without_input() -> None:
    keyboard = FakeKeyboard()
    browser = WindowsBrowser(input_device=keyboard, bundle_ids=("chrome.exe",))

    assert browser.navigate(CHROME_PATH, "") is None
    assert keyboard.events == []


def test_navigate_returns_none_for_a_non_string_url_without_input() -> None:
    keyboard = FakeKeyboard()
    browser = WindowsBrowser(input_device=keyboard, bundle_ids=("chrome.exe",))
    url: object = None

    assert browser.navigate(CHROME_PATH, url) is None
    assert keyboard.events == []


@pytest.mark.parametrize("error_at", [0, 1, 2])
def test_navigate_returns_none_when_the_input_raises_an_os_error(error_at: int) -> None:
    keyboard = FakeKeyboard(error_at=error_at)
    browser = WindowsBrowser(input_device=keyboard, bundle_ids=("chrome.exe",))

    assert browser.navigate(CHROME_PATH, URL) is None


def test_front_url_reads_the_address_bar_of_the_front_browser_window() -> None:
    reader = _reader(URL)
    browser = WindowsBrowser()

    result = browser.front_url(reader)

    assert result == URL
    assert reader.ax.requested_pids == [42]


def test_front_url_ignores_a_non_address_field_even_when_it_holds_a_url() -> None:
    reader = _reader(URL, title="Buscar")
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) is None


def test_front_url_returns_none_when_the_address_bar_value_is_not_a_web_url() -> None:
    reader = _reader("not a web address")
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) is None


def test_front_url_returns_none_when_the_front_app_is_not_a_known_browser() -> None:
    accessibility = FakeAccessibility(_address_nodes(URL))
    reader = FakeReader({**CHROME_FRONT, "bundle_id": "notepad.exe"}, accessibility)
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) is None


@pytest.mark.parametrize("front", [
    None,
    {"name": "Chrome"},
    {**CHROME_FRONT, "pid": 0},
    {**CHROME_FRONT, "pid": True},
    {**CHROME_FRONT, "pid": "42"},
])
def test_front_url_returns_none_for_an_unusable_front_app(front: dict | None) -> None:
    reader = FakeReader(front, FakeAccessibility(_address_nodes(URL)))
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) is None


def test_front_url_returns_none_when_there_is_no_window() -> None:
    accessibility = FakeAccessibility(_address_nodes(URL), window=None)
    reader = FakeReader(CHROME_FRONT, accessibility)
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) is None


def test_front_url_falls_back_to_the_main_window_when_no_focused_window_exists() -> None:
    accessibility = FakeAccessibility(
        _address_nodes(URL),
        window=1,
        window_attribute="AXMainWindow",
    )
    reader = FakeReader(CHROME_FRONT, accessibility)
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) == URL


def test_front_url_returns_none_when_the_tree_exceeds_the_node_limit() -> None:
    nodes: dict[int, dict[str, object]] = {}

    for handle in range(1, MAXIMUM_TRAVERSAL_NODES + 1):
        nodes[handle] = {"AXRole": "AXGroup", "AXChildren": [handle + 1]}

    nodes[MAXIMUM_TRAVERSAL_NODES + 1] = {
        "AXRole": "AXTextField",
        "AXTitle": "Address and search bar",
        "AXValue": URL,
    }
    reader = FakeReader(CHROME_FRONT, FakeAccessibility(nodes))
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) is None


@pytest.mark.parametrize(("raw_error", "attrs_error"), [
    (OSError("raw read failed"), None),
    (None, RuntimeError("attrs read failed")),
])
def test_front_url_returns_none_when_an_accessibility_read_raises(
    raw_error: Exception | None,
    attrs_error: Exception | None,
) -> None:
    accessibility = FakeAccessibility(
        _address_nodes(URL),
        raw_error=raw_error,
        attrs_error=attrs_error,
    )
    reader = FakeReader(CHROME_FRONT, accessibility)
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) is None


def test_front_url_matches_the_spanish_address_bar_name_with_fold() -> None:
    reader = _reader(URL, title="Barra de direcciones y búsqueda")
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) == URL


def test_front_url_accepts_a_combo_box_titled_search_or_enter_address() -> None:
    reader = _reader(URL, title="Search or enter address", role="AXComboBox")
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) == URL


def test_front_url_uses_the_description_when_the_title_is_empty() -> None:
    reader = _reader(URL, title="", description="Search or enter address")
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) == URL


@pytest.mark.parametrize(("value", "expected"), [
    ("https://example.com/a", "https://example.com/a"),
    ("http://example.com:8080/path?q=1", "http://example.com:8080/path?q=1"),
    ("ftp://example.com/a", None),
    ("example.com", None),
    ("https://example.com/a b", None),
    ("https://example.com/\x07", None),
    ("http://example.com:0/a", None),
])
def test_front_url_validates_the_address_bar_value(value: str, expected: str | None) -> None:
    reader = _reader(value)
    browser = WindowsBrowser(bundle_ids=("chrome.exe",))

    assert browser.front_url(reader) == expected
