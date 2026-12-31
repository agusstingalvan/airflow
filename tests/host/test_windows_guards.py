from __future__ import annotations

import time
from collections.abc import Callable

import pytest

from runtime.host import platformdata
from runtime.host.windows.geometry import Desktop, Monitor
from runtime.host.windows.guards import (
    ESCAPE_VIRTUAL_KEY,
    WindowsEscapeWatcher,
    WindowsGuards,
    WindowsHoldKey,
    WindowsTakeoverWatcher,
)
from runtime.host.windows.hooks import HookEvent
from runtime.stop import GuardStop
from runtime.stopflag import StopFlag

KEYS: dict[str, object] = {"space": {"vk": 32}, "f5": {"vk": 116}}
class FakeHooks:
    def __init__(self, succeeds: bool = True) -> None:
        self.succeeds, self.on_event, self.starts, self.stop_calls = succeeds, None, 0, 0
    def start(self, on_event: Callable[[HookEvent], None], timeout: float = 2.0) -> bool:
        self.starts += 1
        self.on_event = on_event
        return self.succeeds
    def stop(self) -> None:
        self.stop_calls += 1
    def push(self, *events: HookEvent) -> None:
        assert self.on_event is not None
        for event in events:
            self.on_event(event)
class Recorder:
    def __init__(self) -> None:
        self.count = 0
    def __call__(self) -> None:
        self.count += 1
class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
    def __call__(self) -> float:
        return self.now
class FakeTransport:
    def __init__(self, answers: dict[str, object] | None = None) -> None:
        self.answers, self.calls = answers or {}, []
    def call(self, operation: str, payload: dict[str, object]) -> object:
        self.calls.append((operation, payload))
        answer = self.answers.get(operation)
        if isinstance(answer, Exception):
            raise answer
        return answer
def _desktop(scale: float = 1.0) -> Desktop:
    monitor = Monitor((0.0, 0.0, 2000.0, 2000.0), (0.0, 0.0, 2000.0, 2000.0), scale, True)
    return Desktop((monitor,), (0.0, 0.0, 2000.0, 2000.0), scale)
def _takeover(stop: StopFlag, hooks: FakeHooks | None = None, release: Recorder | None = None,
              clock: Callable[[], float] = time.monotonic, desktop: Desktop | None = None,
              on_takeover: Callable[[str], None] | None = None) -> WindowsTakeoverWatcher:
    return WindowsTakeoverWatcher(stop, on_takeover, clock=clock, hooks=hooks or FakeHooks(),
                                  release=release if release is not None else Recorder(),
                                  desktop=desktop or _desktop())
def _hold(name: str = "space", on_down: Callable[[], None] | None = None,
          on_up: Callable[[], None] | None = None, hooks: FakeHooks | None = None,
          keys: dict[str, object] | None = None) -> WindowsHoldKey:
    return WindowsHoldKey(name, on_down, on_up, hooks=hooks, keys=KEYS if keys is None else keys)
def _secure_answers(**changes: object) -> dict[str, object]:
    answers: dict[str, object] = {
        "screen.front": {"pid": 10, "bundle_id": "editor.exe"},
        "screen.app_element": 5,
        "screen.attr_raw": 7,
        "screen.attrs": {"AXSubrole": ""},
    }
    answers.update(changes)
    return answers
def _secure(answers: dict[str, object]) -> bool:
    return WindowsGuards(bridge=FakeTransport(answers), hooks_factory=FakeHooks).secure_input_active()
def test_two_escapes_within_the_window_stop_release_and_notify() -> None:
    stop, releases, stopped = StopFlag(), Recorder(), []
    watcher = WindowsEscapeWatcher(stop, on_stop=lambda: stopped.append(1), hooks=FakeHooks(), release=releases)
    watcher.feed("down", ESCAPE_VIRTUAL_KEY)
    assert not stop.is_set()
    watcher.feed("down", ESCAPE_VIRTUAL_KEY)
    assert stop.is_set() and releases.count == 1 and stopped == [1]
