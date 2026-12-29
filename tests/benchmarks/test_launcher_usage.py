from __future__ import annotations

import json
import tomllib
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

import pytest

from benchmark.realtimebench.billing import save_attempts
from benchmark.realtimebench.freeze import AGENT, LAUNCHER_SHA
from benchmark.realtimebench.outcomes import Charges, task_report
from benchmark.realtimebench.series import package
from tests.benchmarks.test_integrity import first
from tests.benchmarks.test_meter import COMPLETIONS, POST, USAGE, Vendor
from tests.benchmarks.test_series import ATTEMPT, series

USAGE_FILE = "launcher-usage.jsonl"


def test_the_pinned_launcher_counts_from_one_file_without_a_proxy() -> None:
    configuration = tomllib.loads(AGENT.read_text())

    assert LAUNCHER_SHA == "4a4eb0035f94a50460225fe8fb93d65946c614c28f78b8af8acdf9deb82444b0"
    assert configuration.get("usage_file") == "{run_dir}/" + USAGE_FILE
    assert "usage_proxy" not in configuration


def test_only_receipt_fields_reach_the_launcher_in_wire_order(tmp_path: Path) -> None:
    vendor = Vendor(tmp_path)
    with vendor.client as client:
        client.post(COMPLETIONS, json=POST)
        client.post(COMPLETIONS, json=dict(POST, stream=False))
        client.post(COMPLETIONS, json=POST)
    vendor.meter.save(tmp_path)

    lines = (tmp_path / USAGE_FILE).read_bytes().splitlines()
    assert [json.loads(line) for line in lines] == [{"model": POST["model"], "usage": USAGE}] * 3


def test_unknown_cost_and_missing_counts_never_become_estimates(tmp_path: Path) -> None:
    unpriced = replace(ATTEMPT, cost_usd=None)
    interrupted = replace(unpriced, attempt=2, prompt_tokens=None, completion_tokens=None)
    save_attempts(tmp_path, [unpriced, interrupted])

    priced, missing = [json.loads(line) for line in (tmp_path / USAGE_FILE).read_bytes().splitlines()]
    assert priced["usage"] == {"prompt_tokens": 100, "completion_tokens": 10}
    assert missing == {"model": ATTEMPT.model, "usage": {}}

    task = task_report([tmp_path], "invalid", Charges())
    assert task["uncounted_attempts"] == 1 and task["unpriced_attempts"] == 2
    assert task["unsettled_reserved_usd"] == 2 * ATTEMPT.reserved_usd


@pytest.mark.parametrize("change", [
    {"model": "private"}, {"prompt_tokens": -1}, {"cached_tokens": 101}, {"reasoning_tokens": 11},
    {"prompt_tokens": None}, {"completion_tokens": True}, {"cost_usd": float("inf")},
])
def test_invalid_receipts_cannot_write_launcher_usage(tmp_path: Path, change: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        save_attempts(tmp_path, [replace(ATTEMPT, **change)])

    assert not (tmp_path / USAGE_FILE).exists()


def test_existing_usage_is_never_replaced(tmp_path: Path) -> None:
    usage = tmp_path / USAGE_FILE
    usage.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        save_attempts(tmp_path, [ATTEMPT])

    assert usage.read_bytes() == b"existing"


def test_disagreement_between_reported_and_recorded_usage_blocks_closure(tmp_path: Path) -> None:
    start, run = first(tmp_path)
    (run / "01-task_1" / USAGE_FILE).write_bytes(b"{}\n")

    with pytest.raises(ValueError, match="usage"):
        start.complete()

    assert not (tmp_path / "pass-1.closed").exists()


def test_the_private_report_discloses_coverage_across_all_starts(tmp_path: Path) -> None:
    series(tmp_path)
    destination = tmp_path / "review.zip"
    package(tmp_path, destination)
    with ZipFile(destination) as archive:
        report = json.loads(archive.read("report.json"))

    assert report["attempt_count"] == 90
    assert report["unpriced_attempts"] == 45
    assert report["uncounted_attempts"] == 0
    assert report["prompt_tokens"] == 9000 and report["completion_tokens"] == 900
    assert report["runs"][0]["attempt_count"] == 30
    assert report["runs"][0]["tasks"]["task_1"]["unpriced_attempts"] == 1
