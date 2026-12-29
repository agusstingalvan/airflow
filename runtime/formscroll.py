from __future__ import annotations

from dataclasses import dataclass

from . import target
from .actions import Action
from .background import Ports, verify
from .controls import TEXT_ROLES
from .pageedge import SETTLE_IN_SECONDS
from .result import DONE, FAILED, STOPPED, Result
from .scrollarea import MAX_LEVELS, PAGE_ACTIONS, SCROLL_AREA, ScrollArea
from .snapshot import Element, Snapshot

UNCONFIRMED = "The focused panel did not show the requested movement. Inspect its controls before continuing."


@dataclass(frozen=True)
class Panel:
    field: Element
    area: ScrollArea
    bar: object
    position: verify.Position


def _ancestor(ports: Ports, field: Element, root: object) -> object | None:
    handle = field.handle
    nearest = None
    for _ in range(MAX_LEVELS):
        handle = ports.accessibility.attr_raw(handle, "AXParent")
        if handle is None or handle == root:
            return nearest if handle is not None else None
        if nearest is None and ports.accessibility.attr_raw(handle, "AXRole") == SCROLL_AREA:
            nearest = handle

    return None


def _read(ports: Ports, snapshot: Snapshot, field: Element) -> Panel | None:
    binding = snapshot.binding
    accessibility = ports.accessibility
    if not binding or binding.multiple_pages or not binding.matches(accessibility, snapshot.app["pid"]):
        return None

    if not accessibility.attr_raw(field.handle, "AXFocused"):
        return None

    handle = _ancestor(ports, field, binding.page if binding.page is not None else binding.window)
    if handle is None:
        return None

    bar = accessibility.attr_raw(handle, verify.VERTICAL_SCROLL_BAR)
    position = verify.bar_position(accessibility, bar) if bar is not None else None
    if not position:
        return None

    return Panel(field, ScrollArea(accessibility, handle), bar, position)


def _turn(ports: Ports, snapshot: Snapshot, direction: str) -> bool | None:
    fields = [element for element in snapshot.elements if element.focused and element.role in TEXT_ROLES]
    if len(fields) != 1 or not snapshot.binding or not snapshot.app.get("pid"):
        return None

    field = fields[0]
    if field.secure or field.offscreen or field.handle is None or snapshot.scope or snapshot.context_menu:
        return None

    if snapshot.binding.multiple_pages or not snapshot.binding.matches(ports.accessibility, snapshot.app["pid"]):
        return False
    if not ports.accessibility.attr_raw(field.handle, "AXFocused"):
        return False

    before = _read(ports, snapshot, field)
    if not before:
        return None
    if verify.at_edge(before.position, direction) or ports.should_stop():
        return False

    def changed() -> bool:
        return _read(ports, snapshot, field) != before

    def allowed(bar: object) -> bool:
        return bar == before.bar and not changed() and not ports.should_stop()

    if before.area.request_page(direction):
        verify.until(ports, changed, SETTLE_IN_SECONDS)
    if allowed(before.bar) and before.area.slide(before.position, direction, allowed=allowed):
        verify.until(ports, changed, SETTLE_IN_SECONDS)

    after = _read(ports, snapshot, field)
    if after is None or before.area != after.area or before.bar != after.bar:
        return False

    delta = after.position.value - before.position.value
    return delta > 0 if direction == "down" else delta < 0


def attempt(ports: Ports, snapshot: Snapshot | None, action: Action) -> Result | None:
    """Scroll the bound panel around a focused field without sending it a navigation key."""
    if not snapshot or action.text not in PAGE_ACTIONS or target.is_target_behind(ports.reader):
        return None

    moved = _turn(ports, snapshot, action.text)
    if ports.should_stop():
        return Result(STOPPED, action.line())
    if moved is None:
        return None

    return Result(DONE, action.line()) if moved else Result(FAILED, action.line(), UNCONFIRMED)
