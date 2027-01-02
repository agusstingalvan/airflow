from __future__ import annotations

import gc
import threading
import weakref
from collections.abc import Callable

import pytest

from runtime import announcing, preferences
from runtime.announcing import Replies, hush_at_stop
from runtime.speak import Announcer, Speech, SpeechChoice
from tests.support.realtime_fakes import FakeAudioOut


class FakeSpeaker:
    def __init__(self) -> None:
        self.stops = 0

    def say(self, text: str, language: str, is_cancelled: Callable[[], bool] | None = None) -> None:
        pass

    def stop(self) -> None:
        self.stops += 1


@pytest.fixture(autouse=True)
def clean_preferences():
    preferences.reset()
    yield
    preferences.reset()


def replies(speaker: FakeSpeaker) -> Replies:
    return Replies(Announcer(speaker, Speech(), SpeechChoice(is_enabled=preferences.speak_replies)))


def test_the_stop_key_silences_the_announcer_and_the_live_audio() -> None:
    speaker, audio_out = FakeSpeaker(), FakeAudioOut()

    hush_at_stop(replies(speaker), audio_out)

    assert speaker.stops == 1
    assert audio_out.stopped == 1


def test_the_stop_key_silences_the_announcer_with_no_live_audio() -> None:
    speaker = FakeSpeaker()

    hush_at_stop(replies(speaker))

    assert speaker.stops == 1


def test_the_stop_key_stops_the_live_audio_before_the_command_loop_is_built() -> None:
    audio_out = FakeAudioOut()

    hush_at_stop(None, audio_out)

    assert audio_out.stopped == 1


def test_an_event_hushes_a_reply_when_speaking_was_turned_off(tmp_path) -> None:
    speaker = FakeSpeaker()
    replies_ = replies(speaker)
    replies_.answer("Listo", "es-AR")
    preferences.save(preferences.Preferences(speak_replies=False), str(tmp_path / "settings.json"))

    replies_.notified("state", {"value": "idle"})

    assert speaker.stops == 1


def test_an_event_leaves_a_reply_alone_while_speaking_stays_on(tmp_path) -> None:
    speaker = FakeSpeaker()
    replies_ = replies(speaker)
    replies_.answer("Listo", "es-AR")
    preferences.save(preferences.Preferences(speak_replies=True), str(tmp_path / "settings.json"))

    replies_.notified("state", {"value": "idle"})

    assert speaker.stops == 0


def test_the_watch_stops_a_reply_after_speaking_is_turned_off(tmp_path) -> None:
    speaker = FakeSpeaker()
    announcer = Announcer(speaker, Speech(), SpeechChoice(is_enabled=preferences.speak_replies))
    announcer.answer("Listo", "es-AR")
    preferences.save(preferences.Preferences(speak_replies=False), str(tmp_path / "settings.json"))

    ticks = iter([False, True])

    announcing.watch_disabled(lambda: announcer, wait=lambda _: next(ticks))

    assert speaker.stops == 1


def test_the_watch_returns_as_soon_as_the_announcer_is_gone() -> None:
    waits = 0

    def never_stops(_: float) -> bool:
        nonlocal waits
        waits += 1
        return False

    announcing.watch_disabled(lambda: None, wait=never_stops)

    assert waits == 1


def test_the_watch_does_not_keep_the_announcer_alive() -> None:
    speaker = FakeSpeaker()
    announcer = Announcer(speaker, Speech(), SpeechChoice(is_enabled=lambda: True))
    parked = threading.Event()
    announcing.start_watch(announcer, wait=lambda _: parked.wait(timeout=2))
    reference = weakref.ref(announcer)

    del announcer
    gc.collect()

    assert reference() is None
    parked.set()


def test_the_settings_revision_changes_when_the_saved_file_is_written(tmp_path, monkeypatch) -> None:
    settings_path = str(tmp_path / "settings.json")
    monkeypatch.setenv("AIRFLOW_SETTINGS", settings_path)
    preferences.save(preferences.Preferences(speak_replies=True), settings_path)
    before = announcing.settings_revision()
    preferences.save(preferences.Preferences(speak_replies=False), settings_path)

    after = announcing.settings_revision()

    assert before != after


