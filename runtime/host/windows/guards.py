from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager

from runtime.holdstate import HoldPress
from runtime.stopflag import StopFlag
from runtime.takeover import MOVE_THRESHOLD_PX, MOVE_WINDOW_S, classify

from .. import platformdata
from .accessibility import WindowsAccessibility
from .bridge import Transport
from .geometry import Desktop
from .hooks import HookEvent, WindowsHooks
from .input import WindowsInput

ESCAPE_VIRTUAL_KEY = 0x1B
SECURE_DESKTOP_PROCESSES = frozenset({
    "consent.exe", "logonui.exe", "lockapp.exe", "credentialui.exe", "wlstore.exe"})
_KINDS = {"key_down": "key", "mouse_down": "mouse", "wheel": "scroll", "move": "move"}
_KEY_KINDS = {"key_down": "down", "key_up": "up"}


class HookHealth:
    def __init__(self) -> None:
        self.is_lost = False


def _set_stop(stop: object) -> None:
    lose_guard = getattr(stop, "lose_guard", None)
    (lose_guard if callable(lose_guard) else getattr(stop, "set"))()


def _virtual_key(entry: object) -> int:
    value = entry.get("vk", 0) if isinstance(entry, Mapping) else entry
    return 0 if isinstance(value, bool) or not isinstance(value, int) else value


class _Hooked:
    def __init__(self, stop: StopFlag | None, hooks: object | None, release: Callable[[], None] | None) -> None:
        self._stop, self._hooks, self._release, self._bridge = stop, hooks, release, None
        self.ok, self.health = False, HookHealth()

    @property
    def is_healthy(self) -> bool:
        """Whether the low-level hooks are installed and not lost."""
        return self.ok and self.health is not None and not self.health.is_lost
    def start(self, timeout: float = 2.0) -> bool:
        """Install the low-level hooks and report whether they started."""
        self._hooks = WindowsHooks() if self._hooks is None else self._hooks
        self.ok = bool(self._hooks.start(self.on_hook, timeout))
        return self.ok
    def stop(self) -> None:
        """Stop the low-level hooks and mark the watcher unhealthy."""
        if self._hooks is not None:
            self._hooks.stop()
        self.ok = False
    def _call_release(self) -> None:
        if self._release is None:
            self._release = WindowsInput(bridge=self._bridge).release_modifiers
        self._release()


class WindowsEscapeWatcher(_Hooked):
    def __init__(self, stop: StopFlag, window_s: float = 0.45, on_stop: Callable[[], None] | None = None,
                 hooks: object | None = None, release: Callable[[], None] | None = None) -> None:
        super().__init__(stop, hooks, release)
        self.window, self.on_stop, self.last = window_s, on_stop, None
    def on_hook(self, event: HookEvent) -> None:
        """Route one keyboard hook event to the double-Escape logic."""
        kind = _KEY_KINDS.get(event.kind)
        if kind is not None:
            self.feed(kind, event.virtual_key, event.injected)
    def feed(self, kind: str, virtual_key: int, injected: bool = False) -> None:
        """Process one keyboard event from the hook or a test."""
        if injected or kind != "down" or virtual_key != ESCAPE_VIRTUAL_KEY:
            return
        now = time.monotonic()
        previous, self.last = self.last, now
        if previous is None or now - previous > self.window:
            return
        self._stop.set()
        self._call_release()
        if self.on_stop is not None:
            self.on_stop()
    def tap_lost(self) -> None:
        """Stop execution when the keyboard hook can no longer be heard."""
        self.ok = False
        _set_stop(self._stop)


