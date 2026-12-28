from __future__ import annotations

from dataclasses import dataclass
from math import ceil, floor
from pathlib import Path

from runtime import ground
from runtime.host.crop import clipped_frame
from runtime.pictureencoding import Picture
from runtime.snapshot import Snapshot


@dataclass(frozen=True)
class Frame:
    encoded: str
    width: int
    height: int
    crop: tuple[int, int, int, int]

    def save(self, destination: Path) -> None:
        """Decode and crop only on the writer thread, stripping the browser controls."""
        picture = Picture(self.encoded, 0, self.width, self.height, 0)
        image = picture.image()
        if image is None or image.size != (self.width, self.height):
            raise ValueError("Invalid planner picture")

        with destination.open("xb") as output:
            image.crop(self.crop).save(output, format="JPEG", quality=90)


def page_bounds(snapshot: Snapshot) -> tuple[float, ...]:
    """Return the page rectangle from the same accessibility read."""
    binding = snapshot.binding
    if binding is None or binding.multiple_pages or not ground.is_frame(binding.page_frame):
        return ()

    return binding.page_frame


def page_frame(snapshot: Snapshot, picture: Picture) -> Frame | None:
    """Keep the intersection of the verified page and original picture, in points."""
    geometry = picture.geometry
    page = page_bounds(snapshot)
    if not geometry or not page or picture.has_trail or picture.is_behind_a_menu:
        return None

    visible = clipped_frame(page, geometry.window_frame)
    if not visible or visible[1] <= geometry.window_frame[1]:
        return None

    shown = clipped_frame(visible, geometry.frame)
    if not shown:
        return None

    x, y, width, height = geometry.frame
    if (round(width), round(height)) != (picture.width, picture.height):
        return None

    left, top = shown[0] - x, shown[1] - y
    crop = (ceil(left), ceil(top), floor(left + shown[2]), floor(top + shown[3]))
    if crop[2] <= crop[0] or crop[3] <= crop[1]:
        return None

    return Frame(picture.data_url, picture.width, picture.height, crop)
