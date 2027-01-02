from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from runtime import clipboard, host, permissions, secrets, secure


class BrokenHost:
    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"host.{name} should not be touched")


class FakePermissions:
    def __init__(self, raises: bool = False) -> None:
        self.raises = raises
        self.calls: list[tuple[object, ...]] = []
        self.state = {
            "accessibility": True,
            "input_monitoring": True,
            "microphone": False,
            "screen_recording": True,
        }

    def status(self, checks: dict | None = None) -> dict[str, bool | None]:
        self.calls.append(("status", checks))
        if self.raises:
            raise RuntimeError("boom")
        return self.state

    def request(self, name: str, askers: dict | None = None) -> None:
        self.calls.append(("request", name, askers))
        if self.raises:
            raise RuntimeError("boom")

    def settings_url(self, name: str) -> str:
        self.calls.append(("settings_url", name))
        if self.raises:
            raise RuntimeError("boom")
        return "ms-settings:privacy-microphone" if name == "microphone" else ""


class FakeSecrets:
    def __init__(self, answers: dict[str, str] | None = None, raises: bool = False) -> None:
        self.answers = answers or {}
        self.raises = raises
        self.calls: list[tuple[object, ...]] = []

    def get(self, name: str, run: object = None, environ: object = None) -> str | None:
        self.calls.append(("get", name, environ))
        if self.raises:
            raise RuntimeError("boom")
        return self.answers.get(name)

    def exists(self, name: str) -> bool:
        self.calls.append(("exists", name))
        if self.raises:
            raise RuntimeError("boom")
        return name in self.answers

    def store(self, name: str, value: str, run: object = None) -> bool:
        self.calls.append(("store", name, value))
        if self.raises:
            raise RuntimeError("boom")
        return True


class FakeClipboard:
    def __init__(self, raises: bool = False) -> None:
        self.raises = raises
        self.calls: list[object] = []

    def get(self) -> str | None:
        self.calls.append("get")
        if self.raises:
            raise RuntimeError("boom")
        return "hola"

    def set(self, text: str) -> bool:
        self.calls.append(("set", text))
        if self.raises:
            raise RuntimeError("boom")
        return True

    def change_count(self) -> int | None:
        self.calls.append("change_count")
        if self.raises:
            raise RuntimeError("boom")
        return 7

    def holds_more_than_text(self) -> bool:
        self.calls.append("holds_more_than_text")
        if self.raises:
            raise RuntimeError("boom")
        return True


class FakeGuardProbe:
    def __init__(self, active: bool = False, raises: bool = False) -> None:
        self.active = active
        self.raises = raises

    def secure_input_active(self) -> bool:
        if self.raises:
            raise RuntimeError("boom")
        return self.active


@pytest.fixture(autouse=True)
def restore_host() -> Iterator[None]:
    host.set_host(None)
    yield
    host.set_host(None)


def test_permissions_delegate_to_the_windows_host_on_win32() -> None:
    fake = FakePermissions()
    host.set_host(SimpleNamespace(permissions=fake))
    checks = {"microphone": lambda: True}
    askers = {"microphone": lambda: None}

    assert permissions.status(checks, platform="win32") == fake.state
    permissions.request("microphone", askers, platform="win32")
    assert permissions.settings_url("microphone", platform="win32") == "ms-settings:privacy-microphone"
    assert fake.calls == [
        ("status", checks),
        ("request", "microphone", askers),
        ("settings_url", "microphone"),
    ]


def test_permissions_fail_closed_when_the_windows_host_fails() -> None:
    host.set_host(SimpleNamespace(permissions=FakePermissions(raises=True)))

    assert permissions.status(platform="win32") == {name: None for name in permissions.NAMES}
    permissions.request("microphone", platform="win32")
    assert permissions.settings_url("microphone", platform="win32") == ""


def test_macos_permissions_keep_their_tables_and_never_touch_the_host() -> None:
    host.set_host(BrokenHost())

    state = permissions.status({"microphone": lambda: True}, platform="darwin")
    assert state["microphone"] is True
    assert permissions.settings_url("microphone", platform="darwin").startswith("x-apple.systempreferences:")
    permissions.request("made_up", {}, platform="darwin")


