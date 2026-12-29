import pytest

from runtime import negation


@pytest.mark.parametrize(("text", "code"), [
    ("Find all records no longer visible. Stop when the list is empty.", "en"),
    ("Show all messages but don't scroll. Stop if the inbox is empty.", "en"),
    ("Buscá las entradas que ya no aparecen. Frená cuando la lista está vacía.", "es"),
    ("Buscar las entradas que ya no aparecen. Avisar si la carpeta está vacía.", "es"),
])
def test_a_state_condition_does_not_order_an_action(text: str, code: str) -> None:
    """Keep the whole request for planning and continue holding speculative actions."""
    assert negation.guard(text, code).holds
    assert negation.should_wait(text, code)
    assert negation.asks_within_limits(text, code)


@pytest.mark.parametrize(("text", "code"), [
    ("Find all records no longer visible. Empty the folder.", "en"),
    ("Find all records no longer visible. Stop when the list is: empty.", "en"),
    ("Find all records no longer visible. Stop when the list is 'empty'.", "en"),
    ("Find all records no longer visible. Stop when the list is empty now.", "en"),
    ("Find all records no longer visible. Stop when the list is empty. Send it.", "en"),
    ("Find all records no longer visible. Delete when the list is empty.", "en"),
    ("Find all records no longer visible. Stop when the list is empty and pay.", "en"),
    ("Find the record but don't send it. Stop when the list is empty.", "en"),
    ("Don't open the window. Stop when the list is empty.", "en"),
    ("Find the record. No, stop when the list is empty.", "en"),
    ("Buscá las entradas que ya no aparecen. Vaciá la carpeta.", "es"),
    ("Buscá las entradas que ya no aparecen. Avisá si la carpeta está vacía y pagá.", "es"),
    ("Buscá las entradas que ya no aparecen. Borrá si la carpeta está vacía.", "es"),
    ("Buscá las entradas pero no las mandes. Frená cuando la lista está vacía.", "es"),
])
def test_ambiguous_or_risky_clauses_still_block_planning(text: str, code: str) -> None:
    """Never exempt a risk elsewhere, punctuation, a retraction or a bare prohibition."""
    assert negation.guard(text, code).holds
    assert not negation.asks_within_limits(text, code)
