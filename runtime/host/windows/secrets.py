from __future__ import annotations

import os
import subprocess
from typing import Any

SERVICE = "airflow"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168


def target_name(name: str) -> str:
    """The Credential Manager target for an Airflow key name."""
    return f"{SERVICE}:{name}"


def _credential_structure(ctypes: Any) -> Any:
    class FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

    class Credential(ctypes.Structure):
        _fields_ = [
            ("Flags", ctypes.c_uint32),
            ("Type", ctypes.c_uint32),
            ("TargetName", ctypes.c_wchar_p),
            ("Comment", ctypes.c_wchar_p),
            ("LastWritten", FileTime),
            ("CredentialBlobSize", ctypes.c_uint32),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", ctypes.c_uint32),
            ("AttributeCount", ctypes.c_uint32),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", ctypes.c_wchar_p),
            ("UserName", ctypes.c_wchar_p),
        ]

    return Credential


def _decode_secret(blob: bytes) -> str | None:
    try:
        text = blob.decode("utf-16-le").rstrip("\x00")
    except UnicodeDecodeError:
        try:
            text = blob.decode("utf-8").rstrip("\x00")
        except UnicodeDecodeError:
            return None

    return text or None


def _build_credential(ctypes: Any, credential_type: Any, target: str, secret: str) -> tuple[Any, Any]:
    blob_bytes = secret.encode("utf-16-le")
    credential = credential_type()
    credential.Flags = 0
    credential.Type = CRED_TYPE_GENERIC
    credential.TargetName = target
    credential.Comment = None
    credential.CredentialBlobSize = len(blob_bytes)
    credential.Persist = CRED_PERSIST_LOCAL_MACHINE
    credential.AttributeCount = 0
    credential.Attributes = None
    credential.TargetAlias = None
    credential.UserName = SERVICE

    if not blob_bytes:
        credential.CredentialBlob = ctypes.POINTER(ctypes.c_ubyte)()
        return credential, None

    blob_buffer = (ctypes.c_ubyte * len(blob_bytes)).from_buffer_copy(blob_bytes)
    credential.CredentialBlob = ctypes.cast(blob_buffer, ctypes.POINTER(ctypes.c_ubyte))

    return credential, blob_buffer


class WindowsCredentialApi:
    def __init__(self) -> None:
        self._advapi32: Any = None
        self._credential_type: Any = None

    def _libraries(self) -> tuple[Any, Any]:
        if self._advapi32 is None or self._credential_type is None:
            import ctypes

            library = ctypes.WinDLL("advapi32", use_last_error=True)
            credential = _credential_structure(ctypes)
            library.CredReadW.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.POINTER(credential)),
            ]
            library.CredReadW.restype = ctypes.c_int
            library.CredWriteW.argtypes = [ctypes.POINTER(credential), ctypes.c_uint32]
            library.CredWriteW.restype = ctypes.c_int
            library.CredEnumerateW.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(credential))),
            ]
            library.CredEnumerateW.restype = ctypes.c_int
            library.CredFree.argtypes = [ctypes.c_void_p]
            library.CredFree.restype = None
            self._advapi32 = library
            self._credential_type = credential

        return self._advapi32, self._credential_type

    def read(self, target: str) -> str | None:
        """The credential stored under `target`, or None when it is missing or unreadable."""
        try:
            import ctypes

            library, credential_type = self._libraries()
            pointer = ctypes.POINTER(credential_type)()
            if not library.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
                return None

            try:
                entry = pointer.contents
                size = int(entry.CredentialBlobSize)
                if size == 0 or not entry.CredentialBlob:
                    return None
                blob = ctypes.string_at(entry.CredentialBlob, size)
            finally:
                library.CredFree(ctypes.cast(pointer, ctypes.c_void_p))
        except Exception:  # noqa: BLE001  a credential read failure is None
            return None

        return _decode_secret(blob)

    def exists(self, target: str) -> bool:
        """Whether a credential is stored under `target`, reading only its metadata."""
        try:
            import ctypes

            library, credential_type = self._libraries()
            count = ctypes.c_uint32(0)
            credentials = ctypes.POINTER(ctypes.POINTER(credential_type))()
            if not library.CredEnumerateW(target, 0, ctypes.byref(count), ctypes.byref(credentials)):
                return False

            try:
                entries = credentials[: count.value]
                return any(entry.contents.TargetName == target for entry in entries)
            finally:
                library.CredFree(ctypes.cast(credentials, ctypes.c_void_p))
        except Exception:  # noqa: BLE001  a credential metadata failure is False
            return False

    def write(self, target: str, secret: str) -> bool:
        """Store `secret` under `target`; True only when Windows accepted the credential."""
        try:
            import ctypes

            library, credential_type = self._libraries()
            credential, _blob_buffer = _build_credential(ctypes, credential_type, target, secret)
            accepted = library.CredWriteW(ctypes.byref(credential), 0)

            return bool(accepted)
        except Exception:  # noqa: BLE001  a credential write failure is False
            return False


class WindowsSecrets:
    def __init__(self, api: WindowsCredentialApi | None = None) -> None:
        self._api = api

    def _resolve_api(self) -> WindowsCredentialApi:
        if self._api is None:
            self._api = WindowsCredentialApi()

        return self._api

    def get(self, name: str, run: Any = subprocess.run, environ: Any = None) -> str | None:
        """The key from the environment or the Windows Credential Manager, or None."""
        try:
            env = os.environ if environ is None else environ
            value = env.get(name)
            if value:
                return value

            return self._resolve_api().read(target_name(name)) or None
        except Exception:  # noqa: BLE001  a missing or unreadable key is None
            return None

    def exists(self, name: str) -> bool:
        """Whether the key is stored in the Windows Credential Manager, without reading its value."""
        try:
            return self._resolve_api().exists(target_name(name)) is True
        except Exception:  # noqa: BLE001  a missing or unreadable key is absent
            return False

    def store(self, name: str, value: str, run: Any = subprocess.run) -> bool:
        """Store the key in the Windows Credential Manager; True only when it was written."""
        try:
            return self._resolve_api().write(target_name(name), value) is True
        except Exception:  # noqa: BLE001  a failed credential write is False
            return False
