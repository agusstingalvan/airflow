from __future__ import annotations

from dataclasses import dataclass

from ..sightings import APPEARED, changes, wording
from ..snapshot import Element, Snapshot
from .enums import Mode
from .words import AwaitedWords

MENU_KIND = "menu"


@dataclass(frozen=True)
class Said:
    texts: frozenset[str]            # what the window says, the names of its controls too
    enabled: frozenset[str]          # the names of the controls that can be used

    rows: frozenset[str] = frozenset()

    @classmethod
    def by(cls, snapshot: Snapshot, mode: Mode) -> Said:
        """What one read of the window says. What a field holds is no text of it."""
        shown = [element for element in snapshot.elements if _is_shown(element, mode)]

        return cls(frozenset((*(snapshot.whole_texts or snapshot.texts), *(element.label for element in shown))) - {""},
                   frozenset(element.label for element in shown if element.enabled) - {""},
                   frozenset(f"{name} {state}" for name, state in snapshot.status_rows))

    def with_words(self, words: AwaitedWords, mode: Mode) -> list[str]:
        """The texts that have all the words, in the same order on every read."""
        return sorted(text for text in (self.enabled if mode is Mode.ENABLED else self.texts) if words.are_in(text))

    def came_since(self, before: Said) -> list[str]:
        """What it says that an earlier read did not, but for the figures that go on changing."""
        labels = _of_one_kind(changes(before.texts, self.texts), is_new=True)
        enabled = _of_one_kind(changes(before.enabled, self.enabled), is_new=True)
        rows = _of_one_kind(changes(before.rows, self.rows), is_new=True)
        return list(dict.fromkeys((*rows, *labels, *enabled)))

    def went_since(self, before: Said) -> list[str]:
        """What an earlier read said and this one does not."""
        return _of_one_kind(changes(before.texts, self.texts), is_new=False)


def are_new(texts: list[str], before: list[str], words: AwaitedWords) -> list[str]:
    """The texts with the words that are not one of before with another figure, unless a figure is what is awaited."""
    if words.has_figures:
        return [text for text in texts if text not in before]

    known = {wording(text) for text in before}

    return [text for text in texts if wording(text) not in known]


def _of_one_kind(changed: list[tuple[str, str]], *, is_new: bool) -> list[str]:
    return [text for change, text in changed if (change == APPEARED) is is_new]


def _is_shown(element: Element, mode: Mode) -> bool:
    if mode is Mode.WORDS and element.child_derived and element.role in ("AXRow", "AXListItem"):
        return False
    return not (element.offscreen or element.secure or element.seen or element.kind == MENU_KIND)
