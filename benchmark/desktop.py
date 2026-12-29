from __future__ import annotations

import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError
from typing import TYPE_CHECKING
from urllib.parse import SplitResult, urlsplit

from benchmark.realtimebench.budget import guard
from benchmark.realtimebench.freeze import ROOT, task_folder
from benchmark.realtimebench.hosted import verify_episode
from benchmark.realtimebench.inputs import PageExecutor, printable
from benchmark.realtimebench.record import KEYS, Recorder
from benchmark.realtimebench.routing import pin_planner
from runtime import documentview, look, negation, surface, target
from runtime.__main__ import CommandLine, TextGuards
from runtime.background import PidBridge
from runtime.guide import gate
from runtime.judge import settings
from runtime.actions import VERBS, Action
from runtime.binding import Accessibility, Binding
from runtime.fast import config
from runtime.longtask import AutomaticTurns
from runtime.moving.rules import KEYS_SENT_HERE
from runtime.ownplanner import DEFAULT_TASK_ROUNDS
from runtime.recall.access import untrusted
from runtime.result import DONE, FAILED, NOOP, REFUSED, STALE, STOPPED
from runtime.session_types import Report
from runtime.snapshot import Snapshot

if TYPE_CHECKING:
    from runtime.live import LiveCommand
    from runtime.session import Session

PAGE_ACTIONS = frozenset({"press", "type", "scroll", "drag", "wait", "look", "long", "answer", "done",
                          "steer", "place", "aim", "hit", "select_text"})
PAGE_KEYS = KEYS
ORIGINS = frozenset({"realtimeagents.org", "www.realtimeagents.org"})
HALT = "Airflow desktop task stopped"
TAB_CHECK_SECONDS = 0.15
MAX_PAGE_DEPTH = 64
NO_CONTROL = frozenset({"look", "long", "answer", "done", "wait"})


@dataclass(frozen=True)
class Template:
    length: int
    digest: str

    def accepts(self, prompt: str) -> bool:
        """Verify the fixed launcher instructions and check the whole variable task for negation."""
        task, suffix = prompt[:-self.length], prompt[-self.length:]
        if not task.strip() or sha256(suffix.encode()).hexdigest() != self.digest:
            return False

        held = negation.guard(task, "en")
        return not held.corrected and (not held.holds or negation.asks_within_limits(task, "en"))


# RealtimeAgents/Realtime-Bench c41933e3, examples/desktop_agents/launch.py, PROMPT after {task}.
LAUNCHER = Template(683, "a622234715289f9430904207ae02f00ab34743c7ae2dc7b0937f0907bfd72443")


@dataclass(frozen=True)
class DesktopTab:
    pid: int
    binding: Binding

    @classmethod
    def from_snapshot(cls, snapshot: Snapshot) -> DesktopTab | None:
        """Require a real document on the official HTTPS site in a Chrome window."""
        binding, pid = snapshot.binding, snapshot.app.get("pid")
        if not binding or binding.page is None or binding.window is None or type(pid) is not int or pid <= 0:
            return None
        if snapshot.app.get("bundle_id") != "com.google.Chrome" or snapshot.scope:
            return None
        if binding.multiple_pages or snapshot.dialog or snapshot.context_menu:
            return None
        if not isinstance(binding.url, str) or any(character.isspace() for character in binding.url):
            return None
        try:
            url = urlsplit(binding.url)
        except ValueError:
            return None

        return cls(pid, binding) if cls.accepts(url) else None

    @staticmethod
    def accepts(url: SplitResult) -> bool:
        """Accept the official HTTPS origins only."""
        return url.scheme == "https" and url.netloc in ORIGINS

    def current(self, reader: object, accessibility: Accessibility) -> bool:
        """Recheck the foreground process, window and tab before each permitted line."""
        front = target.actual_front(reader)
        return bool(front and front.get("pid") == self.pid and self.binding.matches(accessibility, self.pid))

    def allows(self, snapshot: Snapshot, action: Action, reader: object) -> bool:
        """Verify the live page ancestry of each target and the focus for keyboard actions."""
        if action.finds_itself or action.dx is not None or action.dy is not None or action.times != 1:
            return False
        if action.target is None and action.verb in NO_CONTROL:
            return True

        try:
            ax = reader.ax
            if action.verb == "key" and printable(action.text):
                canvas = surface.unique(snapshot)
                return (action.target is None and len(snapshot.elements) == 1 and canvas is not None
                        and self._allows_control(snapshot, canvas.id, ax) and self.page_focused(ax))
            if action.target is None:
                return action.verb in ("key", "scroll") and self.has_focus(ax)
            if action.verb in KEYS_SENT_HERE and not self.has_focus(ax):
                return False

            return all(self._allows_control(snapshot, number, ax)
                       for number in (action.target, action.target2) if number is not None)
        except (AttributeError, LookupError, RuntimeError, TypeError, ValueError, OSError):
            return False

    def _allows_control(self, snapshot: Snapshot, number: int, ax: Accessibility) -> bool:
        control = snapshot.get(number)
        if not control or not control.in_web or control.secure or control.leaves or control.seen:
            return False

        return self.inside(ax, control.handle)

    def page_focused(self, ax: Accessibility) -> bool:
        """Require the document itself to own the keyboard, excluding any child controls."""
        try:
            return self.binding.page is not None and ax.attr_raw(
                ax.app_element(self.pid), "AXFocusedUIElement") == self.binding.page
        except (AttributeError, LookupError, OSError, RuntimeError, TypeError, ValueError):
            return False

    def has_focus(self, ax: Accessibility) -> bool:
        """Check the live keyboard focus, including keys from local motion controllers."""
        try:
            return self.inside(ax, ax.attr_raw(ax.app_element(self.pid), "AXFocusedUIElement"))
        except (AttributeError, LookupError, OSError, RuntimeError, TypeError, ValueError):
            return False

    def inside(self, ax: Accessibility, handle: object) -> bool:
        """Follow the live ancestry only as far as this window."""
        def parent(node: object) -> object | None:
            return None if node == self.binding.window else ax.attr_raw(node, "AXParent")

        return surface.reaches(handle, self.binding.page, parent, limit=MAX_PAGE_DEPTH)


