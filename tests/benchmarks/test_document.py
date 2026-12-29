from __future__ import annotations

from runtime import axtree, surface
from runtime.session import Session
from runtime.snapshot import Snapshot
from tests.accessibility.test_controls import window
from tests.support.axfakes import CountingAX, FakeReader
from tests.support.longtask_fakes import Hands, Planner


class Browser(FakeReader):
    def front(self) -> dict[str, object]:
        """Return one fake browser process without querying the desktop."""
        return {"pid": 41, "bundle_id": "com.google.Chrome"}


def document() -> Snapshot:
    nodes = window(["address", "status", "page"])
    nodes["address"] = {"AXRole": "AXTextField", "AXTitle": "Location", "AXValue": "secret",
                        "AXFrame": [5, 5, 400, 30]}
    nodes["status"] = {"AXRole": "AXStaticText", "AXValue": "private", "AXFrame": [5, 35, 400, 15]}
    nodes["page"] = {"AXRole": "AXWebArea", "AXURL": "https://example.com/", "AXFrame": [0, 50, 900, 550],
                     "AXChildren": ["control", "text"]}
    nodes["control"] = {"AXRole": "AXButton", "AXTitle": "Go", "AXFrame": [20, 75, 60, 30]}
    nodes["text"] = {"AXRole": "AXStaticText", "AXValue": "Ready", "AXFrame": [20, 120, 120, 20]}
    reader = Browser(CountingAX(nodes))
    session = Session(Planner(["done"]), Hands(), reader, watch_factory=lambda: None)
    assert axtree.capture(reader, menus=False).binding.path == (2,)
    with session.restricted_to(lambda snapshot, action: True):
        return session._read_front(None)


def test_document_scope_keeps_the_page_but_hides_the_address_and_browser_status() -> None:
    snapshot = document()

    assert snapshot.binding.path == (2,)
    assert all(element.in_web for element in snapshot.elements)
    assert snapshot.texts == ["Ready"]
    assert "Go" in snapshot.serialize(values=True)
    assert "secret" not in snapshot.serialize(values=True)


def test_document_scope_supplies_a_page_bound_visual_target_on_a_mixed_page() -> None:
    target = surface.unique(document())

    assert target and target.handle == "page" and target.role == "AXWebArea"
    assert target.frame == [0, 50, 900, 550]
