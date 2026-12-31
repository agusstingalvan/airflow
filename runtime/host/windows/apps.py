from __future__ import annotations

import os
from collections.abc import Sequence

from runtime.apps import resolve_in
from runtime.host.platformdata import read_document
from runtime.lang import fold

from .bridge import Bridge, Transport

ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
FAST_DATA_PATH = os.path.join(ROOT, "data", "fast.yaml")


def win32_browser_bundles() -> tuple[str, ...]:
    """Return the lowercase browser executable names from the win32 fast overlay."""
    document = read_document(FAST_DATA_PATH, "fast", "win32")
    bundles = document.get("browser_bundles") or []

    return tuple(
        bundle.lower()
        for bundle in bundles
        if isinstance(bundle, str) and bundle
    )


class WindowsApps:
    def __init__(
        self,
        bridge: Transport | None = None,
        browser_bundles: Sequence[str] | None = None,
    ) -> None:
        self._bridge = bridge
        self._browser_bundles = (
            tuple(bundle.lower() for bundle in browser_bundles)
            if browser_bundles is not None
            else win32_browser_bundles()
        )
        self._index: dict[str, str] | None = None

    def index(self) -> dict[str, str]:
        """Return folded app names mapped to executable paths, cached after the first read."""
        if self._index is None:
            self._index = self._read_index()

        return self._index

    def resolve(
        self,
        name: str,
        cutoff: float = 0.72,
        prefix: bool = True,
    ) -> tuple[str, str] | None:
        """Return the executable path and match kind for a spoken app name, or None."""
        return resolve_in(self.index(), name, cutoff, prefix)

    def launch(self, path: str) -> bool:
        """Start the app at `path` and return whether the native launch was accepted."""
        try:
            answer = self._transport().call("apps.launch", {"path": path})
        except OSError:
            return False

        return answer is True

    def is_browser(self, path: str) -> bool:
        """Return whether the executable at `path` is a known browser."""
        if not isinstance(path, str) or not path:
            return False

        executable = path.replace("\\", "/").rsplit("/", 1)[-1].lower()

        return executable in self._browser_bundles

    def default_browser(self) -> str | None:
        """Return the default browser executable path, or None when Windows cannot say."""
        answer = self._call_optional("apps.default_browser", {})

        return answer

    def default_for_path(self, path: str) -> str | None:
        """Return the executable Windows opens `path` with, or None when it cannot say."""
        answer = self._call_optional("apps.default_for_path", {"path": path})

        return answer

    def _call_optional(self, operation: str, payload: dict[str, object]) -> str | None:
        try:
            answer = self._transport().call(operation, payload)
        except OSError:
            return None

        if isinstance(answer, str) and answer:
            return answer

        return None

    def _transport(self) -> Transport:
        if self._bridge is None:
            self._bridge = Bridge()

        return self._bridge

    def _read_index(self) -> dict[str, str]:
        try:
            answer = self._transport().call("apps.index", {})
        except OSError:
            return {}

        if not isinstance(answer, list):
            return {}

        entries: dict[str, str] = {}

        for entry in answer:
            if not isinstance(entry, dict):
                return {}

            name = entry.get("name")
            path = entry.get("path")

            if not isinstance(name, str) or not isinstance(path, str):
                return {}

            if not name or not path:
                continue

            entries[fold(name)] = path
            executable = _executable_stem(path)

            if executable:
                entries.setdefault(fold(executable), path)

        return entries


def _executable_stem(path: str) -> str:
    executable = path.replace("\\", "/").rsplit("/", 1)[-1]

    if executable.lower().endswith(".exe"):
        return executable[:-4]

    return executable
