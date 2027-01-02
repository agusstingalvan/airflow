from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from action.prefilter import Prefilter
from desktop.overlay.client import Overlay
from runtime import __main__ as cli
from runtime import doctor
from runtime.doctor import Account, Findings, Speech
from runtime.host.windows.reader import WindowsReader
from runtime.live import LiveReport
from runtime.safety import StopFlag

ROOT = Path(__file__).resolve().parent.parent.parent
GRANTED = {"accessibility": True, "input_monitoring": True, "microphone": True}


@pytest.fixture(autouse=True)
def clear_cli_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AIRFLOW_BRAIN", "CHE_BRAIN", "AIRFLOW_BASE_URL", "CHE_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


class FakeReader:
    def trusted(self) -> bool:
        return True

    def prompt_trust(self) -> None:
        pass


class FakeBrain:
    cloud = False
    is_rules_only = False


class FakeRemoteBrain(FakeBrain):
    cloud = True


class FakeLive:
    def __init__(self, executor: object, trigger: object | None, report: object) -> None:
        self.executor = executor
        self.trigger = trigger
        self.report = report
        self.started = False
        self.deliberate = False
        self.finished: tuple[str, str] | None = None

    def start(self) -> None:
        self.started = True

    def speech_started(self) -> None:
        pass

    def finish(self, text: str, language: str) -> object:
        self.finished = (text, language)
        return self.report


class RecordingCommandLine(cli.CommandLine):
    brain_type: type[FakeBrain] = FakeBrain

    def __init__(self, argv: list[str], *, platform: str = "win32") -> None:
        super().__init__(argv, platform=platform)
        self.preferences_loaded = 0
        self.reader_calls = 0
        self.brain_calls = 0
        self.service_calls = 0
        self.readers: list[object] = []
        self.executors: list[object] = []
        self.lives: list[FakeLive] = []
        self.reports: list[object] = []

    def _load_preferences(self) -> None:
        self.preferences_loaded += 1

    def _make_reader(self) -> object:
        self.reader_calls += 1
        reader = FakeReader()
        self.readers.append(reader)
        return reader

    def _make_brain(self) -> object:
        self.brain_calls += 1
        return self.brain_type()

    def _make_trigger(self) -> object | None:
        return None

    def _make_confirmer(self) -> object:
        return object()

    def _text_guards(self) -> cli.TextGuards:
        if self.arguments.dry_run:
            return super()._text_guards()
        return cli.TextGuards(StopFlag(), None)

    def _make_executor(self, reader: object, confirmer: object, guards: cli.TextGuards) -> object:
        executor = SimpleNamespace(reader=reader, confirmer=confirmer, guards=guards,
                                   stop=guards.stop, dry_run=self.arguments.dry_run)
        self.executors.append(executor)
        return executor

    def _make_session(self, brain: object, executor: object, reader: object) -> object:
        return SimpleNamespace(brain=brain, executor=executor, reader=reader)

    def _make_live(self, session: object, executor: object, trigger: object | None) -> FakeLive:
        live = FakeLive(executor, trigger, LiveReport(lang="en", transcript=self.arguments.text or ""))
        self.lives.append(live)
        return live

    def _connect_planner(self, live: object, language: str) -> None:
        pass

    def _show_report(self, report: object) -> None:
        self.reports.append(report)

    def _make_service(self, on_event: object) -> object:
        self.service_calls += 1
        raise AssertionError("the Windows service path must fail before building the service")


class RealExecutorCommandLine(RecordingCommandLine):
    def _make_executor(self, reader: object, confirmer: object, guards: cli.TextGuards) -> object:
        executor = cli.CommandLine._make_executor(self, reader, confirmer, guards)
        self.executors.append(executor)
        return executor


class RemoteBrainCommandLine(RecordingCommandLine):
    brain_type = FakeRemoteBrain


def test_windows_command_line_chooses_the_windows_reader() -> None:
    command = cli.CommandLine(["--doctor"], platform="win32")

    assert isinstance(command._make_reader(), WindowsReader)


