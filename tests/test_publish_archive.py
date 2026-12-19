"""The published bundle bakes the investigation graph with archived members
present and tagged, so an offline reader can still account for them."""
from __future__ import annotations

import json

import pytest
import yaml

from viva_core import _root


@pytest.fixture
def ws_with_archived(tmp_path):
    ws = tmp_path / "ws"
    (ws / "workspace.yaml").parent.mkdir(parents=True, exist_ok=True)
    (ws / "workspace.yaml").write_text(yaml.safe_dump({"name": "test-ws"}))
    inv = ws / "investigations" / "main-inv"
    inv.mkdir(parents=True)
    (inv / "investigation.yaml").write_text(yaml.safe_dump({
        "name": "main-inv",
        "title": "Main Investigation",
        "studies": ["alpha", {"study": "beta", "visibility": "archived"}],
        "status": "in_progress",
    }, sort_keys=False))
    for slug in ("alpha", "beta"):
        sd = ws / "studies" / slug
        sd.mkdir(parents=True)
        (sd / "study.yaml").write_text(yaml.safe_dump({
            "name": slug, "schema_version": 3, "title": slug,
            "baseline": [{"name": "core", "composite": f"pkg.{slug}.Core"}],
            "variants": [], "objective": f"Objective for {slug}.", "status": "draft",
        }))
    _root.set_workspace_root(ws)
    return ws


def test_published_graph_includes_tagged_archived_node(ws_with_archived, tmp_path):
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(ws_with_archived, out)

    graph = json.loads(
        (out / "api" / "investigation-graph" / "main-inv.json").read_text()
    )
    by = {n["slug"]: n for n in graph["studies"]}
    assert "beta" in by, "archived node missing from the published graph"
    assert by["beta"]["archived"] is True
    assert by["alpha"]["archived"] is False

    # The baked DETAIL payload also carries the archived row (tagged), so the
    # offline "Archived" toggle can reveal it client-side with no backend.
    detail = json.loads(
        (out / "api" / "investigation" / "main-inv.json").read_text()
    )
    drows = {s["name"]: s for s in (detail.get("studies") or [])}
    assert drows["beta"]["archived"] is True
    assert drows["alpha"]["archived"] is False
