from __future__ import annotations

import os
from typing import Any

NAMES = ("accessibility", "input_monitoring", "microphone", "screen_recording")
SETTINGS_URIS = {
    "microphone": "ms-settings:privacy-microphone",
    "screen_recording": "ms-settings:privacy-capture",
    "accessibility": "",
    "input_monitoring": "",
}
MICROPHONE_SETTINGS_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
)

_HKEY_CURRENT_USER = 0x80000001
_KEY_READ = 0x20019
_REG_SZ = 1
_VALUE_NAME = "Value"


def _state(answer: object) -> bool | None:
    if answer is None:
        return None

    return bool(answer)


def _query_registry_string(ctypes: Any, library: Any, key: Any) -> str | None:
    value_type = ctypes.c_uint32()
    size = ctypes.c_uint32(512)
    buffer = ctypes.create_unicode_buffer(size.value)
    status = library.RegQueryValueExW(
        key,
        _VALUE_NAME,
        None,
        ctypes.byref(value_type),
        ctypes.cast(buffer, ctypes.c_void_p),
        ctypes.byref(size),
    )
    if status != 0 or value_type.value != _REG_SZ:
        return None

    return buffer.value


class WindowsPermissionApi:
    def __init__(self) -> None:
        self._advapi32: Any = None

    def _library(self) -> Any:
        if self._advapi32 is not None:
            return self._advapi32

        import ctypes

        library = ctypes.WinDLL("advapi32", use_last_error=True)
        library.RegOpenKeyExW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        library.RegOpenKeyExW.restype = ctypes.c_int32
        library.RegQueryValueExW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        library.RegQueryValueExW.restype = ctypes.c_int32
        library.RegCloseKey.argtypes = [ctypes.c_void_p]
        library.RegCloseKey.restype = ctypes.c_int32
        self._advapi32 = library

        return library

    def microphone_status(self) -> bool | None:
        """Whether the current user allows the microphone, or None when Windows cannot say."""
        try:
            import ctypes

            library = self._library()
            value = self._read_value(ctypes, library)
        except Exception:  # noqa: BLE001  an unreadable registry is unknown
            return None

        if value == "Allow":
            return True
        if value == "Deny":
            return False

        return None

    def open_settings(self, uri: str) -> bool:
        """Open a Windows settings URI; False when it is empty or the shell refuses."""
        if not isinstance(uri, str) or not uri:
            return False

        try:
            os.startfile(uri)
        except Exception:  # noqa: BLE001  a shell failure is False
            return False

        return True

    def _read_value(self, ctypes: Any, library: Any) -> str | None:
        key = ctypes.c_void_p()
        handle = ctypes.c_void_p(_HKEY_CURRENT_USER)
        status = library.RegOpenKeyExW(handle, MICROPHONE_SETTINGS_KEY, 0, _KEY_READ, ctypes.byref(key))
        if status != 0:
            return None

        try:
            return _query_registry_string(ctypes, library, key)
        finally:
            library.RegCloseKey(key)


class WindowsPermissions:
    def __init__(self, api: WindowsPermissionApi | None = None) -> None:
        self._api = api

    def _resolve_api(self) -> WindowsPermissionApi:
        if self._api is None:
            self._api = WindowsPermissionApi()

        return self._api

    def status(self, checks: dict | None = None) -> dict[str, bool | None]:
        """Report every permission: fixed Windows capabilities and the microphone state."""
        state: dict[str, bool | None] = {}

        for name in NAMES:
            state[name] = self._check_permission(name, checks)

        return state

    def request(self, name: str, askers: dict | None = None) -> None:
        """Open the Windows settings page for `name`; do nothing when it has none."""
        uri = SETTINGS_URIS.get(name)
        if not uri:
            return

        try:
            self._resolve_api().open_settings(uri)
        except Exception:  # noqa: BLE001  opening settings must never break the menu
            return

    def settings_url(self, name: str) -> str:
        """The Windows settings URI for `name`, or an empty string."""
        return SETTINGS_URIS.get(name, "")

    def _check_permission(self, name: str, checks: dict | None) -> bool | None:
        try:
            check = checks.get(name) if isinstance(checks, dict) else None
            if callable(check):
                return _state(check())
            if name == "microphone":
                return _state(self._resolve_api().microphone_status())

            return True
        except Exception:  # noqa: BLE001  a permission that cannot be read is unknown
            return None
