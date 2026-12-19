"""Route tests for the archive / restore study endpoints (in-process)."""
from __future__ import annotations

import yaml

from viva_core.investigation_members import member_slug
from viva_core.workspace_paths import WorkspacePaths


def _mk_ws(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    d = WorkspacePaths.load(ws).investigations / "inv"
    d.mkdir(parents=True)
    (d / "investigation.yaml").write_text(
        yaml.safe_dump({"name": "inv", "studies": ["s1"]}, sort_keys=False),
        encoding="utf-8",
    )
    return ws


def _visibility(ws, inv, slug):
    d = WorkspacePaths.load(ws).investigations / inv
    spec = yaml.safe_load((d / "investigation.yaml").read_text(encoding="utf-8")) or {}
    for e in spec.get("studies") or []:
        if member_slug(e) == slug:
            return e.get("visibility", "active") if isinstance(e, dict) else "active"
    return None


def test_archive_then_restore_endpoint(inproc_client, tmp_path):
    ws = _mk_ws(tmp_path)
    c = inproc_client(workspace=ws)
    r = c.post("/api/investigation/inv/study/s1/archive", json={"reason": "x"})
    assert r.status_code == 200
    assert _visibility(ws, "inv", "s1") == "archived"
    r2 = c.post("/api/investigation/inv/study/s1/restore")
    assert r2.status_code == 200
    assert _visibility(ws, "inv", "s1") == "active"


def test_archive_non_member_endpoint_400(inproc_client, tmp_path):
    ws = _mk_ws(tmp_path)
    c = inproc_client(workspace=ws)
    assert c.post("/api/investigation/inv/study/nope/archive").status_code == 400


def test_detail_route_honors_include_archived(inproc_client, tmp_path):
    ws = _mk_ws(tmp_path)
    c = inproc_client(workspace=ws)
    assert c.post("/api/investigation/inv/study/s1/archive").status_code == 200

    default = c.get("/api/investigation/inv").json()
    assert "s1" not in {s["name"] for s in (default.get("studies") or [])}

    shown = c.get("/api/investigation/inv?include_archived=1").json()
    by = {s["name"]: s for s in (shown.get("studies") or [])}
    assert "s1" in by and by["s1"]["archived"] is True
