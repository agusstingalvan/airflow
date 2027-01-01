from __future__ import annotations

import base64
import inspect

from runtime.host import base
from runtime.host.windows.geometry import Desktop, Monitor
from runtime.host.windows.pixels import WindowsPixels


class FakeTransport:
    def __init__(self, answers: dict[str, object] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.answers = answers if answers is not None else {}

    def call(self, operation: str, payload: dict[str, object]) -> object:
        self.calls.append((operation, payload))
        answer = self.answers.get(operation)

        if callable(answer):
            return answer(payload)

        return answer


def _desktop() -> Desktop:
    virtual = (-1920.0, -1080.0, 3840.0, 2160.0)
    return Desktop(
        monitors=(Monitor(rect=virtual, work=virtual, scale=2.0, primary=True),),
        virtual=virtual,
        scale=2.0,
    )


def _bgra_pixels(width: int, height: int, pixel: bytes = b"\x0a\x14\x1e\xff") -> bytes:
    return pixel * (width * height)


def _grab_answer(width: int, height: int, pixels: bytes | None = None) -> dict[str, object]:
    raw = pixels if pixels is not None else _bgra_pixels(width, height)
    return {"width": width, "height": height, "bgra": base64.b64encode(raw).decode("ascii")}


def _image(width: int, height: int) -> object:
    from PIL import Image

    return Image.new("RGB", (width, height), (10, 20, 30))


def _parameters(method: object) -> list[tuple[str, object, object, object]]:
    parameters = list(inspect.signature(method).parameters.values())

    if parameters and parameters[0].name == "self":
        parameters = parameters[1:]

    return [(parameter.name, parameter.kind, parameter.default, parameter.annotation)
            for parameter in parameters]


def test_windows_pixels_matches_every_protocol_signature() -> None:
    pixels = WindowsPixels()

    for name in ("available", "window_of", "grab", "grab_window", "read_text", "recognize_lines",
                 "pointer_picture", "pointer_fitted_picture"):
        assert _parameters(getattr(pixels, name)) == _parameters(getattr(base.Pixels, name))


def test_window_of_maps_the_window_and_converts_the_frame_to_points() -> None:
    transport = FakeTransport({"pixels.window": {"window": 7, "frame": [-1900, -1040, 8, 6]}})
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    selected = pixels.window_of(42)

    assert selected == (7, [10.0, 20.0, 4.0, 3.0])
    assert transport.calls == [("pixels.window", {"pid": 42})]
    assert pixels.available() is True


def test_window_of_rejects_invalid_pids_and_malformed_answers() -> None:
    transport = FakeTransport({"pixels.window": {"window": "seven", "frame": [0, 0, 8, 6]}})
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    assert pixels.window_of(True) is None
    assert pixels.window_of(0) is None
    assert pixels.window_of("42") is None
    assert pixels.window_of(42) is None
    assert transport.calls == [("pixels.window", {"pid": 42})]


def test_grab_returns_a_pil_image_and_the_point_frame() -> None:
    transport = FakeTransport({
        "pixels.window": {"window": 7, "frame": [-1900, -1040, 8, 6]},
        "pixels.grab": _grab_answer(8, 6),
    })
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    image, frame = pixels.grab(42)

    assert image.size == (8, 6)
    assert image.mode == "RGB"
    assert image.getpixel((0, 0)) == (30, 20, 10)
    assert frame == [10.0, 20.0, 4.0, 3.0]
    assert transport.calls[-1] == ("pixels.grab", {"window": 7})


def test_grab_without_a_window_returns_none() -> None:
    transport = FakeTransport({"pixels.window": None})
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    assert pixels.grab(42) == (None, None)
    assert pixels.grab_window(7) is None


def test_grab_window_crops_only_the_requested_part_in_points() -> None:
    transport = FakeTransport({
        "pixels.frame": {"frame": [-1900, -1040, 8, 6]},
        "pixels.grab": _grab_answer(8, 6),
    })
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    image = pixels.grab_window(7, [11.0, 21.0, 2.0, 1.0])

    assert image.size == (4, 2)
    assert transport.calls[0] == ("pixels.frame", {"window": 7})
    assert transport.calls[1] == ("pixels.grab", {"window": 7})


def test_grab_window_refreshes_the_frame_after_the_window_moves() -> None:
    frames = iter([
        {"frame": [-1900, -1040, 8, 6]},
        {"frame": [-1890, -1040, 8, 6]},
    ])
    transport = FakeTransport({
        "pixels.window": {"window": 7, "frame": [-1900, -1040, 8, 6]},
        "pixels.frame": lambda _payload: next(frames),
        "pixels.grab": _grab_answer(8, 6),
    })
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())
    pixels.window_of(42)

    first = pixels.grab_window(7, [11.0, 21.0, 2.0, 1.0])
    moved = pixels.grab_window(7, [16.0, 21.0, 2.0, 1.0])

    assert first.size == (4, 2)
    assert moved.size == (4, 2)
    assert [call for call in transport.calls if call[0] == "pixels.frame"] == [
        ("pixels.frame", {"window": 7}),
        ("pixels.frame", {"window": 7}),
    ]


