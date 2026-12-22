"""Workspace-shared perspective → view-set defaults.

A workspace may ship ``.pbg/ui/perspectives.json`` to set SHARED defaults for which
VIEWS (dockable study tools) open in each PERSPECTIVE (a full-window workspace page).
It is a read-only, committed file: edit + commit it to share a layout across machines
and collaborators. The dashboard reads it at render time and injects it as
``window._perspectiveViewsShared``; the frontend resolver (static/perspective-views.js)
layers it as ``user-local (localStorage) ?? workspace-shared ?? built-in default``.

Shape: a flat object mapping a perspective id to a list of view ids, e.g.::

    {"modules": ["registry", "code"], "investigations": ["studies"]}

Reading is fail-soft and structural only — a missing, unreadable, or malformed file
yields ``{}`` (the built-in defaults then apply). The frontend sanitizes ids against
the live rail registry, so unknown perspective/view ids here are harmless.
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = ["read_shared", "SHARED_REL_PATH"]

# Relative to the workspace's ``.pbg`` dir. Kept here so the one location is canonical.
SHARED_REL_PATH = ("ui", "perspectives.json")


def read_shared(ws_root: Path | str) -> dict[str, list[str]]:
    """Return the workspace-shared perspective→views map, or ``{}`` when absent/invalid.

    Validates only the structure (object of str → list-of-str); non-conforming entries
    are dropped rather than raising, so a hand-edited file can never break a render.
    """
    path = Path(ws_root) / ".pbg" / Path(*SHARED_REL_PATH)
    try:
        raw = path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError, OSError):
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, val in data.items():
        if isinstance(key, str) and isinstance(val, list):
            out[key] = [v for v in val if isinstance(v, str)]
    return out
