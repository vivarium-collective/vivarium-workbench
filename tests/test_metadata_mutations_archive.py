"""Tests for archive_member / restore_member membership mutations.

Archive is scoped to one investigation's membership entry: it promotes a
bare-slug entry to a dict carrying visibility/archived_at/reason, leaves other
investigations' membership for the same study untouched, is reversible, and is
idempotent. Non-members 400; unknown investigations 404.
"""
from __future__ import annotations

import pytest
import yaml

from viva_core.investigation_members import member_slug
from viva_core.workspace_paths import WorkspacePaths
from vivarium_workbench.lib.membership_visibility import member_visibility
from vivarium_workbench.lib.metadata_mutations import archive_member, restore_member


def _write_inv(ws_root, inv, studies):
    d = WorkspacePaths.load(ws_root).investigations / inv
    d.mkdir(parents=True, exist_ok=True)
    (d / "investigation.yaml").write_text(
        yaml.safe_dump({"name": inv, "studies": studies}, sort_keys=False),
        encoding="utf-8",
    )


def _entry(ws_root, inv, slug):
    d = WorkspacePaths.load(ws_root).investigations / inv
    spec = yaml.safe_load((d / "investigation.yaml").read_text(encoding="utf-8")) or {}
    for e in spec.get("studies") or spec.get("members") or []:
        if member_slug(e) == slug:
            return e
    return None


@pytest.fixture
def tmp_ws(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    _write_inv(ws, "inv", ["s1", "s2"])
    return ws


@pytest.fixture
def tmp_ws_shared(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    _write_inv(ws, "inv_a", ["s1", "s9"])
    _write_inv(ws, "inv_b", ["s1", "s8"])
    return ws


def test_archive_promotes_string_entry_and_sets_fields(tmp_ws):
    body, code = archive_member(tmp_ws, "inv", "s1", reason="dead end")
    assert code == 200 and body.get("ok") is True
    e = _entry(tmp_ws, "inv", "s1")
    assert isinstance(e, dict)
    assert e["visibility"] == "archived"
    assert e["archive_reason"] == "dead end"
    assert e["archived_at"]


def test_archive_is_per_investigation(tmp_ws_shared):
    archive_member(tmp_ws_shared, "inv_a", "s1")
    assert member_visibility(_entry(tmp_ws_shared, "inv_a", "s1")) == "archived"
    assert member_visibility(_entry(tmp_ws_shared, "inv_b", "s1")) == "active"


def test_restore_sets_active(tmp_ws):
    archive_member(tmp_ws, "inv", "s1")
    body, code = restore_member(tmp_ws, "inv", "s1")
    assert code == 200
    assert member_visibility(_entry(tmp_ws, "inv", "s1")) == "active"


def test_archive_non_member_is_400(tmp_ws):
    assert archive_member(tmp_ws, "inv", "nope")[1] == 400


def test_archive_unknown_investigation_is_404(tmp_ws):
    assert archive_member(tmp_ws, "ghost", "s1")[1] == 404


def test_archive_idempotent_roundtrip(tmp_ws):
    archive_member(tmp_ws, "inv", "s1")
    archive_member(tmp_ws, "inv", "s1")
    restore_member(tmp_ws, "inv", "s1")
    restore_member(tmp_ws, "inv", "s1")
    assert member_visibility(_entry(tmp_ws, "inv", "s1")) == "active"
    # the other member is untouched throughout
    assert member_visibility(_entry(tmp_ws, "inv", "s2")) == "active"
