import pytest

from runtime.snapshot import Snapshot
from tests.accessibility.test_controls import read, window
from tests.wordwait.test_events import PREPARED, REQUEST
from tests.wordwait.test_session import CUE_AT, Page


def _read_stations(status: str, other: tuple[str, ...]) -> Snapshot:
    nodes = window(["button", "first", "second"])
    nodes["button"] = {"AXRole": "AXButton", "AXTitle": "Continue", "AXFrame": [10, 10, 130, 30]}

    for row, top, labels in (("first", 60, ("Station Blue", status)), ("second", 100, other)):
        children = [f"{row}{index}" for index in range(len(labels))]
        nodes[row] = {"AXRole": "AXRow", "AXFrame": [10, top, 600, 30], "AXChildren": children}
        for index, label in enumerate(labels):
            nodes[children[index]] = {"AXRole": "AXStaticText", "AXValue": label,
                                      "AXFrame": [10 + 200 * index, top, 185, 30]}

    snapshot = read(nodes)
    assert len([element for element in snapshot.elements if element.role == "AXRow" and not element.offscreen]) == 2
    assert snapshot.get(1).label == "Continue"
    return snapshot


@pytest.mark.parametrize("other", [
    ("Station Red", "Pending", "West"),
    ("Station Blue", "Pending"),
    ("Station Blue", "Pending", "West"),
], ids=["different-name-three-cells", "duplicate-two-cells", "duplicate-three-cells"])
def test_only_a_unique_visible_station_can_trigger_a_prepared_action(other: tuple[str, ...]) -> None:
    """A visible duplicate still counts when it carries an extra column."""
    def changed(now: float, snapshot: Snapshot) -> Snapshot:
        return _read_stations("Pending" if now < CUE_AT else "Ready", other)

    page = Page(lambda now, ran: "", PREPARED, changed=changed)
    page.ask(REQUEST)

    expected = [] if other[0] == "Station Blue" else ["press #1"]
    assert page.ex.ran == expected
