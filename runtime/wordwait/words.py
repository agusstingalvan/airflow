from __future__ import annotations

import re
from collections.abc import Iterable
from functools import cache

from .. import negation
from ..lang import available, document, fold
from .limits import LEAST_STEM_LETTERS
from .threshold import Threshold, has_operator

_WORD = re.compile(r"\d+(?:[.,:]\d+)*|[^\W_]+")


class AwaitedWords:
    def __init__(self, asked: Iterable[str], language: str) -> None:
        """The words that one text has to have, all of them, whatever their case, accents and simple endings."""
        parts = tuple(part.strip().casefold() for part in asked)
        self._language, text = language, " ".join(parts)
        self._words = tuple(map(_stems, words_of(text)))
        self._is_negated = negation.negates(text, language)
        self.is_comparison = has_operator(text)
        self.column = parts[1] if len(parts) == 3 and has_operator(parts[-1]) else ""
        structured = len(parts) == 2 or bool(self.column)
        self.row = (parts[0], parts[-1]) if structured and all(parts) and not self._is_negated else None
        self.threshold = Threshold.parse(self.row[1]) if self.row and self.is_comparison else None
        self.has_figures = any(character.isdigit() for character in text)

    def __bool__(self) -> bool:
        return bool(self._words)

    def are_in(self, text: str) -> bool:
        """Whether one text has all the words, and does not deny them ("the door did not open")."""
        said = [_stems(word) for word in words_of(text)]
        has_all = bool(self._words) and all(
            any(_are_alike(word, other) for other in said) for word in self._words)

        return has_all and (self._is_negated or not negation.negates(text, self._language))


def words_of(text: str) -> list[str]:
    """The words and the figures of a text, in one case and with no accents."""
    return _WORD.findall(fold(text))


Stems = tuple[frozenset[str], ...]


@cache
def _stems(word: str) -> Stems:
    """What is left of a word without each simple ending of a language, by language."""
    return tuple(frozenset((word, *_without_endings(word, endings))) for endings in _endings())


def _without_endings(word: str, endings: tuple[str, ...]) -> Iterable[str]:
    return (word[:-len(ending)] for ending in endings
            if word.endswith(ending) and len(word) - len(ending) >= LEAST_STEM_LETTERS)


def _are_alike(one: Stems, other: Stems) -> bool:
    return any(not mine.isdisjoint(theirs) for mine, theirs in zip(one, other, strict=True))


@cache
def _endings() -> tuple[tuple[str, ...], ...]:
    listed = ((document(code).get("awaited") or {}).get("endings") or () for code in available())

    return tuple(tuple(fold(ending) for ending in endings) for endings in listed)
