from __future__ import annotations

import pytest

from runtime import apps, context, host, keys
from runtime.host import appcatalog
from runtime.host.windows.keys import KeyError_ as WindowsKeyError
from runtime.keycombos import key_error_class
from runtime.scroll import Scroller, _QuartzEvents

NOTEPAD_PATH = "C:\\Windows\\System32\\notepad.exe"
CHROME_PATH = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
FRONT_URL = "https://example.com/article"


class FakeInput:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.pointer = (12.0, 34.0)
        self.height = 900.0

    def press(self, combo: str, should_stop: object = None) -> bool:
        self.calls.append(("press", combo, should_stop))
        return should_stop is None or not should_stop()

    def type_text(self, text: str, should_stop: object = None) -> bool:
        self.calls.append(("type_text", text, should_stop))
        return True

    def click(self, x: float, y: float, count: int = 1, should_stop: object = None,
              button: str = "left", settle_s: float = 0.04) -> bool:
        self.calls.append(("click", x, y, count, should_stop, button, settle_s))
        return True

    def glide_to(self, x: float, y: float, ms: int = 180, should_stop: object = None) -> bool:
        self.calls.append(("glide_to", x, y, ms, should_stop))
        return True

    def drag(self, x1: float, y1: float, x2: float, y2: float, ms: int = 350,
             should_stop: object = None) -> bool:
        self.calls.append(("drag", x1, y1, x2, y2, ms, should_stop))
        return True

    def wheel(self, dy: float, should_stop: object = None) -> None:
        self.calls.append(("wheel", dy))

    def pointer_position(self) -> tuple[float, float]:
        self.calls.append(("pointer_position",))
        return self.pointer

    def release_modifiers(self) -> None:
        self.calls.append(("release_modifiers",))

    def move_pointer(self, x: float, y: float) -> None:
        self.calls.append(("move_pointer", x, y))

    def screen_height(self) -> float:
        self.calls.append(("screen_height",))
        return self.height


class FakeApps:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def index(self) -> dict[str, str]:
        self.calls.append(("index",))
        return {"notepad": NOTEPAD_PATH}

    def is_browser(self, path: str) -> bool:
        self.calls.append(("is_browser", path))
        return path == CHROME_PATH

    def default_for_path(self, path: str) -> str | None:
        self.calls.append(("default_for_path", path))
        return NOTEPAD_PATH


class FakeBrowser:
    def __init__(self) -> None:
        self.calls: list[object] = []

    def front_url(self, reader: object) -> str | None:
        self.calls.append(reader)
        return FRONT_URL


class FakeHost:
    def __init__(self) -> None:
        self.input = FakeInput()
        self.apps = FakeApps()
        self.browser = FakeBrowser()


class NonBrowserReader:
    def front(self) -> None:
        return None


@pytest.fixture
def fake_host() -> FakeHost:
    fake = FakeHost()
    host.set_host(fake)
    try:
        yield fake
    finally:
        host.set_host(None)


@pytest.fixture
def without_catalog() -> None:
    previous = appcatalog.use(None)
    try:
        yield
    finally:
        appcatalog.use(previous)


def test_press_and_type_text_delegate_to_the_windows_host_input(fake_host: FakeHost) -> None:
    stop = lambda: False

    assert keys.press("ctrl+l", should_stop=stop, platform="win32") is True
    assert keys.type_text("hola", should_stop=stop, platform="win32") is True

    assert fake_host.input.calls == [
        ("press", "ctrl+l", stop),
        ("type_text", "hola", stop),
    ]


def test_a_windows_press_reports_the_cancellation_seen_by_the_adapter(fake_host: FakeHost) -> None:
    checks = iter([False, True])
    stop = lambda: next(checks)

    assert keys.press("ctrl+l", should_stop=stop, platform="win32") is False
    assert fake_host.input.calls == [("press", "ctrl+l", stop)]


def test_windows_press_for_a_pid_never_uses_global_input(fake_host: FakeHost) -> None:
    assert keys.press("ctrl+l", pid=41, platform="win32") is False
    assert fake_host.input.calls == []


def test_windows_type_text_for_a_pid_never_uses_global_input(fake_host: FakeHost) -> None:
    assert keys.type_text("hola", pid=41, platform="win32") is False
    assert fake_host.input.calls == []


