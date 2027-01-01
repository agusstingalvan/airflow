from __future__ import annotations

from runtime import ground
from runtime.host import crop


class PillowGraphics:
    def image_width(self, image: object) -> int:
        """Return the width of a Pillow image in pixels."""
        return int(image.size[0])

    def crop_image(self, image: object, region: tuple[float, float, float, float]) -> object | None:
        """Crop a Pillow image to a pixel rectangle clipped to its bounds."""
        if image is None:
            return None

        width, height = image.size
        left = max(0, min(width, round(region[0])))
        top = max(0, min(height, round(region[1])))
        right = max(left, min(width, round(region[0] + region[2])))
        bottom = max(top, min(height, round(region[1] + region[3])))

        if right <= left or bottom <= top:
            return None

        return image.crop((left, top, right, bottom))


def pointer_picture(image: object, frame: list[float], size: tuple[int, int]) -> object | None:
    """Crop and scale a window image to point size with Pillow."""
    try:
        width, height = _picture_size(size)
        element_frame = [frame[0], frame[1], float(width), float(height)]
        cropped = crop.crop_in_points(image, frame, element_frame, graphics=PillowGraphics())

        if cropped is None:
            return None

        picture = cropped.image.convert("RGB")

        if picture.size != (width, height):
            picture = picture.resize((width, height), _resampling())

        return picture
    except Exception:  # noqa: BLE001  a picture read must never raise
        return None


def pointer_fitted_picture(image: object, frame: list[float], size: tuple[int, int]) -> object | None:
    """Draw the whole window at `size` when the backing matches the point frame."""
    try:
        width, height = _picture_size(size)

        if image is None or not _has_exact_backing(image, frame):
            return None

        picture = image.convert("RGB")

        return picture.resize((width, height), _resampling())
    except Exception:  # noqa: BLE001  a picture read must never raise
        return None


def _has_exact_backing(image: object, frame: object) -> bool:
    if not ground.is_frame(frame) or frame[2] != int(frame[2]) or frame[3] != int(frame[3]):
        return False

    image_width, image_height = image.size
    point_width, point_height = int(frame[2]), int(frame[3])

    if point_width <= 0 or point_height <= 0 or image_width <= 0 or image_height <= 0:
        return False

    if image_width % point_width or image_height % point_height:
        return False

    return image_width // point_width == image_height // point_height


def _picture_size(size: object) -> tuple[int, int]:
    if not isinstance(size, (tuple, list)) or len(size) != 2:
        raise ValueError("picture size needs a width and a height")

    width, height = size

    if not all(isinstance(value, int) and not isinstance(value, bool) and value >= 1
               for value in (width, height)):
        raise ValueError("picture width and height must be positive integers")

    return width, height


def _resampling() -> object:
    from PIL import Image

    return Image.Resampling.LANCZOS
