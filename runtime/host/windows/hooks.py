from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable
from dataclasses import dataclass

WM_KEYDOWN = 0x100
WM_KEYUP = 0x101
WM_SYSKEYDOWN = 0x104
WM_SYSKEYUP = 0x105
WM_MOUSEMOVE = 0x200
WM_LBUTTONDOWN = 0x201
WM_RBUTTONDOWN = 0x204
WM_MBUTTONDOWN = 0x207
WM_LBUTTONUP = 0x202
WM_RBUTTONUP = 0x205
WM_MBUTTONUP = 0x208
WM_MOUSEWHEEL = 0x20A
WM_MOUSEHWHEEL = 0x20E
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_QUIT = 0x12

_KEY_DOWN_MESSAGES = frozenset({WM_KEYDOWN, WM_SYSKEYDOWN})
_KEY_UP_MESSAGES = frozenset({WM_KEYUP, WM_SYSKEYUP})
_MOUSE_DOWN_MESSAGES = frozenset({WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN})
_MOUSE_UP_MESSAGES = frozenset({WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP})
_WHEEL_MESSAGES = frozenset({WM_MOUSEWHEEL, WM_MOUSEHWHEEL})

_LRESULT = ctypes.c_ssize_t
_LPARAM = ctypes.c_ssize_t
_WPARAM = ctypes.c_size_t
_HHOOK = ctypes.c_void_p


