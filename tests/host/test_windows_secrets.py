from __future__ import annotations

from typing import Any

from runtime.host.windows.secrets import (
    CRED_PERSIST_LOCAL_MACHINE,
    CRED_TYPE_GENERIC,
    ERROR_NOT_FOUND,
    SERVICE,
    WindowsSecrets,
    target_name,
)


class FakeCredentialApi:
    def __init__(
        self,
        value: str | None = None,
        accepts: bool = True,
        raises: Exception | None = None,
        exists: bool | None = None,
    ) -> None:
        self.value = value
        self.accepts = accepts
        self.raises = raises
        self.exists_answer = (value is not None) if exists is None else exists
        self.read_calls: list[str] = []
        self.exists_calls: list[str] = []
        self.written: list[tuple[str, str]] = []

    def read(self, target: str) -> str | None:
        self.read_calls.append(target)
        if self.raises is not None:
            raise self.raises
        return self.value

    def exists(self, target: str) -> bool:
        self.exists_calls.append(target)
        if self.raises is not None:
            raise self.raises
        return self.exists_answer

    def write(self, target: str, secret: str) -> bool:
        self.written.append((target, secret))
        if self.raises is not None:
            raise self.raises
        return self.accepts


def test_constants_match_the_windows_credential_manager_values() -> None:
    assert (SERVICE, CRED_TYPE_GENERIC, CRED_PERSIST_LOCAL_MACHINE, ERROR_NOT_FOUND) == (
        "airflow",
        1,
        2,
        1168,
    )


def test_target_name_prefixes_the_key_with_the_service() -> None:
    assert target_name("X") == "airflow:X"


def test_get_prefers_the_environment_variable_without_reading_the_store() -> None:
    api = FakeCredentialApi(value="stored")

    assert WindowsSecrets(api).get("OPENROUTER_API_KEY", environ={"OPENROUTER_API_KEY": "x"}) == "x"
    assert api.read_calls == []


def test_get_reads_the_credential_manager_for_the_service_target() -> None:
    api = FakeCredentialApi(value="stored")

    assert WindowsSecrets(api).get("OPENROUTER_API_KEY", environ={}) == "stored"
    assert api.read_calls == ["airflow:OPENROUTER_API_KEY"]


def test_get_treats_an_empty_environment_value_as_missing() -> None:
    api = FakeCredentialApi(value="stored")

    assert WindowsSecrets(api).get("OPENROUTER_API_KEY", environ={"OPENROUTER_API_KEY": ""}) == "stored"
    assert api.read_calls == ["airflow:OPENROUTER_API_KEY"]


def test_get_returns_none_when_the_store_has_no_value() -> None:
    api = FakeCredentialApi(value=None)

    assert WindowsSecrets(api).get("OPENROUTER_API_KEY", environ={}) is None


def test_get_returns_none_when_the_store_raises() -> None:
    api = FakeCredentialApi(raises=RuntimeError("boom"))

    assert WindowsSecrets(api).get("OPENROUTER_API_KEY", environ={}) is None


def test_get_ignores_the_run_argument_and_never_calls_it() -> None:
    calls: list[object] = []

    def fail(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        raise AssertionError("run must not be called")

    api = FakeCredentialApi(value="stored")

    assert WindowsSecrets(api).get("NAME", run=fail, environ={}) == "stored"
    assert calls == []
    assert api.read_calls == ["airflow:NAME"]


def test_exists_asks_the_credential_manager_without_reading_the_value() -> None:
    present = FakeCredentialApi(value="stored")
    missing = FakeCredentialApi(value=None, exists=False)

    assert WindowsSecrets(present).exists("OPENROUTER_API_KEY") is True
    assert WindowsSecrets(missing).exists("OPENROUTER_API_KEY") is False
    assert present.exists_calls == ["airflow:OPENROUTER_API_KEY"]
    assert missing.exists_calls == ["airflow:OPENROUTER_API_KEY"]
    assert present.read_calls == []
    assert missing.read_calls == []


def test_exists_returns_false_when_the_credential_metadata_fails() -> None:
    api = FakeCredentialApi(raises=RuntimeError("boom"))

    assert WindowsSecrets(api).exists("OPENROUTER_API_KEY") is False
    assert api.exists_calls == ["airflow:OPENROUTER_API_KEY"]
    assert api.read_calls == []


def test_store_writes_the_prefixed_target_and_returns_the_api_answer() -> None:
    accepting = FakeCredentialApi(accepts=True)
    refusing = FakeCredentialApi(accepts=False)

    assert WindowsSecrets(accepting).store("NAME", "value") is True
    assert accepting.written == [("airflow:NAME", "value")]
    assert WindowsSecrets(refusing).store("NAME", "value") is False
    assert refusing.written == [("airflow:NAME", "value")]


def test_store_returns_false_when_the_api_raises() -> None:
    api = FakeCredentialApi(raises=RuntimeError("boom"))

    assert WindowsSecrets(api).store("NAME", "value") is False
    assert api.written == [("airflow:NAME", "value")]
