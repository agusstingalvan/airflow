from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from benchmark.realtimebench.billing import read_attempts
from benchmark.realtimebench.budget import BINDING, ENDPOINT, Campaign, check, fingerprint, remaining
from benchmark.realtimebench.routing import FLASH, SOL, pin_planner
from runtime.intelligence.policy import Policy
from runtime.judge import factory, questions, settings
from runtime.judge.schema import Evidence
from runtime.stopflag import StopFlag
from tests.planning.test_flash_models import Gateway
from tests.planning.test_sentinel import LIVE

KEY = {"limit": 15, "limit_remaining": 15, "usage": 0, "limit_reset": None, "byok_usage": 0,
       "is_management_key": False, "is_provisioning_key": False}
guard = Campaign().guard


@pytest.mark.parametrize(("field", "value"), [
    ("limit", None), ("limit", 15.01), ("limit", True), ("limit", "15"), ("limit", float("nan")),
    ("limit_reset", "monthly"), ("limit_reset", "daily"), ("limit_reset", "weekly"),
    ("limit_remaining", None), ("limit_remaining", 16), ("usage", -1), ("usage", float("inf")),
    ("byok_usage", 1), ("is_management_key", True), ("is_provisioning_key", True),
])
def test_rejects_unsafe_accounts(field: str, value: object) -> None:
    with pytest.raises(ValueError):
        remaining({**KEY, field: value})


def test_missing_fields_fail_closed_and_lower_limits_are_preserved() -> None:
    for field in KEY:
        with pytest.raises(ValueError):
            remaining({name: value for name, value in KEY.items() if name != field})

    assert remaining(dict(KEY, limit=5, limit_remaining=4, usage=2)) == 3
    assert remaining(dict(KEY, limit_remaining=3, usage=10)) == 3


def test_one_lifetime_budget_survives_three_passes_and_retries() -> None:
    balances = iter([15, 10, 6, 0.50, 0])

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url == f"{ENDPOINT}/key"
        assert request.headers["Authorization"] == "Bearer fake"
        balance = next(balances)
        return httpx.Response(200, json={"data": dict(KEY, limit_remaining=balance, usage=15 - balance)})

    for expected in (15, 10, 6):
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            assert check(client, "fake") == expected

    for _ in range(2):
        with httpx.Client(transport=httpx.MockTransport(respond)) as client, pytest.raises(ValueError, match="reserve"):
            check(client, "fake")


@pytest.mark.parametrize("status", [200, 301, 401, 429, 503])
def test_no_redirect_or_response_disclosure(status: int) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == f"{ENDPOINT}/key"
        return httpx.Response(status, text="sensitive", headers={"Location": "https://example.org"})

    with httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=True) as client:
        with pytest.raises(ValueError, match="Could not verify") as caught:
            check(client, "private")
    assert "sensitive" not in str(caught.value) and "private" not in str(caught.value)


def test_new_credential_or_endpoint_cannot_restart_the_budget(tmp_path: Path) -> None:
    gateway = Gateway("openrouter", FLASH, Policy(primary="key"), tmp_path / "usage.sqlite3")
    try:
        brain = pin_planner(gateway.dispatch)
        (tmp_path / BINDING).write_text(fingerprint("original"))
        with pytest.raises(ValueError, match="same dedicated"):
            guard(tmp_path, brain, StopFlag().set)

        brain.base_url = "https://example.org"
        with pytest.raises(ValueError, match="endpoint"):
            guard(tmp_path, brain, StopFlag().set)
        assert not gateway.requests
    finally:
        gateway.close()


@pytest.mark.parametrize("status", [402, 403])
def test_planner_and_judge_share_verified_key_and_stop_on_credit_refusal(tmp_path: Path, status: int) -> None:
    gateway = Gateway("openrouter", FLASH, Policy(primary="key"), tmp_path / "usage.sqlite3")
    stop = StopFlag()
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"data": KEY})
        if len(requests) == 2:
            return gateway.respond(request)
        return httpx.Response(status, json={"error": {"message": "credits exhausted"}})

    try:
        brain = pin_planner(gateway.dispatch)
        brain.http.close()
        brain.http = httpx.Client(transport=httpx.MockTransport(respond))
        (tmp_path / BINDING).write_text(fingerprint(brain.api_key))
        meter = guard(tmp_path, brain, stop.set)
        list(gateway.dispatch.plan("en", LIVE, None, []))
        assert not stop.is_set()
        judge = factory.build(settings.JudgeSettings(), gateway.dispatch)
        judge.decide([questions.task_done()], Evidence(text="done"), 1.0)
        assert stop.is_set()
        assert [request.method for request in requests] == ["GET", "POST", "POST"]
        assert all(request.headers["Authorization"] == "Bearer fake" for request in requests)
        assert [json.loads(request.content)["model"] for request in requests[1:]] == [SOL, FLASH]
        meter.save(tmp_path)
        attempts = read_attempts(tmp_path)
        assert [row["role"] for row in attempts] == ["planner", "judge"]
        assert [row["status"] for row in attempts] == [200, status]
    finally:
        gateway.close()
