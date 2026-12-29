from __future__ import annotations

from dataclasses import replace

from vendor.opendive.mac.tree import frame_of

from . import axtree, ground, surface, target
from .binding import EVERY_CHILD, Binding
from .host.crop import clipped_frame
from .picturebudget import PictureContext
from .picturescreen import PictureScreen
from .snapshot import Element, Snapshot

STRUCTURE = ("_ax", "frame", "offscreen", "subrole", EVERY_CHILD)
FRAME_ATTRIBUTES = ["AXFrame", "AXPosition", "AXSize"]


def _document_tree(node: dict) -> dict:
    if node.get("role") == surface.WEB_AREA_ROLE:
        return node

    role = node.get("role")
    outer = {name: node[name] for name in STRUCTURE if name in node}
    outer["role"] = role if role in ("AXSheet", "AXWindow") else "AXGroup"
    outer["children"] = [_document_tree(child) for child in node.get("children", ())]

    return outer


class _DocumentReader:
    def __init__(self, reader: object) -> None:
        self.reader = reader
        self.ax = reader.ax

    def __getattr__(self, name: str) -> object:
        return getattr(self.reader, name)

    def window(self, pid: int, limits: object) -> tuple[dict, dict]:
        """Keep live paths to every document while removing the browser's own text and controls."""
        self.reader.keep_handles = True
        info, stats = self.reader.window(pid, limits)
        return {"tree": _document_tree(info.get("tree") or {})}, stats


def contains(page: tuple[float, ...], frame: object) -> bool:
    """Require the entire visible control or crop to lie on the page."""
    return ground.is_frame(frame) and clipped_frame(frame, page) == list(frame)


def read(reader: object, *, quick: bool = False, app: dict | None = None) -> Snapshot:
    """Read one document with a live surface for pages that have no native canvas."""
    options = {"max_nodes": 600, "budget_s": 0.4} if quick else {}
    snapshot = axtree.capture(_DocumentReader(reader), app=app, menus=False, **options)
    binding = snapshot.binding
    if not binding or binding.multiple_pages or binding.page is None or not ground.is_frame(binding.page_frame):
        return Snapshot(app={}, stats={"error": "unverified document"})

    page = binding.page_frame
    controls = [item for item in snapshot.elements if item.in_web and
                (item.kind != surface.SURFACE_KIND or contains(page, item.frame))]
    if not any(item.kind == surface.SURFACE_KIND for item in controls):
        controls.append(Element(0, surface.WEB_AREA_ROLE, surface.SURFACE_KIND, surface.surface_label(page),
                                frame=list(page), handle=binding.page, in_web=True))

    return replace(snapshot, elements=[replace(item, id=index) for index, item in enumerate(controls, 1)])


def frame_matches(reader: object, binding: Binding) -> bool:
    """Recheck the live page rectangle before trusting a page crop or sending input."""
    if not ground.is_frame(binding.page_frame) or binding.page is None:
        return False
    try:
        current = frame_of(reader.ax.attrs(binding.page, FRAME_ATTRIBUTES) or {})
    except (AttributeError, LookupError, OSError, RuntimeError, TypeError, ValueError):
        return False

    return current == list(binding.page_frame)


class DocumentScreen(PictureScreen):
    def read(self) -> Snapshot | None:
        """Check the same document projection when strict privacy requires a full new read."""
        front = target.actual_front(self.reader)
        if not front or not self.pixels().available():
            return None
        snapshot = read(self.reader, app=front)

        return snapshot if self._selected(snapshot, self.pixels()) else None

    def _selected(self, source: Snapshot | PictureContext, pixels: object) -> tuple[int, list[float]] | None:
        selected = super()._selected(source, pixels)
        binding = source.binding
        if not selected or not binding or not frame_matches(self.reader, binding):
            return None

        page, window = binding.page_frame, selected[1]
        return selected if page[1] > window[1] and contains(window, page) else None


def within_page(snapshot: Snapshot) -> Snapshot:
    """Retain pixel labels only when fully inside the bound page."""
    page = snapshot.binding.page_frame if snapshot.binding else ()
    return replace(snapshot, elements=[item for item in snapshot.elements if not item.seen or contains(page, item.frame)])