def test_pointer_and_key_release_functions_delegate_to_windows_input(fake_host: FakeHost) -> None:
    stop = lambda: False

    assert keys.click(10.0, 20.0, count=2, should_stop=stop, button="right",
                      settle_s=0.0, platform="win32") is True
    assert keys.glide_to(50.0, 60.0, ms=80, should_stop=stop, platform="win32") is True
    assert keys.drag(1.0, 2.0, 3.0, 4.0, ms=120, should_stop=stop, platform="win32") is True
    assert keys.pointer_position(platform="win32") == (12.0, 34.0)
    keys.release_modifiers(platform="win32")
    keys.move_pointer(7.0, 8.0, platform="win32")

    assert fake_host.input.calls == [
        ("click", 10.0, 20.0, 2, stop, "right", 0.0),
        ("glide_to", 50.0, 60.0, 80, stop),
        ("drag", 1.0, 2.0, 3.0, 4.0, 120, stop),
        ("pointer_position",),
        ("release_modifiers",),
        ("move_pointer", 7.0, 8.0),
    ]


def test_windows_keys_use_simple_platform_values(fake_host: FakeHost) -> None:
    assert keys.decimal_separator("win32") == "."
    assert keys.date_order("win32") == ""
    assert keys.pointer_idle_seconds("win32") == 0.0
    assert keys.is_hardware_app("win32") is False
    assert keys.is_ours(object(), "win32") is False
    assert keys.release_owned("win32") == 0
    assert keys.warm("win32") is None
    assert keys.media("playpause", "win32") is None
    assert fake_host.input.calls == []


def test_key_error_class_is_the_windows_class_on_win32() -> None:
    assert key_error_class("win32") is WindowsKeyError
    assert key_error_class("darwin") is not WindowsKeyError


def test_scroll_delegates_wheel_and_screen_height_to_windows_input(fake_host: FakeHost) -> None:
    events = Scroller(platform="win32").events

    events.wheel(-400.0)
    height = events.screen_height()

    assert height == 900.0
    assert fake_host.input.calls == [("wheel", -400.0), ("screen_height",)]


def test_a_windows_page_reads_the_height_and_turns_the_wheel_in_steps(fake_host: FakeHost) -> None:
    scroller = Scroller(platform="win32")

    assert scroller.page("down") is True

    calls = fake_host.input.calls
    assert calls[0] == ("screen_height",)
    wheels = [call[1] for call in calls[1:]]
    assert sum(wheels) == -405.0
    assert all(abs(dy) <= 400 for dy in wheels)


def test_apps_delegate_index_browser_and_default_app_on_win32(
    fake_host: FakeHost, without_catalog: None,
) -> None:
    assert apps.index(platform="win32") == {"notepad": NOTEPAD_PATH}
    assert apps.is_browser(CHROME_PATH, platform="win32") is True
    assert apps.default_for_path("todo.txt", platform="win32") == NOTEPAD_PATH

    assert fake_host.apps.calls == [
        ("index",),
        ("is_browser", CHROME_PATH),
        ("default_for_path", "todo.txt"),
    ]


def test_context_delegates_front_url_on_win32(fake_host: FakeHost) -> None:
    reader = NonBrowserReader()

    assert context.front_url(reader, platform="win32") == FRONT_URL
    assert fake_host.browser.calls == [reader]


def test_darwin_does_not_touch_the_fake_host(fake_host: FakeHost, without_catalog: None) -> None:
    assert isinstance(Scroller(platform="darwin").events, _QuartzEvents)
    assert context.front_url(NonBrowserReader(), platform="darwin") is None
    assert apps.is_browser(CHROME_PATH, platform="darwin") is False
    with pytest.raises(keys.KeyError_):
        keys.press("nosuchkey", platform="darwin")
    assert keys.click(0.0, 0.0, should_stop=lambda: True, platform="darwin") is False
    assert keys.drag(0.0, 0.0, 1.0, 1.0, should_stop=lambda: True, platform="darwin") is False
    assert keys.type_text("", platform="darwin") is True
    assert isinstance(keys.decimal_separator("darwin"), str)
    assert isinstance(keys.date_order("darwin"), str)

    assert fake_host.input.calls == []
    assert fake_host.apps.calls == []
    assert fake_host.browser.calls == []
