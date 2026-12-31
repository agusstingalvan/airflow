from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol
from urllib.parse import urlsplit

from runtime.host.platformdata import read_overlay
from runtime.lang import fold

from .apps import win32_browser_bundles
from .bridge import Transport
from .input import WindowsInput

MAXIMUM_TRAVERSAL_NODES = 400
NODE_ATTRIBUTES = ("AXRole", "AXTitle", "AXDescription", "AXValue", "AXChildren")
WEB_SCHEMES = {"http", "https"}
ADDRESS_BAR_ROLES = ("AXTextField", "AXComboBox")


class KeyboardDevice(Protocol):
    def press(self, combo: str) -> None:
        """Press and release one key combo."""

    def type_text(self, text: str) -> bool:
        """Type text and return whether it finished."""


class AccessibilityTree(Protocol):
    def app_element(self, pid: int) -> object | None:
        """Return the root element of an app."""

    def attr_raw(self, handle: object, name: str) -> object:
        """Return one raw attribute of an element."""

    def attrs(self, handle: object, names: Sequence[str]) -> object:
        """Return named attributes of an element."""


class FrontReader(Protocol):
    ax: AccessibilityTree

    def front(self) -> dict | None:
        """Return the app in front, or None."""


@lru_cache(maxsize=1)
def _address_bar_names() -> frozenset[str]:
    overlay = read_overlay("fast", "win32")
    names = overlay.get("browser_address_names") or []

    return frozenset(
        fold(name)
        for name in names
        if isinstance(name, str) and name
    )


class WindowsBrowser:
    def __init__(
        self,
        bridge: Transport | None = None,
        input_device: KeyboardDevice | None = None,
        bundle_ids: Sequence[str] | None = None,
    ) -> None:
        self._bridge = bridge
        self._input_device = input_device
        self._bundle_ids = (
            tuple(bundle_id.lower() for bundle_id in bundle_ids)
            if bundle_ids is not None
            else win32_browser_bundles()
        )
        self._address_names = _address_bar_names()

    def navigate(self, browser_path: str, url: str) -> str | None:
        """Focus the address bar, type `url` and submit it in the open browser tab."""
        if not isinstance(url, str) or not url:
            return None

        device = self._input()

        try:
            device.press("ctrl+l")
            device.type_text(url)
            device.press("enter")
        except OSError:
            return None

        return "same tab"

    def front_url(self, reader: FrontReader) -> str | None:
        """Return the URL shown in the front browser's address bar, or None."""
        try:
            return self._front_url(reader)
        except Exception:  # noqa: BLE001  unreadable accessibility state fails closed
            return None

    def _front_url(self, reader: FrontReader) -> str | None:
        app = reader.front()

        if not isinstance(app, dict):
            return None

        bundle_id = app.get("bundle_id")

        if not isinstance(bundle_id, str) or bundle_id.lower() not in self._bundle_ids:
            return None

        pid = app.get("pid")

        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return None

        accessibility = reader.ax
        application = accessibility.app_element(pid)

        if application is None:
            return None

        window = accessibility.attr_raw(application, "AXFocusedWindow") or accessibility.attr_raw(
            application, "AXMainWindow"
        )

        if window is None:
            return None

        return self._address_bar_url(accessibility, window)

    def _address_bar_url(self, accessibility: AccessibilityTree, window: object) -> str | None:
        pending: deque[object] = deque([window])
        read_nodes = 0

        while pending:
            if read_nodes >= MAXIMUM_TRAVERSAL_NODES:
                return None

            node = pending.popleft()
            read_nodes += 1
            raw = accessibility.attrs(node, NODE_ATTRIBUTES)

            if not isinstance(raw, dict):
                return None

            role = raw.get("AXRole")

            if not isinstance(role, str):
                return None

            if _is_address_bar(role, raw, self._address_names):
                value = raw.get("AXValue")

                if not isinstance(value, str):
                    return None

                return _web_url(value)

            remaining = MAXIMUM_TRAVERSAL_NODES - read_nodes - len(pending)

            if not _enqueue_children(pending, raw, remaining):
                return None

        return None

    def _input(self) -> KeyboardDevice:
        if self._input_device is None:
            self._input_device = WindowsInput(bridge=self._bridge)

        return self._input_device


def _is_address_bar(role: str, raw: dict[str, object], names: frozenset[str]) -> bool:
    if role not in ADDRESS_BAR_ROLES:
        return False

    label = raw.get("AXTitle") or raw.get("AXDescription") or ""

    return fold(str(label)) in names


def _enqueue_children(pending: deque[object], raw: dict[str, object], remaining: int) -> bool:
    children = raw.get("AXChildren")

    if children is None:
        return True

    if not isinstance(children, (list, tuple)) or len(children) > remaining:
        return False

    pending.extend(children)

    return True


def _web_url(value: str) -> str | None:
    if not value or any(_is_unsafe(character) for character in value):
        return None

    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return None

    if parsed.scheme.lower() not in WEB_SCHEMES or not parsed.netloc or not host:
        return None

    if port is not None and port <= 0:
        return None

    return value


def _is_unsafe(character: str) -> bool:
    return character.isspace() or ord(character) < 32 or ord(character) == 127
