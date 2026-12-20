"""The investigation graph hides archived members by default, includes and
tags them on request, and tolerates dict membership entries."""
from __future__ import annotations

import pytest
import yaml

from viva_core.workspace_paths import WorkspacePaths
from vivarium_workbench.lib.investigation_graph_views import build_investigation_graph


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


def test_graph_omits_archived_by_default(tmp_ws_archived):
    data, code = build_investigation_graph(tmp_ws_archived, "inv")
    assert code == 200
    slugs = {n["slug"] for n in data["studies"]}
    assert "s1" in slugs and "s2" not in slugs


def test_graph_includes_and_tags_archived_when_requested(tmp_ws_archived):
    data, code = build_investigation_graph(tmp_ws_archived, "inv", include_archived=True)
    assert code == 200
    by = {n["slug"]: n for n in data["studies"]}
    assert by["s2"]["archived"] is True
    assert by["s1"]["archived"] is False


def test_graph_handles_dict_entries_without_crashing(tmp_ws_archived):
    assert build_investigation_graph(tmp_ws_archived, "inv")[1] == 200
