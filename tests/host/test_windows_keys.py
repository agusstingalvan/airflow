from __future__ import annotations

from collections.abc import Mapping

import pytest

from runtime.host.windows.keys import (
    KeyError_,
    NAMED_KEYS,
    press_keys,
    VK_CONTROL,
    VK_LWIN,
    VK_MENU,
    VK_SHIFT,
)


class FakeResolveKey:
    def __init__(self, answers: Mapping[str, Mapping[str, object]]) -> None:
        self.answers = answers
        self.characters: list[str] = []

    def __call__(self, character: str) -> Mapping[str, object]:
        self.characters.append(character)

        return self.answers.get(
            character,
            {"ok": False, "vk": 0, "shift": False, "ctrl": False, "alt": False},
        )


def _resolve(answers: Mapping[str, Mapping[str, object]]) -> FakeResolveKey:
    return FakeResolveKey(answers)


def _char(vk: int, shift: bool = False, ctrl: bool = False, alt: bool = False) -> dict[str, object]:
    return {"ok": True, "vk": vk, "shift": shift, "ctrl": ctrl, "alt": alt}


def test_cmd_l_resolves_the_main_character() -> None:
    resolve = _resolve({"l": _char(0x4C)})

    assert press_keys("cmd+l", resolve) == [VK_CONTROL, 0x4C]


def test_shift_tab_uses_the_named_key_without_resolving_a_character() -> None:
    resolve = _resolve({})

    assert press_keys("shift+tab", resolve) == [VK_SHIFT, 0x09]
    assert resolve.characters == []


def test_enter_is_a_named_key() -> None:
    assert press_keys("enter", _resolve({})) == [0x0D]


def test_character_name_plus_adds_shift_from_the_layout() -> None:
    resolve = _resolve({"+": _char(0xBB, shift=True)})

    assert press_keys("plus", resolve) == [VK_SHIFT, 0xBB]
    assert resolve.characters == ["+"]


def test_explicit_shift_and_layout_shift_are_not_duplicated() -> None:
    resolve = _resolve({"+": _char(0xBB, shift=True)})

    assert press_keys("shift+plus", resolve) == [VK_SHIFT, 0xBB]


def test_duplicate_control_aliases_are_not_duplicated() -> None:
    resolve = _resolve({"a": _char(0x41)})

    assert press_keys("cmd+ctrl+a", resolve) == [VK_CONTROL, 0x41]


@pytest.mark.parametrize(
    ("combo", "expected"),
    [
        ("command+x", [VK_CONTROL, 0x58]),
        ("control+x", [VK_CONTROL, 0x58]),
        ("option+x", [VK_MENU, 0x58]),
        ("opt+x", [VK_MENU, 0x58]),
        ("alt+x", [VK_MENU, 0x58]),
        ("win+x", [VK_LWIN, 0x58]),
        ("super+x", [VK_LWIN, 0x58]),
        ("meta+x", [VK_LWIN, 0x58]),
    ],
)
def test_modifier_aliases_map_to_their_virtual_keys(combo: str, expected: list[int]) -> None:
    resolve = _resolve({"x": _char(0x58)})

    assert press_keys(combo, resolve) == expected


@pytest.mark.parametrize(
    ("name", "character"),
    [
        ("equal", "="),
        ("equals", "="),
        ("minus", "-"),
        ("hyphen", "-"),
        ("comma", ","),
        ("period", "."),
        ("dot", "."),
        ("slash", "/"),
        ("backslash", "\\"),
        ("semicolon", ";"),
        ("quote", "'"),
        ("backtick", "`"),
    ],
)
def test_character_names_map_to_their_characters(name: str, character: str) -> None:
    resolve = _resolve({character: _char(0x42)})

    assert press_keys(name, resolve) == [0x42]


def test_layout_modifiers_are_added_in_order_without_duplicates() -> None:
    resolve = _resolve({"x": _char(0x58, shift=True, ctrl=True, alt=True)})

    assert press_keys("x", resolve) == [VK_SHIFT, VK_CONTROL, VK_MENU, 0x58]
    assert press_keys("alt+x", resolve) == [VK_MENU, VK_SHIFT, VK_CONTROL, 0x58]


def test_named_keys_cover_the_required_names() -> None:
    assert NAMED_KEYS["return"] == 0x0D
    assert NAMED_KEYS["esc"] == 0x1B
    assert NAMED_KEYS["forwarddelete"] == 0x2E
    assert NAMED_KEYS["pagedown"] == 0x22
    assert NAMED_KEYS["left"] == 0x25
    assert NAMED_KEYS["f12"] == 0x7B


@pytest.mark.parametrize("combo", ["", "  ", "+++"])
def test_empty_combo_is_rejected(combo: str) -> None:
    with pytest.raises(KeyError_):
        press_keys(combo, _resolve({}))


def test_unknown_modifier_is_rejected() -> None:
    with pytest.raises(KeyError_):
        press_keys("hyper+a", _resolve({"a": _char(0x41)}))


@pytest.mark.parametrize("combo", ["notakey", "f13"])
def test_unknown_key_is_rejected(combo: str) -> None:
    with pytest.raises(KeyError_):
        press_keys(combo, _resolve({}))


def test_resolver_reporting_failure_is_rejected() -> None:
    resolve = _resolve({"@": {"ok": False, "vk": 0, "shift": False, "ctrl": False, "alt": False}})

    with pytest.raises(KeyError_):
        press_keys("cmd+@", resolve)


def test_resolver_without_integer_vk_is_rejected() -> None:
    resolve = _resolve({"a": {"ok": True, "vk": "0x41", "shift": False, "ctrl": False, "alt": False}})

    with pytest.raises(KeyError_):
        press_keys("a", resolve)
