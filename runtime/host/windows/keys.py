from __future__ import annotations

from collections.abc import Callable, Mapping

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LWIN = 0x5B

MODIFIER_KEYS: Mapping[str, int] = {
    "cmd": VK_CONTROL,
    "command": VK_CONTROL,
    "ctrl": VK_CONTROL,
    "control": VK_CONTROL,
    "alt": VK_MENU,
    "option": VK_MENU,
    "opt": VK_MENU,
    "shift": VK_SHIFT,
    "win": VK_LWIN,
    "super": VK_LWIN,
    "meta": VK_LWIN,
}

NAMED_KEYS: Mapping[str, int] = {
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "space": 0x20,
    "escape": 0x1B,
    "esc": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "forwarddelete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}

CHARACTER_NAMES: Mapping[str, str] = {
    "plus": "+",
    "equal": "=",
    "equals": "=",
    "minus": "-",
    "hyphen": "-",
    "comma": ",",
    "period": ".",
    "dot": ".",
    "slash": "/",
    "backslash": "\\",
    "semicolon": ";",
    "quote": "'",
    "backtick": "`",
}


class KeyError_(ValueError):
    pass


def press_keys(combo: str, resolve_key: Callable[[str], Mapping[str, object]]) -> list[int]:
    """Return the virtual keys to hold, modifiers first and the main key last.

    Args:
        combo: Key combo such as "cmd+l", "shift+tab" or "plus".
        resolve_key: Native lookup for a single character, returning ok, vk and modifiers.

    Raises:
        KeyError_: The combo is empty or names an unknown modifier or key.
    """
    parts = [part for part in combo.lower().replace(" ", "").split("+") if part]

    if not parts:
        raise KeyError_("empty key combo")

    *modifier_names, key = parts
    key = CHARACTER_NAMES.get(key, key)

    if any(modifier not in MODIFIER_KEYS for modifier in modifier_names):
        raise KeyError_(f"unknown key in {combo!r}")

    modifiers = _unique_modifiers(modifier_names)
    virtual_key, extra_modifiers = _main_key(key, combo, resolve_key)

    for modifier in extra_modifiers:
        if modifier not in modifiers:
            modifiers.append(modifier)

    return [*modifiers, virtual_key]


def _unique_modifiers(modifier_names: list[str]) -> list[int]:
    modifiers: list[int] = []

    for name in modifier_names:
        virtual_key = MODIFIER_KEYS[name]
        if virtual_key not in modifiers:
            modifiers.append(virtual_key)

    return modifiers


def _main_key(
    key: str,
    combo: str,
    resolve_key: Callable[[str], Mapping[str, object]],
) -> tuple[int, list[int]]:
    if key in NAMED_KEYS:
        return NAMED_KEYS[key], []

    if len(key) != 1:
        raise KeyError_(f"unknown key in {combo!r}")

    answer = resolve_key(key)

    if not answer.get("ok"):
        raise KeyError_(f"unknown key in {combo!r}")

    virtual_key = answer.get("vk")

    if isinstance(virtual_key, bool) or not isinstance(virtual_key, int):
        raise KeyError_(f"unknown key in {combo!r}")

    extra_modifiers: list[int] = []

    if answer.get("shift"):
        extra_modifiers.append(VK_SHIFT)

    if answer.get("ctrl"):
        extra_modifiers.append(VK_CONTROL)

    if answer.get("alt"):
        extra_modifiers.append(VK_MENU)

    return virtual_key, extra_modifiers