def test_escapes_outside_the_window_do_not_stop() -> None:
    stop, releases = StopFlag(), Recorder()
    watcher = WindowsEscapeWatcher(stop, 0.45, hooks=FakeHooks(), release=releases)
    watcher.feed("down", ESCAPE_VIRTUAL_KEY)
    watcher.last = time.monotonic() - 1.0
    watcher.feed("down", ESCAPE_VIRTUAL_KEY)
    assert not stop.is_set() and releases.count == 0
@pytest.mark.parametrize(("kind", "virtual_key", "injected"),
                         [("down", ESCAPE_VIRTUAL_KEY, True), ("down", 0x41, False), ("up", ESCAPE_VIRTUAL_KEY, False)])
def test_non_stop_keyboard_events_do_not_trigger_the_escape_watcher(
    kind: str, virtual_key: int, injected: bool
) -> None:
    stop, releases = StopFlag(), Recorder()
    watcher = WindowsEscapeWatcher(stop, hooks=FakeHooks(), release=releases)
    watcher.feed(kind, virtual_key, injected)
    watcher.feed(kind, virtual_key, injected)
    assert not stop.is_set() and releases.count == 0
def test_escape_watcher_start_health_stop_and_hook_routing() -> None:
    stop, passing, failing = StopFlag(), FakeHooks(), FakeHooks(succeeds=False)
    healthy = WindowsEscapeWatcher(stop, hooks=passing, release=Recorder())
    assert healthy.start() is True and healthy.is_healthy is True
    failed = WindowsEscapeWatcher(StopFlag(), hooks=failing, release=Recorder())
    assert failed.start() is False and failed.ok is False and failed.is_healthy is False
    passing.push(HookEvent("key_down", ESCAPE_VIRTUAL_KEY, False, 0, 0),
                 HookEvent("key_down", ESCAPE_VIRTUAL_KEY, False, 0, 0))
    assert stop.is_set()
    healthy.stop()
    assert passing.stop_calls == 1 and healthy.is_healthy is False
def test_escape_tap_loss_marks_unhealthy_and_loses_guard_stop() -> None:
    stop = GuardStop()
    watcher = WindowsEscapeWatcher(stop, hooks=FakeHooks(), release=Recorder())
    assert watcher.start() is True
    watcher.tap_lost()
    assert watcher.is_healthy is False and stop.is_set()
    stop.clear()
    assert stop.is_set()
def test_armed_physical_key_stops_once_and_releases() -> None:
    stop, releases, kinds = StopFlag(), Recorder(), []
    watcher = _takeover(stop, release=releases, on_takeover=kinds.append)
    watcher.arm()
    watcher.feed("key_down", 0x41, False)
    watcher.feed("key_down", 0x42, False)
    assert stop.is_set() and releases.count == 1 and kinds == ["key"]
def test_inactive_watcher_states_ignore_input() -> None:
    stop = StopFlag()
    injected = _takeover(stop)
    injected.arm()
    injected.feed("key_down", 0x41, True)
    disarmed = _takeover(stop)
    disarmed.feed("key_down", 0x41, False)
    paused_stop = StopFlag()
    paused = _takeover(paused_stop)
    paused.arm()
    with paused.paused():
        paused.feed("key_down", 0x41, False)
    ignored_stop = StopFlag()
    ignored = _takeover(ignored_stop)
    ignored.arm()
    ignored.ignore_keycodes.add(163)
    ignored.feed("key_down", 163, False)
    assert not stop.is_set() and not paused_stop.is_set() and not ignored_stop.is_set()
def test_paused_watcher_resumes_after_the_context() -> None:
    stop = StopFlag()
    watcher = _takeover(stop)
    watcher.arm()
    with watcher.paused():
        watcher.feed("key_down", 0x41, False)
    assert not stop.is_set()
    watcher.feed("key_down", 0x41, False)
    assert stop.is_set()
