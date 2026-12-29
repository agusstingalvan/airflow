from runtime.actions import Action
from runtime.longtask import Budget
from runtime.onwatch import Watch
from runtime.progress.tracker import Progress, STUCK
from runtime.session_types import Report
from runtime.snapshot import Snapshot
from runtime.watchadvice import hint
from tests.support.watch_fakes import LIMITS

WAIT = Action("wait", text="Orion responds")
SOURCE = Snapshot({}, texts=["Orion", "Pending"])


def _started() -> Watch:
    progress = Progress(Report("en", "If Orion responds, tell me"), [], None)
    watch = Watch(Budget(3, 3, limits=dict(LIMITS), clock=lambda: 0.0), progress)
    watch.waits(WAIT, SOURCE, has_acted=False)
    watch.notes()
    watch.round_goes_on(ran_an_action=False, has_only_told=False)
    return watch


def _wait(watch: Watch, screen: Snapshot, action: Action = WAIT) -> str:
    watch.saw(screen)
    message = hint(watch.notes())
    watch.waits(action, screen, has_acted=False)
    watch.round_goes_on(ran_an_action=False, has_only_told=False)
    return message


def test_clock_only_changes_cannot_sustain_a_watch_that_lost_its_source() -> None:
    watch = _started()
    messages = [_wait(watch, Snapshot({}, texts=["Editor", f"10:02:{second:02d}"])) for second in range(9)]
    assert any("return" in message and "pending edits" in message for message in messages)
    assert watch.progress.report.error == STUCK


def test_real_news_and_a_return_cancel_the_recovery() -> None:
    watch = _started()
    for _ in range(4):
        for _ in range(4):
            _wait(watch, Snapshot({}, texts=["Editor"]))
        assert not _wait(watch, SOURCE)
    assert not watch.progress.report.error


def test_a_visible_source_can_stay_quiet() -> None:
    watch = _started()
    assert not any(_wait(watch, SOURCE) for _ in range(20))
    assert not watch.progress.report.error


def test_a_source_first_found_during_the_watch_is_also_tracked() -> None:
    watch = _started()
    action = Action("wait", text="Lyra responds")
    watch.waits(action, SOURCE, has_acted=True)
    watch.saw(Snapshot({}, texts=["Lyra"]))
    for _ in range(9):
        _wait(watch, SOURCE, action)
    assert watch.progress.report.error == STUCK
