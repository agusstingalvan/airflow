from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from benchmark.dialogs import build_dialogs
from benchmark.pointer_models_local import LoadOptions
from benchmark.pointer_models_profiles import PointerProfile
from benchmark.pointer_models_run import BenchmarkSetup, run_benchmark
from benchmark.pointer_models_schema import ModelSpec
from benchmark.ril import parse_click

MODEL = "fengye404/FlashCUA-Qwen3.5-2B"
SCENE_SIZE = (1024, 640)


def test_clicks_are_rounded_to_fitted_pixels_before_projecting_to_the_original_scene() -> None:
    assert parse_click("«click!0,999»", SCENE_SIZE, SCENE_SIZE) == (0.0, 639.0)
    assert parse_click("«click!500,499»", (640, 400), SCENE_SIZE) == (512.0, 318.4)
    assert parse_click("«click!998,999»", (768, 480), SCENE_SIZE) == (1021.333, 638.667)


@pytest.mark.parametrize("answer", [
    None, 123, ["«click!1,2»"], {"x": 1, "y": 2}, b"click!1,2", "", "[1,2]", '{"x":1,"y":2}',
    "click!1,2", "«click!1,2", "«click!1,»", "«click!1,2»«click!3,4»", "«click!1,2» done",
    "<think></think>«click!1,2»", "prefix «click!1,2»", "«double!1,2»", "«move!1,2»",
    "«click!1000,0»", "«click!0,1000»", "«click!-1,0»", "«click!0,1.5»", "«click!１,2»", "«click!1,٢»",
])
def test_only_one_complete_click_with_ascii_coordinates_is_accepted(answer: object) -> None:
    assert parse_click(answer, (640, 400), SCENE_SIZE) is None


class CornerPointer:
    def load(self, directory: Path, profile: PointerProfile, options: LoadOptions) -> CornerPointer:
        """Supply a local stand-in without reading weights."""
        return self

    def ask(self, picture: Image.Image, target: str) -> str:
        """Point at the last pixel of the fitted picture."""
        return "«click!999,999»"


def test_the_experimental_pointer_reports_the_fitted_corner_in_original_dialog_pixels(tmp_path: Path) -> None:
    setup = BenchmarkSetup(models=(ModelSpec(MODEL, tmp_path),), scenes=build_dialogs(), runs=1, warm_up_runs=0,
                           options=LoadOptions(side=640), loader=CornerPointer())

    summary = run_benchmark(setup).models[MODEL]

    assert summary.is_experimental
    assert summary.attempts == 18 and summary.invalid_answers == 0
    assert all(case.last_predicted_point == (1022.4, 638.4) for case in summary.cases)