@pytest.mark.parametrize(("kind", "expected"), [("mouse_down", "mouse"), ("wheel", "scroll")])
def test_mouse_and_wheel_start_a_takeover_of_their_kind(kind: str, expected: str) -> None:
    stop, kinds = StopFlag(), []
    watcher = _takeover(stop, on_takeover=kinds.append)
    watcher.arm()
    watcher.feed(kind, 0, False)
    assert stop.is_set() and kinds == [expected]
def test_move_needs_the_baseline_and_enough_distance_in_the_window() -> None:
    stop, kinds, clock = StopFlag(), [], FakeClock()
    watcher = _takeover(stop, clock=clock, on_takeover=kinds.append)
    watcher.arm()
    watcher.feed("move", 0, False, 0, 0)
    watcher.feed("move", 0, False, 15, 0)
    watcher.feed("move", 0, False, 30, 0)
    assert not stop.is_set()
    watcher.feed("move", 0, False, 45, 0)
    assert stop.is_set() and kinds == ["move"]
def test_old_move_events_expire_outside_the_move_window() -> None:
    stop, kinds, clock = StopFlag(), [], FakeClock()
    watcher = _takeover(stop, clock=clock, on_takeover=kinds.append)
    watcher.arm()
    watcher.feed("move", 0, False, 0, 0)
    clock.now = 0.1
    watcher.feed("move", 0, False, 30, 0)
    clock.now = 0.5
    watcher.feed("move", 0, False, 60, 0)
    assert not stop.is_set() and kinds == []
def test_move_distance_uses_desktop_points() -> None:
    stop = StopFlag()
    watcher = _takeover(stop, desktop=_desktop(2.0))
    watcher.arm()
    watcher.feed("move", 0, False, 0, 0)
    watcher.feed("move", 0, False, 80, 0)
    assert not stop.is_set()
    watcher.feed("move", 0, False, 84, 0)
    assert stop.is_set()
def test_acting_arms_the_watcher_and_rearming_allows_a_new_takeover() -> None:
    stop, releases, kinds = StopFlag(), Recorder(), []
    watcher = _takeover(stop, release=releases, on_takeover=kinds.append)
    with watcher.acting():
        watcher.feed("key_down", 0x41, False)
    watcher.arm()
    watcher.feed("key_down", 0x42, False)
    assert releases.count == 2 and kinds == ["key", "key"]
def test_takeover_tap_loss_stops_and_releases_only_when_active() -> None:
    stop, releases = StopFlag(), Recorder()
    watcher = _takeover(stop, release=releases)
    watcher.tap_lost()
    assert stop.is_set() and releases.count == 0 and watcher.is_healthy is False
    active_releases = Recorder()
    active = _takeover(StopFlag(), release=active_releases)
    assert active.start() is True
    active.tap_lost()
    assert active.is_healthy is False and active_releases.count == 1
def test_hold_key_tracks_press_events_and_callbacks() -> None:
    calls = []
    key = _hold(on_down=lambda: calls.append("down"), on_up=lambda: calls.append("up"))
    key.handle("down", 32)
    press = key.current_press
    assert key.held is True and calls == ["down"] and press is not None
    key.handle("up", 32)
    assert key.held is False and calls == ["down", "up"] and key.current_press is press
def test_hold_key_chord_start_and_stop_via_hooks() -> None:
    hooks, calls = FakeHooks(), []
    key = _hold(on_down=lambda: calls.append("down"), on_up=lambda: calls.append("up"), hooks=hooks)
    assert key.start() is True and key.ok is True
    hooks.push(HookEvent("key_down", 32, False, 0, 0))
    press = key.current_press
    hooks.push(HookEvent("key_down", 65, False, 0, 0))
    assert key.held is True and key.chord is True and press is not None and press.cancelled is True
    key.stop()
    assert key.held is False and key.ok is False and hooks.stop_calls == 1 and calls == ["down", "up"]
