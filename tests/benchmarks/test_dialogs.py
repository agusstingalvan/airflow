from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from benchmark.dialogs import LABELS_FILE, build_dialogs
from benchmark.pointer_models import main
from benchmark.pointer_models_local import LoadOptions, fit_to_side
from benchmark.pointer_models_profiles import PointerProfile
from benchmark.pointer_models_run import BenchmarkSetup
from benchmark.pointer_models_scenes import SyntheticScene, build_scenes, validate_scenes
from benchmark.pointer_models_schema import ModelSpec

MODEL = "inclusionAI/UI-Venus-1.5-2B"


class CenterPointer:
    def __init__(self, scenes: tuple[SyntheticScene, ...]) -> None:
        self.targets = iter(target for scene in scenes for target in scene.targets)
        self.sizes: list[tuple[int, int]] = []

    def load(self, directory: Path, profile: PointerProfile, options: LoadOptions) -> CenterPointer:
        """Use the requested resolution and answer grid without loading weights."""
        self.side, self.grid = options.side, profile.grid

        return self

    def ask(self, picture: Image.Image, target: str) -> str:
        """Record the fitted dimensions and predict the center on the model grid."""
        self.sizes.append(fit_to_side(picture, self.side).size)
        expected = next(self.targets)
        assert target == expected.label
        left, top, width, height = expected.frame

        return json.dumps([(left + width / 2) * self.grid[0] / picture.width,
                           (top + height / 2) * self.grid[1] / picture.height])


def test_six_dialogs_each_have_three_distinct_targets_in_the_original_window() -> None:
    scenes = build_dialogs()

    validate_scenes(scenes)

    assert len(scenes) == 6
    for scene in scenes:
        assert scene.image.size == (1024, 640)
        assert len(scene.targets) == len({target.frame for target in scene.targets}) == 3


@pytest.mark.parametrize("selection", [
    ([], (640, 400)),
    (["--dialogs", "--side", "1024"], (1024, 640)),
    (["--dialogs", "--side", "768"], (768, 480)),
    (["--dialogs", "--side", "640"], (640, 400)),
])
def test_the_cli_fits_the_selected_scenes_but_scores_in_original_pixels(
    selection: tuple[list[str], tuple[int, int]], tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    arguments, fitted_size = selection
    scenes = build_dialogs() if "--dialogs" in arguments else build_scenes()
    pointer = CenterPointer(scenes)
    setup = BenchmarkSetup(models=(ModelSpec(MODEL, tmp_path),), runs=1, warm_up_runs=0, loader=pointer)

    status = main(arguments, setup=setup)

    assert status == 0
    summary = json.loads(capsys.readouterr().out)
    assert {(scene["width"], scene["height"]) for scene in summary["scenes"]} == {scenes[0].image.size}
    assert pointer.sizes == [fitted_size] * 18
    assert summary["models"][MODEL]["hits"] == 18
    assert all(case["last_distance_pixels"] == 0 for case in summary["models"][MODEL]["cases"])


def test_dialogs_reject_a_missing_label_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Cannot read dialog labels"):
        build_dialogs(tmp_path / "missing.yaml")


def test_dialogs_reject_two_buttons_with_the_same_name(tmp_path: Path) -> None:
    labels = tmp_path / "duplicates.yaml"
    original = LABELS_FILE.read_text(encoding="utf-8")
    labels.write_text(original.replace("Team drive", "Cloud", 1), encoding="utf-8")

    with pytest.raises(ValueError, match="unique"):
        build_dialogs(labels)
