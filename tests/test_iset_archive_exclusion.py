"""Archived members drop out of the investigation summary + detail listings
(the display surfaces), by default."""
from __future__ import annotations

import pytest
import yaml

from viva_core.workspace_paths import WorkspacePaths
from vivarium_workbench.lib.iset_test_shims import (
    _build_iset_detail_for_test,
    _build_iset_summary_for_test,
)
from vivarium_workbench.lib.report_views import build_iset_detail


@pytest.fixture
def tmp_ws_archived(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    inv = WorkspacePaths.load(ws).investigations / "inv"
    inv.mkdir(parents=True)
    (inv / "investigation.yaml").write_text(
        yaml.safe_dump(
            {"name": "inv", "studies": ["s1", {"study": "s2", "visibility": "archived"}]},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    for s in ("s1", "s2"):
        sd = ws / "studies" / s
        sd.mkdir(parents=True)
        (sd / "study.yaml").write_text(
            yaml.safe_dump({"schema_version": 4, "name": s, "title": s, "status": "planned"})
        )
    return ws


def test_summary_excludes_archived_member(tmp_ws_archived):
    out = _build_iset_summary_for_test(tmp_ws_archived)
    entry = next(e for e in out if e.get("name") == "inv")
    assert entry["n_studies"] == 1
    assert "s2" not in entry["studies"]
    assert "s1" in entry["studies"]


def test_detail_excludes_archived_member(tmp_ws_archived):
    data, code = _build_iset_detail_for_test(tmp_ws_archived, "inv")
    assert code == 200
    names = {s["name"] for s in data["studies"]}
    assert names == {"s1"}


def test_live_detail_builder_excludes_archived_by_default(tmp_ws_archived):
    detail = build_iset_detail(tmp_ws_archived, "inv")
    names = {s["name"] for s in (detail.get("studies") or [])}
    assert names == {"s1"}


def test_live_detail_builder_includes_and_tags_archived(tmp_ws_archived):
    detail = build_iset_detail(tmp_ws_archived, "inv", include_archived=True)
    by = {s["name"]: s for s in (detail.get("studies") or [])}
    assert set(by) == {"s1", "s2"}
    assert by["s2"]["archived"] is True
    assert by["s1"]["archived"] is False


@pytest.fixture
def tmp_ws_rollup(tmp_path):
    """s1 (active, supported) + s2 (archived, refuted): the archived refuted study
    must never drag the investigation's rollup verdict_status."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    inv = WorkspacePaths.load(ws).investigations / "inv"
    inv.mkdir(parents=True)
    (inv / "investigation.yaml").write_text(
        yaml.safe_dump(
            {"name": "inv", "studies": ["s1", {"study": "s2", "visibility": "archived"}]},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    for slug, verdict in (("s1", "supported"), ("s2", "refuted")):
        sd = ws / "studies" / slug
        sd.mkdir(parents=True)
        (sd / "study.yaml").write_text(yaml.safe_dump({
            "schema_version": 4, "name": slug, "title": slug, "status": "evaluated",
            "verdict": verdict, "findings": [{"id": "f1"}],
            "report": {"verdict": verdict},
        }))
    return ws


def test_detail_rollup_ignores_archived_regardless_of_toggle(tmp_ws_rollup):
    base = build_iset_detail(tmp_ws_rollup, "inv")
    shown = build_iset_detail(tmp_ws_rollup, "inv", include_archived=True)
    vs_base = (base.get("executive") or {}).get("verdict_status")
    vs_shown = (shown.get("executive") or {}).get("verdict_status")
    # The archived refuted s2 must not flip the rollup to "failing" when shown.
    assert vs_base == vs_shown
    assert vs_shown != "failing"
