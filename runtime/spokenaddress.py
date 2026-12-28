from __future__ import annotations

from .pack import _Pack
from .site_catalog import config
from .site_urls import _TLDS


def address_of(pack: _Pack, tokens: list[str]) -> str | None:
    """The address these words spell out whole ("bbc dot co dot uk"), or None when they spell none."""
    parts, dots = tokens[::2], tokens[1::2]
    if len(parts) < 2 or len(parts) != len(dots) + 1 or not all(dot in pack.spoken_dots for dot in dots):
        return None

    host = ".".join(parts)
    known = config()["host_sites"].get(host)
    if known is None and parts[-1] not in _TLDS:
        return None

    return known or f"https://{host}"


def may_continue(pack: _Pack, tokens: list[str]) -> bool:
    """Whether a spoken or written name could still become a longer catalogued host."""
    host = ".".join(token for token in tokens if token not in pack.spoken_dots)

    return host in config()["host_prefixes"]