@dataclass(frozen=True)
class HookEvent:
    kind: str
    virtual_key: int
    injected: bool
    x: int
    y: int


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _KeyboardHookData(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.c_uint32),
        ("scanCode", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MouseHookData(ctypes.Structure):
    _fields_ = [
        ("pt", _Point),
        ("mouseData", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _Message(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint32),
        ("wParam", _WPARAM),
        ("lParam", _LPARAM),
        ("time", ctypes.c_uint32),
        ("pt", _Point),
    ]


def classify_keyboard(message: int, virtual_key: int, flags: int) -> HookEvent | None:
    """Classify one low-level keyboard message into a hook event."""
    if message in _KEY_DOWN_MESSAGES:
        kind = "key_down"
    elif message in _KEY_UP_MESSAGES:
        kind = "key_up"
    else:
        return None

    return HookEvent(kind, virtual_key, bool(flags & LLKHF_INJECTED), 0, 0)


def classify_mouse(message: int, x: int, y: int, mouse_data: int, flags: int) -> HookEvent | None:
    """Classify one low-level mouse message into a hook event."""
    if message in _MOUSE_DOWN_MESSAGES:
        kind = "mouse_down"
    elif message in _MOUSE_UP_MESSAGES:
        kind = "mouse_up"
    elif message in _WHEEL_MESSAGES:
        kind = "wheel"
    elif message == WM_MOUSEMOVE:
        kind = "move"
    else:
        return None

    return HookEvent(kind, 0, bool(flags & LLMHF_INJECTED), x, y)


class WindowsHooks:
    def __init__(self) -> None:
        self.installed = False
        self.thread_id: int | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._on_event: Callable[[HookEvent], None] | None = None
        self._user32: object | None = None
        self._keyboard_callback: object | None = None
        self._mouse_callback: object | None = None

    @property
    def is_running(self) -> bool:
        """Whether the hook thread is alive."""
        return self._thread is not None and self._thread.is_alive()

    def start(self, on_event: Callable[[HookEvent], None], timeout: float = 2.0) -> bool:
        """Install the low-level hooks on a daemon thread and wait until they are ready."""
        if self.is_running:
            return self.installed

        self._on_event = on_event
        self.installed = False
        self.thread_id = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="windows-hooks", daemon=True)
        self._thread.start()

        if not self._ready.wait(timeout):
            return False

        return self.installed

    def stop(self, timeout: float = 1.0) -> bool:
        """Ask the hook thread to quit and wait for it to finish."""
        thread = self._thread

        if thread is None:
            return True

        if thread.is_alive() and self._user32 is not None and self.thread_id is not None:
            self._user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)

        thread.join(timeout)

        return not thread.is_alive()

    def _run(self) -> None:
        user32: object | None = None
        kernel32: object | None = None
        keyboard_hook: int | None = None
        mouse_hook: int | None = None

        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._user32 = user32
            keyboard_hook, mouse_hook = self._install(user32, kernel32)

            if not keyboard_hook or not mouse_hook:
                return

            self.thread_id = int(kernel32.GetCurrentThreadId())
            self.installed = True
            self._ready.set()
            self._pump(user32)
        except (OSError, AttributeError):
            self.installed = False
        finally:
            if user32 is not None:
                self._unhook(user32, keyboard_hook, mouse_hook)

            self._user32 = None
            self._keyboard_callback = None
            self._mouse_callback = None
            self.thread_id = None
            self.installed = False
            self._ready.set()

    def _declare_prototypes(self, user32: object, kernel32: object, procedure_type: object) -> None:
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, procedure_type, ctypes.c_void_p, ctypes.c_uint32]
        user32.SetWindowsHookExW.restype = _HHOOK
        user32.CallNextHookEx.argtypes = [_HHOOK, ctypes.c_int, _WPARAM, _LPARAM]
        user32.CallNextHookEx.restype = _LRESULT
        user32.UnhookWindowsHookEx.argtypes = [_HHOOK]
        user32.UnhookWindowsHookEx.restype = ctypes.c_int
        user32.GetMessageW.argtypes = [ctypes.POINTER(_Message), ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
        user32.GetMessageW.restype = ctypes.c_int
        user32.PostThreadMessageW.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _WPARAM, _LPARAM]
        user32.PostThreadMessageW.restype = ctypes.c_int
        kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = ctypes.c_uint32

    def _install(self, user32: object, kernel32: object) -> tuple[int | None, int | None]:
        procedure_type = ctypes.WINFUNCTYPE(_LRESULT, ctypes.c_int, _WPARAM, _LPARAM)
        self._declare_prototypes(user32, kernel32, procedure_type)
        self._keyboard_callback = procedure_type(self._on_keyboard)
        self._mouse_callback = procedure_type(self._on_mouse)
        module = kernel32.GetModuleHandleW(None)
        keyboard_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._keyboard_callback, module, 0)
        mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_callback, module, 0)

        return keyboard_hook, mouse_hook

    def _pump(self, user32: object) -> None:
        message = _Message()

        while True:
            result = user32.GetMessageW(ctypes.byref(message), None, 0, 0)

            if result == 0 or result == -1 or message.message == WM_QUIT:
                return

    def _unhook(self, user32: object, keyboard_hook: int | None, mouse_hook: int | None) -> None:
        if keyboard_hook:
            user32.UnhookWindowsHookEx(keyboard_hook)

        if mouse_hook:
            user32.UnhookWindowsHookEx(mouse_hook)

    def _on_keyboard(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            if n_code >= 0:
                data = ctypes.cast(l_param, ctypes.POINTER(_KeyboardHookData)).contents
                event = classify_keyboard(w_param, int(data.vkCode), int(data.flags))

                if event is not None and self._on_event is not None:
                    self._on_event(event)
        except Exception:  # noqa: BLE001  an exception must not escape a Win32 hook callback
            pass

        return self._next_hook(n_code, w_param, l_param)

    def _on_mouse(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            if n_code >= 0:
                data = ctypes.cast(l_param, ctypes.POINTER(_MouseHookData)).contents
                event = classify_mouse(
                    w_param, int(data.pt.x), int(data.pt.y), int(data.mouseData), int(data.flags)
                )

                if event is not None and self._on_event is not None:
                    self._on_event(event)
        except Exception:  # noqa: BLE001  an exception must not escape a Win32 hook callback
            pass

        return self._next_hook(n_code, w_param, l_param)

    def _next_hook(self, n_code: int, w_param: int, l_param: int) -> int:
        if self._user32 is None:
            return 0

        return int(self._user32.CallNextHookEx(None, n_code, w_param, l_param))
