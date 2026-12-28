import pytest

from runtime.actions import parse_line
from runtime.fast import BRAIN, READY, WAIT
from runtime.safety import classify
from tools.checks.demo import build_router


def lines(text: str, code: str, final: bool = False, quiet_ms: float = 0) -> list[tuple[str, str | tuple[str, ...]]]:
    steps = build_router(code).parse(text, code, final=final, quiet_ms=quiet_ms)
    return [(step.status, step.line or step.recipe) for step in steps]


@pytest.mark.parametrize("text,code,line", [
    ("scroll down three times", "en", "scroll down x3"),
    ("scroll up 5 times", "en", "scroll up x5"),
    ("scroll down twice", "en", "scroll down x2"),
    ("scroll down, three times", "en", "scroll down x3"),
    ("scroll down twenty-five times", "en", "scroll down x25"),
    ("scroll down twenty five times", "en", "scroll down x25"),
    ("scroll down three times please", "en", "scroll down x3"),
    ("bajá tres veces", "es", "scroll down x3"),
    ("bajá treinta y cinco veces", "es", "scroll down x35"),
    ("bajá veinticinco veces", "es", "scroll down x25"),
    ("scrolleá hacia arriba dos veces", "es", "scroll up x2"),
])
def test_a_scroll_said_with_its_count_is_one_counted_line(text: str, code: str, line: str) -> None:
    assert lines(text, code, final=True) == [(READY, line)]
    assert lines(text, code) == [(WAIT, ())]


@pytest.mark.parametrize("text,code,line", [
    ("press tab 3 times", "en", "key tab x3"),
    ("undo twice", "en", "key cmd+z x2"),
    ("press the down arrow four times", "en", "key down x4"),
    ("deshacé dos veces", "es", "key cmd+z x2"),
    ("rehacé tres veces", "es", "key cmd+shift+z x3"),
])
def test_a_key_said_with_its_count_is_one_counted_line(text: str, code: str, line: str) -> None:
    assert lines(text, code, final=True) == [(READY, (line,))]


@pytest.mark.parametrize("text,code,line", [
    ("scroll down once", "en", "scroll down"),
    ("scroll down one time", "en", "scroll down"),
    ("bajá una vez", "es", "scroll down"),
])
def test_a_count_of_one_is_the_plain_line(text: str, code: str, line: str) -> None:
    assert lines(text, code, final=True) == [(READY, line)]


def test_a_count_runs_from_one_to_ninety_nine() -> None:
    assert lines("scroll down 1 times", "en", final=True) == [(READY, "scroll down")]
    assert lines("scroll down 99 times", "en", final=True) == [(READY, "scroll down x99")]
    assert lines("scroll down ninety nine times", "en", final=True) == [(READY, "scroll down x99")]


@pytest.mark.parametrize("text,code", [
    ("scroll down 0 times", "en"),
    ("scroll down zero times", "en"),
    ("scroll down 100 times", "en"),
    ("scroll down 105 times", "en"),
    ("scroll down a hundred times", "en"),
    ("scroll down several times", "en"),
    ("scroll down banana times", "en"),
    ("bajá cero veces", "es"),
    ("bajá cien veces", "es"),
    ("bajá varias veces", "es"),
    ("undo 100 times", "en"),
    ("undo -3 times", "en"),
    ("press tab −3 times", "en"),
    ("scroll down - 3 times", "en"),
    ("scroll down +3 times", "en"),
    ("scroll down .3 times", "en"),
    ("scroll down 20.5 times", "en"),
    ("scroll down 20 5 times", "en"),
    ("bajá 20,5 veces", "es"),
    ("bajá -3 veces", "es"),
])
def test_a_count_the_rules_cannot_run_goes_to_the_planner(text: str, code: str) -> None:
    assert lines(text, code, final=True) == [(BRAIN, ())]
    assert lines(text, code) == [(WAIT, ())]


@pytest.mark.parametrize("text", ["press enter 3 times", "press escape twice", "delete three times", "press space 3 times",
                                  "open notes twice", "send it twice"])
def test_a_line_that_may_not_be_counted_is_left_to_the_planner(text: str) -> None:
    assert lines(text, "en", final=True) == [(BRAIN, ())]


def test_an_oversized_count_is_never_converted_to_an_integer() -> None:
    text = "scroll down " + "9" * 5000 + " times"
    assert lines(text, "en", final=True) == [(BRAIN, ())]
    assert lines(text, "en") == [(WAIT, ())]


@pytest.mark.parametrize("text", ["scroll down three times", "undo twice", "press tab 3 times"])
def test_a_settled_count_can_still_change_before_the_final_transcript(text: str) -> None:
    assert lines(text, "en", quiet_ms=1200) == [(WAIT, ())]


def test_a_count_in_an_earlier_clause_can_still_change() -> None:
    text = "scroll down three times and press tab twice"
    assert lines(text, "en", quiet_ms=1200) == [(WAIT, ()), (WAIT, ())]


def test_a_number_still_being_said_waits_for_its_unit() -> None:
    assert lines("scroll down three", "en") == [(WAIT, ())]
    assert lines("scroll down twenty", "en") == [(WAIT, ())]
    assert lines("press tab 3", "en") == [(WAIT, ())]


def test_a_counted_clause_among_others_keeps_its_own_count() -> None:
    assert lines("scroll down three times and press tab twice", "en", final=True) == [
        (READY, "scroll down x3"), (READY, ("key tab x2",))]


def test_a_command_with_no_count_is_read_as_before() -> None:
    assert lines("scroll down", "en") == [(WAIT, ())]
    assert lines("scroll down", "en", quiet_ms=240) == [(READY, "scroll down")]
    assert lines("scroll down", "en", final=True) == [(READY, "scroll down")]
    assert lines("undo", "en", final=True) == [(READY, ("key cmd+z",))]
    assert lines("press enter", "en", final=True) == [(READY, ("key enter",))]


@pytest.mark.parametrize("keys", ["cmd+z", "tab", "delete", "enter", "cmd+q", "escape"])
def test_a_counted_key_is_classified_like_the_same_key_said_once(keys: str) -> None:
    assert classify(parse_line(f"key {keys} x3"), None) == classify(parse_line(f"key {keys}"), None)
