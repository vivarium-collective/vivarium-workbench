"""Membership-visibility filtering for investigation member lists.

An investigation's member-study list (``investigation.yaml`` ``studies:`` or,
post-migration, ``members:``) may carry an optional per-entry
``visibility: active | archived``. Archiving is a *display* concern scoped to
one investigation: a member marked ``archived`` drops out of that
investigation's graph and active listings, while the entry (and all study
data) stays in place.

This is the single source of truth for that filter. Entries may be bare slug
strings or dicts (``{study|slug|name: ...}``); slug normalization is delegated
to :func:`viva_core.investigation_members.member_slug`. A bare string, a dict
without ``visibility``, or any value other than ``"archived"`` is **active**.

Pure leaf module (stdlib + ``member_slug`` only) so any ``lib/`` reader can
import it without an import cycle.
"""
from __future__ import annotations

from typing import Any

from viva_core.investigation_members import member_slug


def member_visibility(entry: Any) -> str:
    """Return ``"archived"`` iff ``entry`` is a dict with
    ``visibility == "archived"``, else ``"active"`` (the default for bare
    strings and dicts that do not set the flag)."""
    if isinstance(entry, dict) and entry.get("visibility") == "archived":
        return "archived"
    return "active"


def member_entry_index(spec: dict) -> tuple[str, list]:
    """Return ``(key, entries)`` for an investigation spec's authoritative
    member list: ``"studies"`` when that key holds a non-empty list, else
    ``"members"`` when it does, else ``("studies", [])``.

    ``entries`` is the live list object from ``spec`` (for in-place edits),
    mirroring the ``studies``-wins precedence of
    :func:`viva_core.investigation_members.investigation_member_slugs`.
    """
    if not isinstance(spec, dict):
        return "studies", []
    studies = spec.get("studies")
    if studies:
        return "studies", studies
    members = spec.get("members")
    if members:
        return "members", members
    return "studies", []


def visible_member_slugs(spec: dict, *, include_archived: bool = False) -> list[str]:
    """Return the investigation's member slugs (normalized), dropping archived
    members unless ``include_archived`` is true and skipping unresolvable
    entries."""
    _key, entries = member_entry_index(spec)
    out: list[str] = []
    for entry in entries:
        if not include_archived and member_visibility(entry) == "archived":
            continue
        slug = member_slug(entry)
        if slug:
            out.append(slug)
    return out