class WindowsTakeoverWatcher(_Hooked):
    def __init__(self, stop: StopFlag, on_takeover: Callable[[str], None] | None = None,
                 clock: Callable[[], float] = time.monotonic, hooks: object | None = None,
                 release: Callable[[], None] | None = None, desktop: Desktop | None = None,
                 bridge: Transport | None = None) -> None:
        super().__init__(stop, hooks, release)
        self.on_takeover, self._clock = on_takeover, clock
        self._desktop, self._bridge, self._point_scale, self.ignore_keycodes = desktop, bridge, None, set()
        self._armed, self._paused, self._depth, self._reacted = False, 0, 0, False
        self._lock, self._last, self._moves = threading.RLock(), None, deque()
    def tap_lost(self) -> None:
        """Stop execution and release our inputs when the hooks are lost."""
        was_active, self.ok = self.ok, False
        _set_stop(self._stop)
        if was_active:
            self._call_release()
    def arm(self) -> None:
        """Start reacting to the user's hand."""
        with self._lock:
            if self._depth == 0:
                self._reacted, self._last, self._moves = False, None, deque()
            self._depth += 1
            self._armed = True
    def disarm(self) -> None:
        """Let go of one arming holder."""
        with self._lock:
            self._depth = max(0, self._depth - 1)
            self._armed = self._depth > 0

    @contextmanager
    def acting(self) -> Iterator[WindowsTakeoverWatcher]:
        """Arm the watcher for the block and disarm it on the way out."""
        self.arm()
        try:
            yield self
        finally:
            self.disarm()

    @contextmanager
    def paused(self) -> Iterator[WindowsTakeoverWatcher]:
        """Ignore physical input while keeping the hooks installed."""
        with self._lock:
            self._paused += 1
            self._last, self._moves = None, deque()
        try:
            yield self
        finally:
            with self._lock:
                self._paused = max(0, self._paused - 1)
                self._last, self._moves = None, deque()
    confirming = paused
    def on_hook(self, event: HookEvent) -> None:
        """Route one low-level hook event to the takeover decision."""
        self.feed(event.kind, event.virtual_key, event.injected, event.x, event.y)
    def feed(self, kind: str, virtual_key: int, injected: bool, x: int = 0, y: int = 0) -> None:
        """Process one hook event from the hook or a test."""
        with self._lock:
            if (self._paused or not self._armed or self._reacted
                    or (kind == "key_down" and virtual_key in self.ignore_keycodes)):
                return
            engine_kind = _KINDS.get(kind)
            if engine_kind is None:
                return
            moved = self._moved(x, y) if engine_kind == "move" and not injected else 0.0
            if classify(engine_kind, injected, moved, MOVE_THRESHOLD_PX) != "user":
                return
            self._reacted = True
        self._stop.set()
        self._call_release()
        if self.on_takeover is not None:
            self.on_takeover(engine_kind)
    def _moved(self, x: int, y: int) -> float:
        if self._point_scale is None:
            try:
                desktop = self._desktop or WindowsInput(bridge=self._bridge)._load_desktop()
                self._point_scale = desktop.scale
            except (OSError, ValueError, TypeError):
                self._point_scale = 1.0
        x, y = x / self._point_scale, y / self._point_scale
        last, self._last = self._last, (x, y)
        if last is None:
            return 0.0
        now = self._clock()
        self._moves.append((now, ((x - last[0]) ** 2 + (y - last[1]) ** 2) ** 0.5))
        while self._moves and self._moves[0][0] < now - MOVE_WINDOW_S:
            self._moves.popleft()
        return sum(moved for _, moved in self._moves)


