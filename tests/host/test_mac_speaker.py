from __future__ import annotations

import threading
from runtime.host.speech import MacSpeaker

RATE = 0.5
WAIT = 2.0


class FakeSynthesizer:
    def __init__(self) -> None:
        self.spoken: list[tuple[str, str, float]] = []
        self.stops = 0

    def speak(self, text: str, language: str, rate: float) -> None:
        self.spoken.append((text, language, rate))

    def stop(self) -> None:
        self.stops += 1


class FakeSynthesizers:
    def __init__(self) -> None:
        self.opened: list[FakeSynthesizer] = []

    def __call__(self) -> FakeSynthesizer:
        synthesizer = FakeSynthesizer()
        self.opened.append(synthesizer)
        return synthesizer


def test_mac_speaker_speaks_through_the_opened_synthesizer_and_stops_it() -> None:
    synthesizers = FakeSynthesizers()
    speaker = MacSpeaker(rate=RATE, open_synthesizer=synthesizers)

    speaker.say("hola", "es-AR")
    speaker.stop()

    assert [synth.spoken for synth in synthesizers.opened] == [[("hola", "es-AR", RATE)]]
    assert synthesizers.opened[0].stops == 1


def test_mac_speaker_opens_no_synthesizer_when_the_reply_is_already_cancelled() -> None:
    synthesizers = FakeSynthesizers()
    speaker = MacSpeaker(rate=RATE, open_synthesizer=synthesizers)

    speaker.say("hola", "es-AR", is_cancelled=lambda: True)

    assert synthesizers.opened == []


def test_a_stop_before_the_synthesizer_is_created_discards_the_unconfirmed_reply() -> None:
    synthesizers = FakeSynthesizers()
    speaker = MacSpeaker(rate=RATE, open_synthesizer=synthesizers)
    checking = threading.Event()
    stopped = threading.Event()

    def is_cancelled() -> bool:
        checking.set()
        assert stopped.wait(WAIT)
        return False

    def hush() -> None:
        assert checking.wait(WAIT)
        speaker.stop()
        stopped.set()

    husher = threading.Thread(target=hush)
    husher.start()
    speaker.say("hola", "es-AR", is_cancelled=is_cancelled)
    husher.join(WAIT)

    assert not husher.is_alive()
    assert synthesizers.opened == []


def test_a_stop_before_the_first_reply_does_not_discard_the_next_one() -> None:
    synthesizers = FakeSynthesizers()
    speaker = MacSpeaker(rate=RATE, open_synthesizer=synthesizers)

    speaker.stop()
    speaker.say("hola", "es-AR")

    assert [synth.spoken for synth in synthesizers.opened] == [[("hola", "es-AR", RATE)]]
