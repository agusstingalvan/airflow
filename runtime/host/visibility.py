from __future__ import annotations

from vendor.opendive.mac.walk import Limits

VISIBLE_HANDLES = "visible_handles"


class DocumentLimits(Limits):
    extra_names = ("AXHidden",)

    def record_visibility(self, node: dict, attributes: dict) -> bool:
        """Keep visibility evidence from the existing batch, distinguishing empty from unsupported."""
        if attributes.get("AXHidden") not in (None, False):
            node["hidden"] = True
            return False

        visible = attributes.get("AXVisibleChildren")
        if visible is not None:
            node[VISIBLE_HANDLES] = _handles(visible)

        return True


def _handles(visible: object) -> frozenset[object]:
    if not isinstance(visible, (tuple, list)):
        return frozenset()

    try:
        return frozenset(visible)
    except TypeError:
        return frozenset()