class WindowsHoldKey(_Hooked):
    def __init__(self, name: str, on_down: Callable[[], None] | None = None,
                 on_up: Callable[[], None] | None = None, hooks: object | None = None,
                 keys: Mapping[str, object] | None = None) -> None:
        super().__init__(None, hooks, None)
        table = keys if keys is not None else platformdata.read_overlay("activation", "win32").get("keys") or {}
        entry_name = name if name in table else next(iter(table), name)
        self.name = entry_name
        self.keycode, self.modifier = _virtual_key(table.get(entry_name)), False
        self.on_down, self.on_up, self.held, self.chord, self.ok = on_down, on_up, False, False, False
        self._press, self._lost, self._lock = None, False, threading.RLock()

    @property
    def current_press(self) -> HoldPress | None:
        """The cancellation state of the latest hold, when one has started."""
        return self._press
    @property
    def lost(self) -> bool:
        """Whether the hooks were permanently lost after installation."""
        return self._lost
    def start(self, timeout: float = 2.0) -> bool:
        """Install the low-level hooks and report whether they started."""
        return False if self.keycode == 0 or self._lost else super().start(timeout)
    def stop(self) -> None:
        """Cancel the active press, release the key and stop the hooks."""
        with self._lock:
            callback = self._cancel_press()
        try:
            if callback is not None:
                callback()
        finally:
            super().stop()
    def on_lost(self) -> None:
        """Fail closed when the hooks are lost: cancel the press and ignore later input."""
        with self._lock:
            callback = self._cancel_press()
            self._lost, self.ok = True, False
        if callback is not None:
            callback()
    def on_hook(self, event: HookEvent) -> None:
        """Route one keyboard hook event to the hold-key state machine."""
        kind = _KEY_KINDS.get(event.kind)
        if kind is not None:
            self.handle(kind, event.virtual_key, 0, event.injected)
    def handle(self, kind: str, keycode: int, flags: int = 0, ours: bool = False) -> None:
        """Process one keyboard event from the hook or a test."""
        with self._lock:
            if ours or self._lost or self.keycode == 0:
                return
            callback = self._apply(kind, keycode)
        if callback is not None:
            callback()
    def _apply(self, kind: str, keycode: int) -> Callable[[], None] | None:
        if kind == "down" and keycode != self.keycode:
            if self.held:
                self.chord = True
                if self._press is not None:
                    self._press.cancel()
            return None
        if keycode != self.keycode or kind not in ("down", "up") or ((kind == "down") == self.held):
            return None
        self.held = kind == "down"
        if self.held:
            self.chord, self._press = False, HoldPress()
            return self.on_down
        return self.on_up
    def _cancel_press(self) -> Callable[[], None] | None:
        if self._press is not None:
            self._press.cancel()
        if not self.held:
            return None
        self.held = False
        return self.on_up


class WindowsGuards:
    def __init__(self, bridge: Transport | None = None, hooks_factory: Callable[[], object] | None = None) -> None:
        self._bridge, self._hooks_factory, self._input = bridge, hooks_factory, None
    def _new_hooks(self) -> object:
        return self._hooks_factory() if self._hooks_factory is not None else WindowsHooks()
    def _release(self) -> None:
        self._input = self._input or WindowsInput(bridge=self._bridge)
        self._input.release_modifiers()
    def escape_watcher(self, stop: StopFlag, window_s: float = 0.45,
                       on_stop: Callable[[], None] | None = None) -> WindowsEscapeWatcher:
        """Build the double-Escape stop watcher."""
        return WindowsEscapeWatcher(stop, window_s, on_stop, hooks=self._new_hooks(), release=self._release)
    def takeover_watcher(self, stop: StopFlag,
                         on_takeover: Callable[[str], None] | None = None) -> WindowsTakeoverWatcher:
        """Build the user-takeover watcher."""
        return WindowsTakeoverWatcher(stop, on_takeover, hooks=self._new_hooks(), release=self._release,
                                      bridge=self._bridge)
    def hold_key(self, name: str, on_down: Callable[[], None] | None = None,
                 on_up: Callable[[], None] | None = None) -> WindowsHoldKey:
        """Build the key held to talk."""
        return WindowsHoldKey(name, on_down, on_up, hooks=self._new_hooks())
    def secure_input_active(self) -> bool:
        """Whether a secure field or secure desktop holds the keyboard; True when unknown."""
        try:
            accessibility = WindowsAccessibility(self._bridge)
            front = accessibility.front()
            if front is None or str(front["bundle_id"]).lower() in SECURE_DESKTOP_PROCESSES:
                return True
            app = accessibility.app_element(front["pid"])
            focused = accessibility.attr_raw(app, "AXFocusedUIElement") if app is not None else None
            if focused is None:
                return True
            subrole = accessibility.attrs(focused, ["AXSubrole"]).get("AXSubrole")
            if not isinstance(subrole, str):
                return True
            secure = platformdata.read_overlay("safety", "win32").get("secure_subroles") or ["IsPassword"]
            return subrole in secure
        except Exception:  # noqa: BLE001  an unreadable secure-field probe fails closed
            return True
