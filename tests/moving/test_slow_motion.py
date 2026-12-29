from __future__ import annotations

from collections.abc import Callable

import numpy
import pytest

from runtime.moving.measure import movers_in
from runtime.moving.reel import Shot
from runtime.moving.schema import Mover

FRAME = (14.0, 23.0, 320.0, 240.0)
INTERVAL = 0.1
SAMPLES = 17
Position = tuple[int, int]


def _observed(position: Callable[[int], Position | None], interval: float = INTERVAL) -> tuple[Mover, ...]:
    views = []
    for index in range(SAMPLES):
        image = numpy.zeros((60, 80), dtype=numpy.uint8)
        point = position(index)
        if point is not None:
            x, y = point
            image[y:y + 3, x:x + 3] = 255
        views.append(Shot(index * interval, FRAME, image))

    return movers_in(views)


@pytest.mark.parametrize(("across", "down"), [(1, 0), (-1, 0), (0, 1), (0, -1)])
@pytest.mark.parametrize("interval", [0.08, 0.15])
def test_a_one_pixel_step_has_a_stable_velocity_in_window_points(across: int, down: int, interval: float) -> None:
    movers = _observed(lambda index: (40 + index * across, 30 + index * down), interval)

    assert len(movers) == 1
    mover = movers[0]
    assert mover.velocity == pytest.approx((4 * across / interval, 4 * down / interval))
    assert not mover.goes_in_steps
    middle = mover.middle_at(mover.at + interval)
    assert middle == pytest.approx((14 + 4 * (41.5 + SAMPLES * across), 23 + 4 * (31.5 + SAMPLES * down)))


def test_repeated_frames_preserve_a_slow_target() -> None:
    movers = _observed(lambda index: (20 + index // 2, 30))

    assert len(movers) == 1 and movers[0].goes_in_steps
    assert movers[0].velocity == pytest.approx((20, 0))


@pytest.mark.parametrize("position", [
    lambda index: (20 + min(index, 9), 30),
    lambda index: (20 + index % 2, 30),
    lambda index: (20 + index, 30) if index < SAMPLES - 2 else None,
    lambda index: (20 + index, 30) if index != SAMPLES - 3 else None,
    lambda index: (20 + index, 30) if index < SAMPLES - 1 else (20, 30),
])
def test_a_stopped_flickering_or_lost_marker_has_no_prediction(position: Callable[[int], Position | None]) -> None:
    assert not _observed(position)


@pytest.mark.parametrize("position", [
    lambda index: (20 + min(index, SAMPLES - 3), 30),
    lambda index: (20 + index if index < SAMPLES - 1 else 20 + SAMPLES - 3, 30),
])
def test_slow_predictions_expire_on_a_missed_beat_or_reversal(position: Callable[[int], Position]) -> None:
    assert not _observed(position)


def test_short_regular_steps_between_longer_strides_do_not_hide_a_stop() -> None:
    def stopped(index: int) -> Position:
        position = min(index, 10) + int(index >= 1) + int(index >= 10)
        return 20 + position, 30

    assert not _observed(stopped)
