from __future__ import annotations

from ..actions import Action
from ..quoting import quote_field
from .enums import Ending, Mode
from .limits import MOST_CHARACTERS_TOLD, MOST_TEXTS_TOLD
from .threshold import has_operator
from .trap import Outcome

NOT_RUN = "{line}   -> not run"
CAME = {
    Mode.WORDS: "came: {texts}",
    Mode.GONE: "went: {texts}",
    Mode.ENABLED: "can be used now: {texts}",
}
ALREADY = {
    Mode.WORDS: "not waited for: the screen already said {texts}. Name words that only the new text will have",
    Mode.GONE: "not waited for: no text on the screen has those words",
    Mode.ENABLED: "not waited for: it can already be used: {texts}",
}
UNMET = {
    Ending.NEWS: "it has not come, but this did: {texts}",
    Ending.NEVER: "it has not come in {seconds:g} s; what says it may have other words, or be in another section",
    Ending.LOST: "it has not come, and another window or page is in front",
    Ending.UNCLEAR: "cannot verify this condition on the current read. Check the visible labels before trying again",
}
WENT = "it has not come, but other texts went"
GO_ON = "To go on with it and the lines under it, reply only wait"
COMPARISON = (
    'cannot verify this comparison. It needs a unique visible row with one numeric cell or an exact column header and a matching unit. '
    'Check the current value. If still pending, use wait "what must change" alone and reassess on the next view'
)
MET = "condition already met on the initial read at {texts}. Check the current value before deciding whether to act"


def told(action: Action, outcome: Outcome, seconds: float) -> str:
    """The line of the history that says how a wait for words ended."""
    texts = ", ".join(f'"{quote_field(text[:MOST_CHARACTERS_TOLD])}"' for text in outcome.texts[:MOST_TEXTS_TOLD])

    message = _how(action, outcome, bool(texts))

    return f"{action.line()}   -> {message.format(texts=texts, seconds=seconds)}"


def _how(action: Action, outcome: Outcome, has_texts: bool) -> str:
    mode = Mode(action.text or "")
    if mode is Mode.WORDS and any(map(has_operator, action.arguments)):
        if outcome.ending is Ending.UNCLEAR:
            return COMPARISON
        if outcome.ending is Ending.ALREADY:
            return MET
    if outcome.ending in (Ending.LOST, Ending.UNCLEAR):
        return UNMET[outcome.ending]
    if outcome.ending is Ending.CAME:
        return CAME[mode]
    if outcome.ending is Ending.ALREADY:
        return ALREADY[mode]

    return f"{UNMET[outcome.ending] if has_texts or outcome.ending is not Ending.NEWS else WENT}. {GO_ON}"