def test_grab_window_reads_the_frame_when_no_window_was_selected_first() -> None:
    transport = FakeTransport({
        "pixels.frame": {"frame": [-1900, -1040, 8, 6]},
        "pixels.grab": _grab_answer(8, 6),
    })
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    image = pixels.grab_window(7, [11.0, 21.0, 2.0, 1.0])

    assert image.size == (4, 2)
    assert transport.calls[0] == ("pixels.frame", {"window": 7})
    assert transport.calls[1] == ("pixels.grab", {"window": 7})


def test_grab_window_rejects_invalid_windows_and_grab_answers() -> None:
    transport = FakeTransport({"pixels.grab": {"width": 8, "height": 6, "bgra": "not base64!"}})
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    assert pixels.grab_window(0) is None
    assert pixels.grab_window(True) is None
    assert pixels.grab_window(7) is None
    assert transport.calls == [("pixels.grab", {"window": 7})]


def test_read_text_sends_bgra_and_returns_the_lines() -> None:
    transport = FakeTransport({
        "pixels.ocr": {"lines": [{"text": "Send", "box": [0.1, 0.2, 0.3, 0.4]}]},
    })
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    lines = pixels.read_text(_image(2, 1))

    assert lines == [("Send", [0.1, 0.2, 0.3, 0.4])]
    operation, payload = transport.calls[0]
    assert operation == "pixels.ocr"
    assert payload["width"] == 2 and payload["height"] == 1
    assert base64.b64decode(str(payload["bgra"])) == b"\x1e\x14\x0a\xff" * 2


def test_recognize_lines_sends_the_encoded_bytes() -> None:
    encoded = b"\x89PNG\r\n\x1a\nimage"
    transport = FakeTransport({
        "pixels.ocr_encoded": {"lines": [{"text": "Save", "box": [0.0, 0.5, 0.25, 0.1]}]},
    })
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    lines = pixels.recognize_lines(encoded)

    assert lines == [("Save", [0.0, 0.5, 0.25, 0.1])]
    assert transport.calls == [
        ("pixels.ocr_encoded", {"data": base64.b64encode(encoded).decode("ascii")}),
    ]


def test_pointer_picture_crops_and_scales_the_window_to_point_size() -> None:
    pixels = WindowsPixels(bridge=FakeTransport(), desktop=_desktop())

    picture = pixels.pointer_picture(_image(20, 10), [0.0, 0.0, 10.0, 5.0], (5, 3))

    assert picture.size == (5, 3)
    assert picture.mode == "RGB"
    assert picture.getpixel((0, 0)) == (10, 20, 30)


def test_pointer_fitted_picture_requires_an_exact_backing_and_whole_points() -> None:
    pixels = WindowsPixels(bridge=FakeTransport(), desktop=_desktop())

    picture = pixels.pointer_fitted_picture(_image(20, 10), [0.0, 0.0, 10.0, 5.0], (5, 3))

    assert picture.size == (5, 3)
    assert pixels.pointer_fitted_picture(_image(20, 10), [0.0, 0.0, 10.0, 4.0], (5, 3)) is None
    assert pixels.pointer_fitted_picture(_image(20, 10), [0.0, 0.0, 10.5, 5.0], (5, 3)) is None
    assert pixels.pointer_fitted_picture(None, [0.0, 0.0, 10.0, 5.0], (5, 3)) is None


def test_bridge_errors_return_empty_results() -> None:
    def fail(_payload: dict[str, object]) -> object:
        raise OSError("bridge unavailable")

    transport = FakeTransport({
        "pixels.window": fail,
        "pixels.frame": fail,
        "pixels.grab": fail,
        "pixels.ocr": fail,
        "pixels.ocr_encoded": fail,
    })
    pixels = WindowsPixels(bridge=transport, desktop=_desktop())

    assert pixels.window_of(42) is None
    assert pixels.grab(42) == (None, None)
    assert pixels.grab_window(7) is None
    assert pixels.grab_window(7, [0.0, 0.0, 1.0, 1.0]) is None
    assert pixels.read_text(_image(2, 1)) == []
    assert pixels.recognize_lines(b"image") == []
    assert pixels.pointer_picture("not an image", [0.0, 0.0, 10.0, 5.0], (5, 3)) is None
    assert pixels.pointer_picture(_image(20, 10), [], (5, 3)) is None
    assert pixels.pointer_fitted_picture(_image(20, 10), [0.0, 0.0, 10.0, 5.0], (0, 3)) is None