def test_chord_clears_after_release_and_a_new_press() -> None:
    key = _hold()
    key.handle("down", 32)
    key.handle("down", 65)
    key.handle("up", 32)
    key.handle("down", 32)
    assert key.chord is False and key.held is True and key.current_press is not None
    assert key.current_press.cancelled is False
def test_injected_events_are_ignored_by_the_hold_key() -> None:
    calls = []
    key = _hold(on_down=lambda: calls.append("down"), on_up=lambda: calls.append("up"))
    key.handle("down", 32, 0, True)
    key.handle("up", 32, 0, True)
    assert key.held is False and key.current_press is None and calls == []
def test_hold_key_reads_the_win32_activation_overlay() -> None:
    overlay = platformdata.read_overlay("activation", "win32")["keys"]
    right, f5 = WindowsHoldKey("right_control"), WindowsHoldKey("f5")
    assert (right.keycode, right.modifier, f5.keycode) == (163, False, 116)
    unknown = WindowsHoldKey("not_a_key_name")
    first = next(iter(overlay))
    assert unknown.name == first and unknown.keycode == overlay[first]["vk"]
def test_empty_key_table_fails_closed() -> None:
    hooks, calls = FakeHooks(), []
    key = WindowsHoldKey("right_control", on_down=lambda: calls.append("down"), hooks=hooks, keys={})
    assert key.keycode == 0 and key.start() is False and hooks.starts == 0
    key.handle("down", 0)
    key.handle("down", 163)
    assert key.held is False and key.current_press is None and calls == []
def test_hold_key_on_lost_fails_closed_and_cancels_press() -> None:
    calls = []
    key = _hold(on_down=lambda: calls.append("down"), on_up=lambda: calls.append("up"))
    key.handle("down", 32)
    press = key.current_press
    key.on_lost()
    assert key.lost is True and key.ok is False and key.held is False and press is not None
    assert press.cancelled is True and calls == ["down", "up"]
    key.handle("down", 32)
    assert key.held is False
@pytest.mark.parametrize("answers", [
    _secure_answers(**{"screen.front": None}),
    _secure_answers(**{"screen.front": {"pid": 1, "bundle_id": "Consent.exe"}}),
    _secure_answers(**{"screen.app_element": None}),
    _secure_answers(**{"screen.attr_raw": None}),
    _secure_answers(**{"screen.attrs": {"AXSubrole": "IsPassword"}}),
    _secure_answers(**{"screen.attrs": {"AXSubrole": None}}),
    _secure_answers(**{"screen.front": RuntimeError("bridge failed")}),
])
def test_secure_input_fails_closed_when_the_field_is_unknown(answers: dict[str, object]) -> None:
    assert _secure(answers) is True
def test_secure_input_is_false_only_for_a_read_non_secure_focused_element() -> None:
    assert _secure(_secure_answers()) is False
def test_windows_guards_builds_watchers_from_factory_hooks_and_releases() -> None:
    created: list[FakeHooks] = []
    def factory() -> FakeHooks:
        hooks = FakeHooks()
        created.append(hooks)
        return hooks
    transport = FakeTransport({"input.release": None})
    guards = WindowsGuards(bridge=transport, hooks_factory=factory)
    stop = StopFlag()
    escape = guards.escape_watcher(stop)
    takeover = guards.takeover_watcher(stop)
    key = guards.hold_key("right_control")
    assert isinstance(escape, WindowsEscapeWatcher) and isinstance(takeover, WindowsTakeoverWatcher)
    assert isinstance(key, WindowsHoldKey) and key.keycode == 163 and key.modifier is False
    assert escape.start() is True and takeover.start() is True and key.start() is True
    assert [hooks.starts for hooks in created] == [1, 1, 1]
    escape.feed("down", ESCAPE_VIRTUAL_KEY)
    escape.feed("down", ESCAPE_VIRTUAL_KEY)
    assert transport.calls == [("input.release", {})]
