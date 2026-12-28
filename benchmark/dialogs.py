from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageFont

from benchmark.pointer_models_scenes import GroundTruthTarget, SyntheticScene
from benchmark.screenprobe.drawing import BUTTON_RADIUS, Box, Button, Font, draw_button, load_font

LABELS_FILE = Path(__file__).with_suffix(".yaml")
SIZE = (1024, 640)
PANEL_SIZE = (538, 296)
INK = (25, 43, 70)
BUTTON_FILL = (224, 233, 246)
PRIMARY_FILL = (21, 77, 175)
WHITE = (255, 255, 255)
ROW_TOPS = (100, 152)
BUTTON_BOXES: tuple[Box, ...] = (
    *((left, top, left + 114, top + 30) for top in ROW_TOPS for left in (151, 274, 397)),
    (26, 239, 110, 271), (280, 239, 392, 271), (400, 239, 512, 271),
)


@dataclass(frozen=True)
class _Layout:
    pair: str
    language: str
    origin: tuple[int, int]
    targets: tuple[int, int, int]


LAYOUTS = (
    _Layout("save", "en", (294, 128), (1, 5, 7)),
    _Layout("save", "es", (156, 224), (0, 4, 8)),
    _Layout("delete", "en", (130, 102), (2, 3, 8)),
    _Layout("delete", "es", (346, 202), (1, 5, 7)),
    _Layout("export", "en", (368, 84), (0, 4, 6)),
    _Layout("export", "es", (216, 258), (2, 3, 6)),
)


@dataclass(frozen=True)
class _Labels:
    title: str
    message: str
    rows: tuple[str, ...]
    buttons: tuple[str, ...]


def _read_labels(document: object, layout: _Layout) -> _Labels:
    language = document.get(layout.language) if isinstance(document, dict) else None
    dialog = language.get(layout.pair) if isinstance(language, dict) else None
    if not isinstance(dialog, dict):
        raise ValueError(f"Missing dialog for {layout.pair} in {layout.language}")

    title, message = dialog.get("title"), dialog.get("message")
    rows, buttons = dialog.get("rows"), dialog.get("buttons")
    if not isinstance(rows, list) or len(rows) != len(ROW_TOPS):
        raise ValueError("Each dialog needs a label for each row")
    if not isinstance(buttons, list) or len(buttons) != len(BUTTON_BOXES):
        raise ValueError("Each dialog needs a label for each button")

    words = (title, message, *rows, *buttons)
    if not all(isinstance(text, str) and text.strip() and text.isascii() and text.isprintable() for text in words):
        raise ValueError("The default font needs printable ASCII labels")
    if len({text.casefold() for text in words}) != len(words):
        raise ValueError("Dialog labels must be unique")

    return _Labels(title, message, tuple(rows), tuple(buttons))


def _draw_control(pen: ImageDraw.ImageDraw, button: Button, font: Font) -> None:
    left, top, right, bottom = button.box
    x, y, end_x, end_y = pen.textbbox((0, 0), button.text, font=font)
    if end_x - x >= right - left or end_y - y >= bottom - top:
        raise ValueError(f"Button text does not fit: {button.text}")

    if isinstance(font, ImageFont.FreeTypeFont):
        draw_button(pen, button, font)
        return

    # Pillow 10.0's bitmap font ignores the center anchor.
    pen.rounded_rectangle(button.box, BUTTON_RADIUS, fill=button.fill)
    origin = (left + right - x - end_x) // 2, (top + bottom - y - end_y) // 2
    pen.text(origin, button.text, font=font, fill=button.ink)


def _draw_panel(labels: _Labels) -> Image.Image:
    panel = Image.new("RGB", PANEL_SIZE, WHITE)
    pen = ImageDraw.Draw(panel)
    font = load_font(size=14)
    pen.text((26, 33), labels.title, font=load_font(size=21), fill=INK, anchor="lm")
    pen.text((26, 66), labels.message, font=font, fill=INK, anchor="lm")
    for top, label in zip(ROW_TOPS, labels.rows, strict=True):
        pen.text((26, top + 15), label, font=font, fill=INK, anchor="lm")

    pen.line((24, 214, 514, 214), fill=BUTTON_FILL)
    for box, text in zip(BUTTON_BOXES, labels.buttons, strict=True):
        fill, ink = (PRIMARY_FILL, WHITE) if box == BUTTON_BOXES[-1] else (BUTTON_FILL, INK)
        _draw_control(pen, Button(box, text, fill, ink), font)

    return panel


def _scene(layout: _Layout, labels: _Labels) -> SyntheticScene:
    image = Image.new("RGB", SIZE, (196, 204, 217))
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, 186, SIZE[1]), fill=(165, 180, 201))
    pen.rectangle((0, 0, SIZE[0], 54), fill=(218, 224, 233))
    image.paste(_draw_panel(labels), layout.origin)

    across, down = layout.origin
    targets = []
    for index in layout.targets:
        left, top, right, bottom = BUTTON_BOXES[index]
        frame = (across + left, down + top, right - left, bottom - top)
        targets.append(GroundTruthTarget(labels.buttons[index], frame))

    return SyntheticScene(f"{layout.pair}-{layout.language}", layout.pair, layout.language,
                          image, SIZE[0], SIZE[1], tuple(targets))


def build_dialogs(path: Path = LABELS_FILE) -> tuple[SyntheticScene, ...]:
    """Draw paired English and Spanish dialogs with three targets among nine buttons each."""
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ValueError(f"Cannot read dialog labels from {path}") from error

    return tuple(_scene(layout, _read_labels(document, layout)) for layout in LAYOUTS)
