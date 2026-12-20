"""Unit tests for the membership-visibility filter helper.

Covers the archive/active distinction over both bare-slug and dict membership
entries, the ``members:`` vs ``studies:`` key precedence, and which key
``member_entry_index`` reports as authoritative.
"""
from __future__ import annotations

from vivarium_workbench.lib.membership_visibility import (
    member_entry_index,
    member_visibility,
    visible_member_slugs,
)


def test_bare_string_entries_are_active():
    spec = {"studies": ["a", "b"]}
    assert visible_member_slugs(spec) == ["a", "b"]
    assert visible_member_slugs(spec, include_archived=True) == ["a", "b"]


def test_archived_dict_entry_hidden_by_default_shown_when_included():
    spec = {"studies": ["a", {"study": "b", "visibility": "archived"}]}
    assert visible_member_slugs(spec) == ["a"]
    assert visible_member_slugs(spec, include_archived=True) == ["a", "b"]


def test_dict_entry_without_visibility_is_active():
    spec = {"studies": [{"study": "a"}]}
    assert visible_member_slugs(spec) == ["a"]


def test_members_key_used_when_studies_absent():
    spec = {"members": [{"slug": "m", "visibility": "archived"}]}
    assert visible_member_slugs(spec) == []
    assert member_entry_index(spec)[0] == "members"


def test_member_entry_index_prefers_studies():
    assert member_entry_index({"studies": ["a"], "members": ["x"]})[0] == "studies"


def test_member_visibility_reads_the_flag():
    assert member_visibility("a") == "active"
    assert member_visibility({"study": "a"}) == "active"
    assert member_visibility({"study": "a", "visibility": "archived"}) == "archived"
    assert member_visibility({"study": "a", "visibility": "active"}) == "active"
