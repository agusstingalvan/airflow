from __future__ import annotations

import math
from collections.abc import Sequence

import pytest

from runtime.host.windows.geometry import Desktop, Monitor


def _desktop(
    monitors: Sequence[Monitor],
    virtual: Sequence[float] = (0.0, 0.0, 1920.0, 1080.0),
    scale: float = 1.0,
) -> Desktop:
    return Desktop(
        monitors=tuple(monitors),
        virtual=(virtual[0], virtual[1], virtual[2], virtual[3]),
        scale=scale,
    )


def _monitor(
    rect: Sequence[float] = (0.0, 0.0, 1920.0, 1080.0),
    work: Sequence[float] = (0.0, 0.0, 1920.0, 1040.0),
    scale: float = 1.0,
    primary: bool = True,
) -> Monitor:
    return Monitor(
        rect=(rect[0], rect[1], rect[2], rect[3]),
        work=(work[0], work[1], work[2], work[3]),
        scale=scale,
        primary=primary,
    )


def _answer(**monitor_changes: object) -> dict[str, object]:
    monitor: dict[str, object] = {
        "rect": [0.0, 0.0, 1920.0, 1080.0],
        "work": [0.0, 0.0, 1920.0, 1040.0],
        "scale": 1.0,
        "primary": True,
    }
    monitor.update(monitor_changes)

    return {"virtual": [0.0, 0.0, 1920.0, 1080.0], "monitors": [monitor]}


def test_scale_one_rounds_points_to_pixels_and_back() -> None:
    desktop = _desktop([_monitor()], scale=1.0)

    pixels = desktop.to_pixels(10.4, 20.6)

    assert pixels == (10, 21)
    assert desktop.to_points(*pixels) == (10.0, 21.0)
    assert desktop.to_pixels(10.6, 20.4) == (11, 20)


def test_scale_two_doubles_and_divides_exactly() -> None:
    desktop = _desktop([_monitor(scale=2.0)], virtual=(0.0, 0.0, 3840.0, 2160.0), scale=2.0)

    assert desktop.to_pixels(100.0, 50.0) == (200, 100)
    assert desktop.to_points(200, 100) == (100.0, 50.0)
    assert desktop.rect_to_points([10.0, 20.0, 30.0, 40.0]) == [5.0, 10.0, 15.0, 20.0]
    assert desktop.rect_to_pixels([5.0, 10.0, 15.0, 20.0]) == [10, 20, 30, 40]


def test_negative_virtual_origin_round_trips_and_converts_the_secondary_rect() -> None:
    primary = _monitor(rect=(0.0, 0.0, 1920.0, 1080.0), scale=1.0, primary=True)
    secondary = _monitor(
        rect=(-2880.0, 0.0, 2880.0, 1080.0),
        work=(-2880.0, 0.0, 2880.0, 1040.0),
        scale=1.5,
        primary=False,
    )
    desktop = _desktop([primary, secondary], virtual=(-2880.0, 0.0, 4800.0, 1080.0), scale=1.0)

    for pixel in [(-2880, 0), (-1000, 540), (0, 0), (1919, 1079)]:
        point = desktop.to_points(*pixel)
        assert desktop.to_pixels(*point) == pixel

    assert desktop.rect_to_points((-2880.0, 0.0, 2880.0, 1080.0)) == [0.0, 0.0, 2880.0, 1080.0]
    assert desktop.rect_to_pixels((0.0, 0.0, 2880.0, 1080.0)) == [-2880, 0, 2880, 1080]


def test_desktop_scale_is_the_primary_monitor_scale_even_when_not_first() -> None:
    first = {
        "rect": [0, 0, 1920, 1080],
        "work": [0, 0, 1920, 1040],
        "scale": 1.5,
        "primary": False,
    }
    second = {
        "rect": [1920, 0, 2560, 1440],
        "work": [1920, 0, 2560, 1400],
        "scale": 2.0,
        "primary": True,
    }

    desktop = Desktop.from_answer({"virtual": [0, 0, 4480, 1440], "monitors": [first, second]})

    assert desktop.scale == 2.0
    assert isinstance(desktop.monitors, tuple)
    assert [monitor.primary for monitor in desktop.monitors] == [False, True]


def test_desktop_scale_falls_back_to_the_first_monitor_when_none_is_primary() -> None:
    answer = _answer(scale=1.5)

    desktop = Desktop.from_answer(answer)

    assert desktop.scale == 1.5


def test_from_answer_rejects_malformed_answers() -> None:
    missing_virtual = _answer()
    del missing_virtual["virtual"]
    empty_monitors = _answer()
    empty_monitors["monitors"] = []

    for answer in (None, [], {}, missing_virtual, empty_monitors):
        with pytest.raises(ValueError):
            Desktop.from_answer(answer)


def test_from_answer_rejects_missing_monitors() -> None:
    answer = _answer()
    del answer["monitors"]

    with pytest.raises(ValueError):
        Desktop.from_answer(answer)


@pytest.mark.parametrize("scale", [0, -1.0, float("nan"), float("inf"), "big", True])
def test_from_answer_rejects_an_invalid_scale(scale: object) -> None:
    with pytest.raises(ValueError):
        Desktop.from_answer(_answer(scale=scale))


@pytest.mark.parametrize(
    "rect",
    [
        [1, 2, 3],
        [1, 2, 3, 4, 5],
        [1, 2, "3", 4],
        [1, 2, None, 4],
        [1, 2, math.nan, 4],
        [1, 2, math.inf, 4],
        [1, 2, True, 4],
    ],
)
@pytest.mark.parametrize("field", ["rect", "work"])
def test_from_answer_rejects_an_invalid_rect(field: str, rect: object) -> None:
    with pytest.raises(ValueError):
        Desktop.from_answer(_answer(**{field: rect}))


@pytest.mark.parametrize("primary", [1, "yes", None])
def test_from_answer_rejects_a_non_boolean_primary_flag(primary: object) -> None:
    with pytest.raises(ValueError):
        Desktop.from_answer(_answer(primary=primary))