@pytest.mark.parametrize(
    "extra, environment",
    [
        ([], {}),
        (["--brain", "auto"], {}),
        (["--brain", "mlx"], {}),
        ([], {"AIRFLOW_BRAIN": "mlx"}),
    ],
)
def test_windows_dry_run_without_a_local_selector_brain_fails_clearly(
    extra: list[str],
    environment: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    command = RecordingCommandLine(["--text", "open notes", "--lang", "en", "--dry-run", *extra])

    code = command.run()

    error = capsys.readouterr().err
    assert code == 2
    assert "Windows" in error and "not available" in error
    assert "--brain openrouter" in error and "--brain local" in error
    assert "Traceback" not in error
    assert command.reader_calls == 0 and command.brain_calls == 0
    assert command.executors == [] and command.lives == []


def test_windows_dry_run_with_local_endpoint_builds_the_executor_with_the_reader() -> None:
    command = RealExecutorCommandLine(["--text", "open notes", "--lang", "en", "--dry-run", "--brain", "local"])

    code = command.run()

    assert code == 0
    assert command.reader_calls == 1 and command.brain_calls == 1
    assert len(command.executors) == 1
    executor = command.executors[0]
    assert executor.reader is command.readers[0]
    assert executor.dry_run is True
    assert command.lives[0].started
    assert command.lives[0].finished == ("open notes", "en")


@pytest.mark.parametrize("brain", ["local", "openrouter"])
@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_windows_text_command_with_a_named_planner_reaches_the_executor(
    brain: str, extra: list[str]
) -> None:
    command = RecordingCommandLine(["--text", "open notes", "--lang", "en", "--brain", brain, *extra])

    code = command.run()

    assert code == 0
    assert command.reader_calls == 1 and command.brain_calls == 1
    assert len(command.executors) == 1
    assert command.executors[0].reader is command.readers[0]
    assert command.executors[0].dry_run is ("--dry-run" in extra)
    assert command.lives[0].started
    assert command.lives[0].finished == ("open notes", "en")


def test_windows_dry_run_with_a_remote_planner_refuses_before_building_the_executor(
    capsys: pytest.CaptureFixture[str],
) -> None:
    command = RemoteBrainCommandLine(
        ["--text", "open notes", "--lang", "en", "--dry-run", "--brain", "openrouter"]
    )

    code = command.run()

    error = capsys.readouterr().err
    assert code == 2
    assert "dry run" in error and "local" in error
    assert command.reader_calls == 1 and command.brain_calls == 1
    assert command.executors == [] and command.lives == []


@pytest.mark.parametrize("argv", [[], ["--audio", "command.wav", "--lang", "en"]])
def test_windows_service_without_text_fails_clearly(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    command = RecordingCommandLine(argv)

    code = command.run()

    error = capsys.readouterr().err
    assert code == 2
    assert "local listening is not available on Windows" in error
    assert "--text" in error and "real-time conversation" in error
    assert "Traceback" not in error
    assert command.service_calls == 0
    assert command.executors == [] and command.lives == []


def test_windows_doctor_reports_no_local_models_and_points_to_typed_or_realtime() -> None:
    findings = Findings(GRANTED, has_selector=False, speech=Speech.DOWNLOADED_ON_START, account=Account(),
                        platform="win32")

    text = "\n".join(doctor.report(findings, "en"))

    assert "not available on Windows" in text
    assert "--text" in text and "--brain openrouter" in text and "--brain local" in text
    assert "the first start downloads it" not in text
    assert "right Option" not in text


def test_runtime_entry_and_doctor_load_no_local_model_framework() -> None:
    script = (
        "import importlib, sys\n"
        "importlib.import_module('runtime.__main__')\n"
        "importlib.import_module('runtime.doctor')\n"
        "importlib.import_module('action.prefilter')\n"
        "import action, transcription\n"
        "transcription.is_installed()\n"
        "transcription.is_download_needed()\n"
        "action.trained()\n"
        "leaked = [name for name in ('mlx', 'torch') if name in sys.modules]\n"
        "raise SystemExit(','.join(leaked) if leaked else 0)\n"
    )

    completed = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True)

    assert completed.returncode == 0, completed.stdout.strip() or completed.stderr.strip()


def test_windows_overlay_start_is_a_no_op_without_spawning_a_helper() -> None:
    def refuse_factory(argv: list[str], cwd: str) -> object:
        raise AssertionError("the overlay helper must not start on Windows")

    overlay = Overlay(process_factory=refuse_factory, platform="win32")

    assert overlay.start() is False
    overlay.state("listening")
    overlay.ring([0, 0, 10, 10])
    overlay.stop()


def test_windows_prefilter_fails_closed_without_loading_a_model_backend() -> None:
    with pytest.raises(RuntimeError, match="not available on Windows"):
        Prefilter(platform="win32")
