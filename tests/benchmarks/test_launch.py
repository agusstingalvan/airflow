from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from benchmark.realtimebench.hosted import Start, ceiling, check_assignment, next_start
from benchmark.realtimebench.launch import invoke
from tests.benchmarks.test_evidence import create_pass
from tests.benchmarks.test_series import write_manifest

IDENTIFIER = "1" * 16
WATCH = "f" * 48
ADDRESS = "https://realtimeagents.org/arena/run/" + IDENTIFIER + "#watch=" + WATCH


def test_only_explicit_campaign_opt_in_raises_the_provider_limit() -> None:
    assert ceiling({}) == 15
    assert ceiling({"AIRFLOW_BENCH_SERIES_BUDGET": "70"}) == 70
    with pytest.raises(ValueError):
        ceiling({"AIRFLOW_BENCH_SERIES_BUDGET": "100"})
    with pytest.raises(ValueError):
        ceiling({"AIRFLOW_BENCH_LOCAL_BUDGET": "1"})


def test_the_launcher_receives_the_address_only_in_python_memory(tmp_path: Path) -> None:
    original = sys.argv
    names = ("AIRFLOW_BENCH_FOLDER", "AIRFLOW_BENCH_PHASE", "PATH", "PYTHONPATH")
    environment = {name: os.getenv(name) for name in names}
    start = Start(tmp_path, 1, IDENTIFIER)

    def fake_launcher(path: str) -> None:
        assert path == str(tmp_path / "launch.py")
        assert sys.argv[1] == ADDRESS
        assert os.environ["AIRFLOW_BENCH_PHASE"] == "run1"
        assert not any(WATCH in os.environ[name] for name in names)
        raise SystemExit(0)

    invoke(start, ADDRESS, fake_launcher)

    assert original is sys.argv and {name: os.getenv(name) for name in names} == environment
    assert (tmp_path / "pass-1.id").read_text() == IDENTIFIER
    assert (tmp_path / "pass-1.closed").exists()


def test_interruption_latches_the_phase_without_saving_a_watch_key(tmp_path: Path) -> None:
    write_manifest(tmp_path)
    start = next_start(tmp_path, ADDRESS)

    def interrupted(path: str) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        invoke(start, ADDRESS, interrupted)

    assert (tmp_path / "pass-1.id").read_text() == IDENTIFIER
    assert not (tmp_path / "pass-1.closed").exists()
    with pytest.raises(ValueError):
        next_start(tmp_path, ADDRESS)
    with pytest.raises(FileExistsError):
        start.reserve()


def test_no_phase_can_be_reused_or_skipped(tmp_path: Path) -> None:
    write_manifest(tmp_path)
    for number in (1, 2, 3):
        identifier = str(number) * 16
        address = ADDRESS.replace(IDENTIFIER, identifier)
        start = next_start(tmp_path, address)
        assert start.number == number
        start.reserve()
        run = tmp_path / "runs" / f"20261231-12000{number}-{identifier[:6]}"
        create_pass(run)
        with pytest.raises(ValueError):
            next_start(tmp_path, address)

        start.complete()
        with pytest.raises(ValueError):
            next_start(tmp_path, address)

    with pytest.raises(ValueError):
        next_start(tmp_path, ADDRESS.replace(IDENTIFIER, "4" * 16))


@pytest.mark.parametrize("replacement", ["http://realtimeagents.org", "https://other.test", "https://user@example.org"])
def test_an_unexpected_origin_is_rejected_without_echoing_the_address(tmp_path: Path, replacement: str) -> None:
    with pytest.raises(ValueError) as caught:
        next_start(tmp_path, ADDRESS.replace("https://realtimeagents.org", replacement))

    assert WATCH not in str(caught.value)


def test_the_episode_must_match_an_open_reservation_and_its_phase(tmp_path: Path) -> None:
    write_manifest(tmp_path)
    start = next_start(tmp_path, ADDRESS)
    start.reserve()
    episode = tmp_path / "runs" / "20261231-120000-111111" / "01-task_1"
    episode.mkdir(parents=True)
    check_assignment(tmp_path, episode, "run1")

    for phase in ("run2", "run3", "diagnostic"):
        with pytest.raises(ValueError):
            check_assignment(tmp_path, episode, phase)

    start.complete()
    with pytest.raises(ValueError):
        check_assignment(tmp_path, episode, "run1")


def test_an_episode_cannot_draw_from_a_different_reserved_run(tmp_path: Path) -> None:
    write_manifest(tmp_path)
    next_start(tmp_path, ADDRESS).reserve()
    episode = tmp_path / "runs" / "20261231-120000-222222" / "01-task_1"
    episode.mkdir(parents=True)

    with pytest.raises(ValueError):
        check_assignment(tmp_path, episode, "run1")
