from __future__ import annotations

import pytest

from runtime.fast import READY, WAIT, Router, Step

PARTIAL_WORDS = ("go to bbc", "go to bbc dot", "go to bbc dot co", "go to bbc dot co dot")


def _router() -> Router:
    return Router(apps_index=lambda: {}, apps_resolve=lambda *_, **__: None, is_folder=lambda _: True)


def _partial(text: str, quiet_ms: float = 0.0) -> Step:
    return _router().parse(text, "en", final=False, quiet_ms=quiet_ms)[0]


def test_a_site_with_another_address_waits_for_the_rest_of_what_is_being_said() -> None:
    assert [_partial(text).status for text in PARTIAL_WORDS] == [WAIT] * len(PARTIAL_WORDS)
    assert _partial("go to bbc dot co dot uk").status == WAIT


@pytest.mark.parametrize("quiet_ms", [160, 600])
@pytest.mark.parametrize(("code", "text"), [
    ("en", "go to bbc"), ("en", "go to bbc dot co"), ("en", "go to bbc.co"),
    ("es", "abrí bbc"), ("es", "abrí bbc punto co"), ("es", "abrí bbc.co"),
    ("en", "go to www dot bbc dot co"), ("es", "abrí www.bbc.co"),
])
def test_a_pause_inside_an_alternative_host_keeps_waiting(code: str, text: str, quiet_ms: int) -> None:
    step, = _router().parse(text, code, final=False, quiet_ms=quiet_ms)

    assert (step.status, step.line) == (WAIT, None)


def test_a_shorter_name_still_opens_when_its_clause_ends() -> None:
    short, = _router().parse("go to bbc", "en", final=True)
    domain, = _router().parse("go to bbc dot co", "en", final=True)
    first, _ = _router().parse("go to bbc and open github", "en", final=False)

    assert short.line == first.line == 'open_url "https://www.bbc.com"'
    assert domain.line == 'open_url "https://bbc.co"'


def test_the_address_said_whole_is_the_only_one_opened() -> None:
    step, = _router().parse("go to bbc dot co dot uk", "en", final=True)

    assert (step.status, step.line) == (READY, 'open_url "https://bbc.co.uk"')


def test_a_site_with_one_address_still_opens_at_its_last_word() -> None:
    step = _partial("go to github")

    assert (step.status, step.line) == (READY, 'open_url "https://github.com"')