def trace_action(message: str) -> None:
    """Write only the time, status and verb before the launcher can end the process."""
    parts = message.split(maxsplit=2)
    if len(parts) < 2 or parts[0] not in (DONE, FAILED, NOOP, REFUSED, STALE, STOPPED):
        return
    if parts[1] in PAGE_ACTIONS or parts[1] == "key":
        print(f"{time.time():.3f} {parts[0]} {parts[1]}", flush=True)


def delegate(session: Session, prompt: str, current: Callable[[], bool], *, tab: DesktopTab,
             recorder: Recorder | None = None) -> Report:
    """Use Airflow's task session with unchanged instructions and the usual time and cost limits."""
    lost, next_check = False, 0.0

    def cancelled(*, force: bool = False) -> bool:
        """Latch a tab change even during a long wait. Always check again for an action."""
        nonlocal lost, next_check
        if not lost and (force or time.monotonic() >= next_check):
            lost = not current()
            next_check = time.monotonic() + TAB_CHECK_SECONDS
        return lost

    def within(snapshot: Snapshot, action: Action | None) -> bool:
        nonlocal lost
        if (recorder and recorder.changed) or type(tab).from_snapshot(snapshot) != tab or cancelled(force=True):
            lost = True
            return False
        return action is None or (permit(action) and tab.allows(snapshot, action, session.reader))

    def permit(action: Action) -> bool:
        return action.verb in PAGE_ACTIONS or (action.verb == "key" and (action.text in PAGE_KEYS or printable(action.text)))

    turns = AutomaticTurns(int(config().get("task_rounds", DEFAULT_TASK_ROUNDS)))
    instructions = (ROOT / "data" / "prompts" / "document.txt").read_text(encoding="utf-8").strip()
    scope = session.restricted_to(within, recorder, instructions=instructions)
    with untrusted(), session.ex.stop.cancel_when(cancelled), scope:
        return session.handle(prompt, "en", max_rounds=turns, forbid=VERBS, permit=permit)


def recorded(session: Session, prompt: str, tab: DesktopTab, folder: Path,
             frozen: dict[str, object]) -> Report:
    """Flush an interrupted episode before the launcher terminates the process."""
    recorder = Recorder(folder, lambda: getattr(session.brain.last, "model", None))
    recorder.start(frozen)
    session.ex.tab, session.ex.recorder = tab, recorder
    report = None
    try:
        report = delegate(session, prompt, lambda: tab.current(session.reader, session.reader.ax),
                          tab=tab, recorder=recorder)
        return report
    finally:
        session.ex.tab, session.ex.recorder = None, None
        recorder.close(report is None or report.stopped, report)


class DesktopCommand(CommandLine):
    def __init__(self, prompt: str) -> None:
        super().__init__(["--lang", "en", "--confirm", "deny", "--no-trigger", f"--text={prompt}"])

    def _make_executor(self, reader: object, confirmer: object, guards: TextGuards) -> object:
        executor = gate.wrap(PageExecutor(reader, confirmer, guards.stop, takeover=guards.takeover))
        executor.pid_events = PidBridge.for_executor(executor)
        return executor

    def _configuration(self) -> dict[str, object]:
        return verify_episode(task_folder())

    def _tab(self, reader: object) -> DesktopTab | None:
        return DesktopTab.from_snapshot(documentview.read(reader))

    def _dispatch_text(self, live: LiveCommand, language: str) -> int:
        try:
            frozen = self._configuration()
            brain = pin_planner(live.cloud.brain if live.cloud else None)
            live.cloud.judging.freeze(settings.current())
            meter = guard(task_folder(), brain, live.ex.stop.set)
            try:
                return self._episode(live, frozen)
            finally:
                meter.save(Path.cwd())
        except (OSError, ValueError, CalledProcessError) as error:
            print(f"{HALT}: setup or recording failed ({type(error).__name__})", file=sys.stderr)
            return 2
        finally:
            target.clear()
            live.close()

    def _episode(self, live: LiveCommand, frozen: dict[str, object]) -> int:
        reader = live.session.reader
        tab = self._tab(reader)
        if tab is None or not tab.current(reader, reader.ax):
            print(f"{HALT}: check the test tab.", file=sys.stderr)
            return 2

        live.cloud.log = trace_action
        live.cloud.picture_request.screen = documentview.DocumentScreen(reader, look.is_enabled)
        report = recorded(live.cloud, self.arguments.text, tab, Path.cwd() / "evidence", frozen)
        if live.ex.stop.is_set():
            print(HALT, file=sys.stderr)
            return 130

        print(f"Actions: {len(report.actions)}, planner calls: {len(report.brain_calls)}, cost: USD {report.cost_usd:.4f}")
        return int(bool(report.stopped or report.error or report.refused or not report.finished))


def main(arguments: list[str]) -> int:
    """Accept exactly one launcher prompt. Never fall back to a microphone session."""
    if len(arguments) != 1 or not LAUNCHER.accepts(arguments[0]):
        print(f"{HALT}: check the task and launcher version.", file=sys.stderr)
        return 2

    return DesktopCommand(arguments[0]).run()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
