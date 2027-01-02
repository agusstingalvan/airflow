from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest

from runtime import guards, host
from runtime.host.windows.geometry import Desktop, Monitor
from runtime.host.windows.guards import (
    ESCAPE_VIRTUAL_KEY,
    WindowsEscapeWatcher,
    WindowsTakeoverWatcher,
)
from runtime.host.windows.hooks import HookEvent
from runtime.stop import GuardStop


class FakeHooks:
    def __init__(self, succeeds: bool = True) -> None:
        self.succeeds = succeeds
        self.started = 0
        self.on_event = None

    def start(self, on_event, timeout: float = 2.0) -> bool:
        self.started += 1
        self.on_event = on_event
        return self.succeeds

    def stop(self) -> None:
        return None

    def push(self, *events: HookEvent) -> None:
        assert self.on_event is not None
        for event in events:
            self.on_event(event)


def _desktop() -> Desktop:
    rect = (0.0, 0.0, 2000.0, 2000.0)
    return Desktop(monitors=(Monitor(rect=rect, work=rect, scale=1.0, primary=True),), virtual=rect, scale=1.0)


class FakeGuards:
    def __init__(
        self,
        escape_hooks: FakeHooks | None = None,
        takeover_hooks: FakeHooks | None = None,
    ) -> None:
        self.escape_hooks = escape_hooks or FakeHooks()
        self.takeover_hooks = takeover_hooks or FakeHooks()
        self.releases = 0

    def _release(self) -> None:
        self.releases += 1

    def escape_watcher(self, stop, window_s: float = 0.45, on_stop=None) -> WindowsEscapeWatcher:
        return WindowsEscapeWatcher(stop, window_s, on_stop, hooks=self.escape_hooks, release=self._release)

    def takeover_watcher(self, stop, on_takeover=None) -> WindowsTakeoverWatcher:
        return WindowsTakeoverWatcher(
            stop,
            on_takeover,
            hooks=self.takeover_hooks,
            release=self._release,
            desktop=_desktop(),
        )


@pytest.fixture(autouse=True)
def restore_host() -> Iterator[None]:
    host.set_host(None)
    yield
    host.set_host(None)


def test_guards_install_builds_both_watchers_from_the_windows_host_guards() -> None:
    fake = FakeGuards()
    host.set_host(SimpleNamespace(guards=fake))

    installed = guards.install()

    assert installed.is_healthy
    assert isinstance(installed.stop, GuardStop)
    assert guards.require_healthy(installed) is installed
    assert fake.escape_hooks.started == 1
    assert fake.takeover_hooks.started == 1


def test_guards_escape_watcher_stops_on_double_escape_with_fake_hooks() -> None:
    fake = FakeGuards()
    host.set_host(SimpleNamespace(guards=fake))
    stopped: list[str] = []

    installed = guards.install(on_stop=lambda: stopped.append("stop"))
    fake.escape_hooks.push(HookEvent("key_down", ESCAPE_VIRTUAL_KEY, False, 0, 0))
    assert not installed.stop.is_set()
    fake.escape_hooks.push(HookEvent("key_down", ESCAPE_VIRTUAL_KEY, False, 0, 0))

    assert installed.stop.is_set()
    assert stopped == ["stop"]
    assert fake.releases == 1


def test_guards_takeover_watcher_reacts_only_while_armed_by_acting() -> None:
    fake = FakeGuards()
    host.set_host(SimpleNamespace(guards=fake))

    installed = guards.install()
    takeover = installed.takeover
    assert takeover is not None
    fake.takeover_hooks.push(HookEvent("key_down", 0x41, False, 0, 0))
    assert not installed.stop.is_set()

    with takeover.acting():
        fake.takeover_hooks.push(HookEvent("key_down", 0x41, False, 0, 0))

    assert installed.stop.is_set()
    assert fake.releases == 1


def test_guards_install_reports_a_failed_watcher_and_refuses_execution() -> None:
    host.set_host(SimpleNamespace(guards=FakeGuards(escape_hooks=FakeHooks(succeeds=False))))
    failed_escape = guards.install()
    assert not failed_escape.is_healthy
    assert failed_escape.takeover is None
    assert failed_escape.warnings == ["the double-Escape stop key could not be installed"]
    with pytest.raises(PermissionError):
        guards.require_healthy(failed_escape)

    host.set_host(SimpleNamespace(guards=FakeGuards(takeover_hooks=FakeHooks(succeeds=False))))
    failed_takeover = guards.install()
    assert not failed_takeover.is_healthy
    assert failed_takeover.warnings == ["the stop-on-user-input watcher could not be installed"]
    with pytest.raises(PermissionError):
        guards.require_healthy(failed_takeover)