def test_the_settings_revision_is_none_before_the_file_exists(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_SETTINGS", str(tmp_path / "missing.json"))

    assert announcing.settings_revision() is None


class BlockingSpeaker(FakeSpeaker):
    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def say(self, text: str, language: str, is_cancelled: Callable[[], bool] | None = None) -> None:
        self.entered.set()
        self.release.wait(2)


def test_hush_interrupts_a_speaker_blocked_inside_say() -> None:
    speaker = BlockingSpeaker()
    announcer = Announcer(speaker, Speech(), SpeechChoice(is_enabled=lambda: True))
    thread = threading.Thread(target=announcer.answer, args=("Listo", "es-AR"))
    thread.start()
    assert speaker.entered.wait(2)

    husher = threading.Thread(target=announcer.hush)
    husher.start()
    husher.join(0.5)

    assert not husher.is_alive()
    assert speaker.stops == 1
    speaker.release.set()
    thread.join(2)


def test_the_settings_watch_interrupts_a_blocked_reply_when_speaking_turns_off() -> None:
    speaker = BlockingSpeaker()
    state = {"revision": 1}
    settings_choice = SpeechChoice(is_enabled=lambda: True, settings_revision=lambda: state["revision"])
    announcer = Announcer(speaker, Speech(), settings_choice)
    thread = threading.Thread(target=announcer.answer, args=("Listo", "es-AR"))
    thread.start()
    assert speaker.entered.wait(2)
    state["revision"] = 2

    watcher = threading.Thread(target=announcer.hush_if_disabled)
    watcher.start()
    watcher.join(0.5)

    assert not watcher.is_alive()
    assert speaker.stops == 1
    speaker.release.set()
    thread.join(2)


class GenerationSpeaker(FakeSpeaker):
    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.generation = 0
        self.played: list[tuple[str, str]] = []

    def say(self, text: str, language: str, is_cancelled: Callable[[], bool] | None = None) -> None:
        self.entered.set()
        self.release.wait(2)
        generation = self.generation
        if is_cancelled is not None and is_cancelled():
            return
        if generation == self.generation:
            self.played.append((text, language))

    def stop(self) -> None:
        self.stops += 1
        self.generation += 1


def test_hush_before_say_captures_the_generation_discards_the_reply() -> None:
    speaker = GenerationSpeaker()
    announcer = Announcer(speaker, Speech(), SpeechChoice(is_enabled=lambda: True))
    thread = threading.Thread(target=announcer.answer, args=("Listo", "es-AR"))
    thread.start()
    assert speaker.entered.wait(2)

    announcer.hush()
    speaker.release.set()
    thread.join(2)

    assert speaker.stops == 1
    assert speaker.played == []


class StopProbingSpeaker(FakeSpeaker):
    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.probe_done = threading.Event()

    def stop(self) -> None:
        self.entered.set()
        assert self.probe_done.wait(2)
        super().stop()


def test_hush_does_not_hold_the_announcer_guard_while_stopping_the_speaker() -> None:
    speaker = StopProbingSpeaker()
    announcer = Announcer(speaker, Speech(), SpeechChoice(is_enabled=lambda: True))
    husher = threading.Thread(target=announcer.hush)
    husher.start()
    assert speaker.entered.wait(2)

    probe = threading.Thread(target=announcer.set_capturing, args=(True,))
    probe.start()
    probe.join(0.5)
    probe_finished = not probe.is_alive()
    speaker.probe_done.set()
    husher.join(2)

    assert probe_finished
    assert speaker.stops == 1


class BlockingStopSpeaker(FakeSpeaker):
    def __init__(self) -> None:
        super().__init__()
        self.stop_entered = threading.Event()
        self.stop_release = threading.Event()
        self.played: list[str] = []
        self.generation = 0

    def say(self, text: str, language: str, is_cancelled: Callable[[], bool] | None = None) -> None:
        generation = self.generation
        if is_cancelled is not None and is_cancelled():
            return
        if generation == self.generation:
            self.played.append(text)

    def stop(self) -> None:
        self.stop_entered.set()
        assert self.stop_release.wait(2)
        super().stop()
        self.generation += 1


def test_a_watcher_stop_in_progress_does_not_stop_a_newer_reply() -> None:
    speaker = BlockingStopSpeaker()
    state = {"revision": 1}
    choice = SpeechChoice(is_enabled=lambda: True, settings_revision=lambda: state["revision"])
    announcer = Announcer(speaker, Speech(), choice)
    announcer.answer("vieja", "es-AR")
    state["revision"] = 2
    watcher = threading.Thread(target=announcer.hush_if_disabled)
    watcher.start()
    assert speaker.stop_entered.wait(2)

    replier = threading.Thread(target=announcer.answer, args=("nueva", "es-AR"))
    replier.start()
    replier.join(0.2)
    assert replier.is_alive()
    speaker.stop_release.set()
    replier.join(2)
    watcher.join(2)

    assert speaker.played == ["vieja", "nueva"]
    assert speaker.stops == 1