def test_secrets_delegate_to_the_windows_host_on_win32() -> None:
    fake = FakeSecrets({"OPENROUTER_API_KEY": "stored"})
    host.set_host(SimpleNamespace(secrets=fake))

    assert secrets.get("OPENROUTER_API_KEY", platform="win32") == "stored"
    assert secrets.stored("OPENROUTER_API_KEY", platform="win32") is True
    assert secrets.get("MISSING", platform="win32") is None
    assert secrets.store("MISSING", "value", platform="win32") is True
    assert fake.calls == [
        ("get", "OPENROUTER_API_KEY", None),
        ("exists", "OPENROUTER_API_KEY"),
        ("get", "MISSING", None),
        ("store", "MISSING", "value"),
    ]


def test_stored_on_windows_asks_only_for_existence_and_never_reads_the_secret() -> None:
    calls: list[str] = []

    class MetadataOnlySecrets:
        def exists(self, name: str) -> bool:
            calls.append(name)
            return True

        def get(self, name: str, run: object = None, environ: object = None) -> str | None:
            raise AssertionError("stored must not call get")

        def store(self, name: str, value: str, run: object = None) -> bool:
            raise AssertionError("stored must not call store")

    host.set_host(SimpleNamespace(secrets=MetadataOnlySecrets()))

    assert secrets.stored("OPENROUTER_API_KEY", platform="win32") is True
    assert calls == ["OPENROUTER_API_KEY"]


def test_secrets_fail_closed_when_the_windows_host_fails() -> None:
    host.set_host(SimpleNamespace(secrets=FakeSecrets(raises=True)))

    assert secrets.get("K", platform="win32") is None
    assert secrets.stored("K", platform="win32") is False
    assert secrets.store("K", "v", platform="win32") is False


def test_macos_secrets_keep_the_keychain_and_never_touch_the_host() -> None:
    host.set_host(BrokenHost())
    seen: list[list[str]] = []

    def run(argv: list[str], **kwargs: object) -> SimpleNamespace:
        seen.append(argv)
        return SimpleNamespace(stdout="from-keychain\n", returncode=0)

    assert secrets.get("K", run=run, environ={}, platform="darwin") == "from-keychain"
    assert secrets.store("K", "v", run=run, platform="darwin") is True
    assert all(argv[0] == secrets.SECURITY for argv in seen)


def test_clipboard_without_a_pasteboard_uses_the_windows_host_clipboard() -> None:
    fake = FakeClipboard()
    host.set_host(SimpleNamespace(clipboard=fake))

    assert clipboard.get() == "hola"
    assert clipboard.set("nuevo") is True
    assert clipboard.change_count() == 7
    assert clipboard.holds_more_than_text() is True
    assert fake.calls == ["get", ("set", "nuevo"), "change_count", "holds_more_than_text"]


def test_clipboard_fails_safe_when_the_host_clipboard_raises() -> None:
    host.set_host(SimpleNamespace(clipboard=FakeClipboard(raises=True)))

    assert clipboard.get() == ""
    assert clipboard.set("nuevo") is False
    assert clipboard.change_count() is None
    assert clipboard.holds_more_than_text() is False


def test_secure_input_active_asks_the_windows_host_guards_on_win32() -> None:
    host.set_host(SimpleNamespace(guards=FakeGuardProbe(active=False)))
    assert secure.secure_input_active(platform="win32") is False

    host.set_host(SimpleNamespace(guards=FakeGuardProbe(active=True)))
    assert secure.secure_input_active(platform="win32") is True


def test_secure_input_fails_closed_when_the_windows_host_guards_fail() -> None:
    host.set_host(SimpleNamespace(guards=FakeGuardProbe(raises=True)))

    assert secure.secure_input_active(platform="win32") is True


def test_period_substitution_is_a_no_op_on_win32() -> None:
    calls: list[object] = []

    with secure.period_substitution(run=lambda *args, **kwargs: calls.append(args), platform="win32"):
        calls.append("inside")

    assert calls == ["inside"]


def test_macos_secure_input_keeps_the_carbon_probe_and_skips_the_host() -> None:
    host.set_host(BrokenHost())

    class Lib:
        def IsSecureEventInputEnabled(self) -> int:
            return 0

    assert secure.secure_input_active(lib=Lib(), platform="darwin") is False
