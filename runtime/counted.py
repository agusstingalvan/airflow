from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from re import Match
from typing import TYPE_CHECKING

from . import lang as L
from .actionpatterns import MOST_TIMES, TIMES
from .commandwords import grown_close_ms
from .phrases import PhraseIndex
from .playback import TOKEN, ends
from .site_catalog import config

if TYPE_CHECKING:
    from .fast import Step

FIRST_TENS = 20
LAST_SINGLE_DIGIT = 9
COUNTABLE_VERBS = ("scroll ", "key ")

Parse = Callable[..., "list[Step]"]
Reparse = Callable[[str], "list[Step]"]


@dataclass(frozen=True)
class CountWords:
    numbers: Mapping[str, int]
    units: frozenset[str]
    adverbs: Mapping[str, int]
    joiners: frozenset[str]
    fillers: PhraseIndex


@lru_cache(maxsize=16)
def count_words(code: str) -> CountWords:
    """The words one language counts with: its identifier numbers and repetition units, and the ones it adds."""
    fast = L.load(code).fast or {}
    counting = fast.get("counting") or {}
    named = {**(fast.get("identifier_numbers") or {}), **(counting.get("numbers") or {})}
    units = [*((fast.get("repetitions") or {}).get("units") or ()), *(counting.get("units") or ())]

    return CountWords(
        numbers={L.fold(str(word)): int(number) for word, number in named.items()},
        units=frozenset(L.fold(str(unit)) for unit in units),
        adverbs={L.fold(str(word)): int(number) for word, number in (counting.get("adverbs") or {}).items()},
        joiners=frozenset(L.fold(str(word)) for word in counting.get("joiners") or ()),
        fillers=PhraseIndex(sorted({tuple(L.fold(str(filler)).split()) for filler in fast.get("fillers") or ()},
                                   key=len, reverse=True)),
    )


def read_count(words: Sequence[str], vocabulary: CountWords) -> tuple[int, int] | None:
    """(how many words say the count, how many times) when the folded words end with one from 1 to 99.

    "three times" and "twenty five times" are counts, so are "once" and "una vez". A number word the pack does
    not know, zero and anything above 99 are not: the planner reads those.
    """
    if not words:
        return None
    if words[-1] in vocabulary.adverbs:
        return _bounded(1, vocabulary.adverbs[words[-1]])
    if words[-1] not in vocabulary.units:
        return None

    number = _number_before(words[:-1], vocabulary)

    return _bounded(number[0] + 1, number[1]) if number else None


def _bounded(width: int, times: int) -> tuple[int, int] | None:
    return (width, times) if 1 <= times <= MOST_TIMES else None


def _value(word: str, vocabulary: CountWords) -> int | None:
    if word.isascii() and word.isdecimal():
        return int(word) if len(word) <= len(str(MOST_TIMES)) else None

    return vocabulary.numbers.get(word)


def _number_before(words: Sequence[str], vocabulary: CountWords) -> tuple[int, int] | None:
    """(how many words, the number) that end these words: "twenty five" is (2, 25), "treinta y cinco" is (3, 35)."""
    if not words or (last := _value(words[-1], vocabulary)) is None:
        return None
    if words[-1].isdecimal() or not 1 <= last <= LAST_SINGLE_DIGIT:
        return 1, last

    before = words[:-1]
    width = 3 if before and before[-1] in vocabulary.joiners else 2
    tens = vocabulary.numbers.get(words[-width]) if len(words) >= width else None
    if tens is not None and tens >= FIRST_TENS and tens % 10 == 0:
        return width, tens + last

    return 1, last


def counted_line(line: str, times: int) -> str:
    """The line said to be done that many times: `scroll down x3`, and the line itself for one."""
    return line if times == 1 else f"{line} x{times}"


def remainder(fired: str, final: str | None) -> str | None:
    """What is left to do of a counted line when a first part of it already ran.

    Return None for unrelated lines, an empty string if already covered, or the missing actions.
    """
    if final is None or not fired.startswith(COUNTABLE_VERBS):
        return None

    done_line, done = _split(fired)
    final_line, times = _split(final)

    if final_line != done_line:
        return None

    return counted_line(final_line, times - done) if times > done else ""


def _split(line: str) -> tuple[str, int]:
    match = TIMES.match(line)

    return (match["what"], int(match["times"])) if match else (line, 1)


def parsed(parse: Parse, text: str, code: str, final: bool, quiet_ms: float, site: str | None,
           **context: object) -> list[Step]:
    """What the router makes of an utterance, where a short command may end with its count.

    Args:
        parse: The router's own reading of some words.
        text: The words heard so far.
        code: The language they are read in.
        final: Whether the speech has ended.
        quiet_ms: How long the person has been quiet.
        site: The site in front, if any.
        context: What else the router reads the whole utterance with.

    Returns:
        The clauses the router found, where one it did not understand may now be `scroll down x3` or `undo x2`.
    """
    steps = parse(text, code, final, quiet_ms, site, **context)
    vocabulary = count_words(code)

    def reparse(words: str) -> list[Step]:
        return parse(words, code, True, grown_close_ms(), site)

    return [_counted(step, vocabulary, final, reparse) for step in steps]


def _plain_count(tokens: Sequence[Match[str]], start: int, end: int) -> bool:
    if start < 1:
        return False

    for index in range(start, end):
        previous, current = tokens[index - 1], tokens[index]
        gap = current.string[previous.end():current.start()]
        if gap.isspace() or (index == start and gap.startswith(",") and gap[1:].isspace()):
            continue
        if gap == "-" and start < index < end - 1 and previous.group().isalpha() and current.group().isalpha():
            continue
        return False

    return True


def _counted(step: Step, vocabulary: CountWords, final: bool, reparse: Reparse) -> Step:
    from .fast import WAIT

    if step.outcome is not None:
        return step

    tokens = list(TOKEN.finditer(step.text))
    folded = [L.fold(token.group()) for token in tokens]
    folded = folded[:len(folded) - ends(folded, vocabulary.fillers)]
    found = read_count(folded, vocabulary)
    if found is None:
        return step

    start = len(folded) - found[0]
    if not _plain_count(tokens, start, len(folded)):
        return step

    resolved = reparse(" ".join(token.group() for token in tokens[:start]))
    if len(resolved) != 1 or resolved[0].outcome is None:
        return step

    lines = resolved[0].recipe or (resolved[0].line,)
    if len(lines) != 1 or lines[0] not in (config().get("counted") or {}).get("lines", ()):
        return step

    if not final:
        return replace(step, status=WAIT)

    said = counted_line(lines[0], found[1])
    if resolved[0].recipe:
        return replace(resolved[0], index=step.index, text=step.text, recipe=(said,), is_early=False)

    return replace(resolved[0], index=step.index, text=step.text, line=said)
