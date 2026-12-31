from __future__ import annotations

import pytest

from runtime.host.windows.permissions import (
    MICROPHONE_SETTINGS_KEY,
    NAMES,
    SETTINGS_URIS,
    WindowsPermissionApi,
    WindowsPermissions,
)


class FakePermissionApi:
    def __init__(
        self,
        microphone: bool | None = None,
        raises: Exception | None = None,
        opens: bool = True,
    ) -> None:
        self.microphone = microphone
        self.raises = raises
        self.opens = opens
        self.microphone_calls = 0
        self.opened: list[str] = []

    def microphone_status(self) -> bool | None:
        self.microphone_calls += 1
        if self.raises is not None:
            raise self.raises
        return self.microphone

    def open_settings(self, uri: str) -> bool:
        self.opened.append(uri)
        if self.raises is not None:
            raise self.raises
        return self.opens


def test_names_keep_the_macos_order() -> None:
    assert NAMES == ("accessibility", "input_monitoring", "microphone", "screen_recording")


def test_settings_uris_point_to_the_windows_privacy_pages() -> None:
    assert SETTINGS_URIS == {
        "microphone": "ms-settings:privacy-microphone",
        "screen_recording": "ms-settings:privacy-capture",
        "accessibility": "",
        "input_monitoring": "",
    }
    assert MICROPHONE_SETTINGS_KEY == (
        r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    )


@pytest.mark.parametrize("microphone", [True, False, None])
def test_status_reports_fixed_windows_capabilities_and_the_microphone_state(
    microphone: bool | None,
) -> None:
    api = FakePermissionApi(microphone=microphone)

    assert WindowsPermissions(api).status() == {
        "accessibility": True,
        "input_monitoring": True,
        "microphone": microphone,
        "screen_recording": True,
    }
    assert api.microphone_calls == 1


def test_status_reports_unknown_microphone_when_the_api_raises() -> None:
    api = FakePermissionApi(raises=RuntimeError("boom"))

    assert WindowsPermissions(api).status() == {
        "accessibility": True,
        "input_monitoring": True,
        "microphone": None,
        "screen_recording": True,
    }


def test_status_uses_callables_from_checks_when_given() -> None:
    api = FakePermissionApi(microphone=True)

    state = WindowsPermissions(api).status({"microphone": lambda: False})

    assert state["microphone"] is False
    assert api.microphone_calls == 0


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("microphone", "ms-settings:privacy-microphone"),
        ("screen_recording", "ms-settings:privacy-capture"),
        ("accessibility", ""),
        ("input_monitoring", ""),
        ("nope", ""),
    ],
)
def test_settings_url_returns_the_registered_uri_or_empty_string(name: str, expected: str) -> None:
    assert WindowsPermissions(FakePermissionApi()).settings_url(name) == expected


def test_request_opens_the_microphone_privacy_page() -> None:
    api = FakePermissionApi()

    WindowsPermissions(api).request("microphone")

    assert api.opened == ["ms-settings:privacy-microphone"]


def test_request_opens_the_screen_capture_privacy_page() -> None:
    api = FakePermissionApi()

    WindowsPermissions(api).request("screen_recording")

    assert api.opened == ["ms-settings:privacy-capture"]


@pytest.mark.parametrize("name", ["accessibility", "input_monitoring", "nope"])
def test_request_does_nothing_for_names_without_a_settings_page(name: str) -> None:
    api = FakePermissionApi()

    WindowsPermissions(api).request(name)

    assert api.opened == []


def test_request_never_propagates_an_api_failure() -> None:
    api = FakePermissionApi(raises=RuntimeError("boom"))

    WindowsPermissions(api).request("microphone")

    assert api.opened == ["ms-settings:privacy-microphone"]


def test_windows_permission_api_rejects_an_empty_settings_uri() -> None:
    assert WindowsPermissionApi().open_settings("") is False
