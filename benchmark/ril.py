from __future__ import annotations

import re

from benchmark.pointer_models_schema import Point

GRID_MAXIMUM = 999
CLICK = re.compile(r"«click!([0-9]{1,3}),([0-9]{1,3})»")


def parse_click(answer: object, fitted_size: tuple[int, int], scene_size: tuple[int, int]) -> Point | None:
    """Map a single normalized click to a pixel on the fitted image, then back to the scene."""
    if not isinstance(answer, str):
        return None

    match = CLICK.fullmatch(answer)
    if match is None:
        return None

    horizontal, vertical = match.groups()

    return (
        _original_coordinate(int(horizontal), fitted_size[0], scene_size[0]),
        _original_coordinate(int(vertical), fitted_size[1], scene_size[1]),
    )


def _original_coordinate(coordinate: int, fitted: int, original: int) -> float:
    pixel = round(coordinate * (fitted - 1) / GRID_MAXIMUM)

    return round(pixel * original / fitted, 3)
