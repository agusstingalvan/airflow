from __future__ import annotations

import sys
from collections.abc import Callable

from . import layout
from .host.events import MODS
from .layout import KEYCODES, Stroke


class UnknownKeyError(ValueError):
    pass


def key_error_class(platform: str | None = None) -> type[ValueError]:
    """The exception class raised for an unknown key combo on `platform`."""
    current = sys.platform if platform is None else platform
    if current == "win32":
        from .host.windows.keys import KeyError_ as WindowsKeyError
        return WindowsKeyError
    return UnknownKeyError


KeyError_ = key_error_class()


def parse_combo_parts(combo: str) -> tuple[str, list[str]]:
    """Split a combo into its key and its modifiers."""
    parts = [part for part in combo.lower().replace(" ", "").split("+") if part]
    if not parts:
        raise KeyError_("empty key combo")

    *modifiers, key = parts
    key = layout.CHARACTER_NAMES.get(key, key)
    if any(modifier not in MODS for modifier in modifiers):
        raise KeyError_(f"unknown key in {combo!r}")

    return key, modifiers


def parse_combo(combo: str) -> tuple[int, list[str]]:
    """Return a combo's US key code and modifiers."""
    key, modifiers = parse_combo_parts(combo)
    if key not in KEYCODES:
        raise KeyError_(f"unknown key in {combo!r}")

    return KEYCODES[key], modifiers


def resolve_combo(combo: str, hardware: bool,
                  resolve_character: Callable[[str], Stroke | None]) -> Stroke:
    """Resolve a combo into a physical stroke for the selected input mode."""
    key, modifiers = parse_combo_parts(combo)
    if hardware and key in layout.SHIFTED:
        return Stroke(KEYCODES[layout.SHIFTED[key]], (*modifiers, "shift"))
    if hardware or len(key) > 1:
        if key not in KEYCODES:
            raise KeyError_(f"unknown key in {combo!r}")

        return Stroke(KEYCODES[key], tuple(modifiers))

    stroke = resolve_character(key)
    if stroke is None:
        raise KeyError_(f"unknown key {key!r}")

    held = tuple(modifiers) + tuple(modifier for modifier in stroke.modifiers if modifier not in modifiers)

    return Stroke(stroke.keycode, held)
