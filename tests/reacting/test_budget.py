from __future__ import annotations

from dataclasses import dataclass

import pytest

from runtime.actions import ParseError, parse_line
from runtime.reacting.enums import Outcome
from runtime.reacting.line import run
from runtime.reacting.order import order_of
from runtime.reacting.reacting import Reacting
from runtime.reacting.schema import Ended
from runtime.reacting.words import told
from runtime.result import DONE, STOPPED, Result
from runtime.snapshot import Element, Snapshot
from runtime.steering.line import Course
from runtime.steering.steering import Surface
from runtime.surface import SURFACE_KIND
from tests.reacting.worlds import FRAME, Gallery, Kind, senses_of


@dataclass
class GalleryHost:
    world: Gallery
    interrupted: bool = False
    point_origin: list[float] | None = None

    def is_still(self) -> bool:
        return True

    def holds(self) -> bool:
        return True

    def _click(self, x: float, y: float, *, settle_s: float) -> bool:
        self.world.click(x, y)
        return not self.interrupted


def _run_line(host: GalleryHost, times: int) -> Result:
    world = host.world
    _, eyes = senses_of(world)
    surface = Surface(eyes, host, FRAME)
    canvas = Element(1, "AXGroup", SURFACE_KIND, "", frame=list(FRAME))
    snapshot = Snapshot(app={"name": "Test"}, elements=[canvas])
    x, y = world.place_of(world.targets[0], world.clock.now)
    action = parse_line(f"hit #1 {round(x)} {round(y)} times {times}")

    return run(Reacting(lambda: False, world.clock.pump), host, Course(action, snapshot, surface))


@pytest.mark.parametrize("seed, times", [(1, 1), (14, 30)])
def test_a_new_target_near_the_previous_one_never_extends_the_click_limit(seed: int, times: int) -> None:
    world = Gallery(Kind(speed=400), seed)

    reply = _run_line(GalleryHost(world), times)

    assert len(world.clicks) == world.hits == times
    assert reply.status == DONE
    assert reply.detail.startswith(f"clicked {times}, ")


def test_the_report_distinguishes_sent_clicks_from_possible_misses() -> None:
    ended = Ended(Outcome.DONE, clicked=3, gone=2, beside=1)

    assert told(ended, (350, 480)) == "clicked 3, 2 went away; 1 may have missed"


def test_a_click_interrupted_during_delivery_is_never_retried() -> None:
    world = Gallery(Kind(), 1)

    reply = _run_line(GalleryHost(world, interrupted=True), 1)

    assert len(world.clicks) == 1
    assert reply.status == STOPPED


@pytest.mark.parametrize("suffix", ["times 0", "times 000", "green times 0", "0 0 900 600 times 000"])
def test_a_zero_count_cannot_fall_back_to_the_default(suffix: str) -> None:
    with pytest.raises(ParseError):
        parse_line(f"hit #1 350 480 {suffix}")


@pytest.mark.parametrize("suffix, expected", [
    ("", 100), ("green", 1), ("times 001", 1), ("times 100", 100), ("times 101", 100), ("blue times 5", 5),
])
def test_valid_counts_and_defaults_stay_within_the_limit(suffix: str, expected: int) -> None:
    action = parse_line(f"hit #1 350 480 {suffix}")

    assert order_of(action).times == expected
