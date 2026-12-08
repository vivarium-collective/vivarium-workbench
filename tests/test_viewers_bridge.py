"""The ``viewers-bridge`` built-in plugin (opt-in).

The bridge surfaces the workspace's contributed ``workbench_viewers`` (discovered and
launched in the env worker, via ``lib.analysis_viewers``) as the Explore surface: with
``viewer_rows`` the client renders one flat rail row per viewer. It is an in-tree built-in
but, like any plugin, loads only when the workspace enables it. These tests monkeypatch
``analysis_viewers`` so they are fast and deterministic — no real env worker is spun.
"""
from __future__ import annotations

from vivarium_workbench.lib import analysis_viewers, saved_visualizations


def _ws(tmp_path, plugins=("viewers-bridge",)):
    lines = ["name: t"]
    if plugins:
        lines.append("plugins:")
        lines.extend(f"  - {p}" for p in plugins)
    (tmp_path / "workspace.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path


def test_bridge_is_off_by_default(inproc_client, tmp_path):
    """Opt-in: with no ``plugins:`` opt-in the bridge does NOT load (no empty Viewers surface
    on a workspace that contributes none)."""
    c = inproc_client(_ws(tmp_path, plugins=()))
    names = [p["name"] for p in c.get("/api/plugins/manifest").json()]
    assert "viewers-bridge" not in names


def test_bridge_loads_when_enabled_with_viewer_rows(inproc_client, tmp_path):
    """Enabled via ``workspace.yaml`` ``plugins:`` — and flagged ``viewer_rows`` so the client
    renders one flat row per viewer rather than a static panel."""
    c = inproc_client(_ws(tmp_path))
    entry = next(p for p in c.get("/api/plugins/manifest").json() if p["name"] == "viewers-bridge")
    assert entry["viewer_rows"] is True
    assert entry["panels"] == []


def test_viewers_lists_discovered_descriptors(inproc_client, tmp_path, monkeypatch):
    viewer = {"id": "ptools", "title": "Pathway Tools", "kind": "launcher"}
    monkeypatch.setattr(analysis_viewers, "viewers_public", lambda ws_root: [viewer])

    c = inproc_client(_ws(tmp_path))
    r = c.get("/api/plugins/viewers-bridge/viewers")
    assert r.status_code == 200
    assert r.json() == [viewer]


def test_viewers_degrades_to_empty_when_worker_unavailable(inproc_client, tmp_path, monkeypatch):
    """An unavailable env worker yields ``[]`` with 200 — never a 500."""
    monkeypatch.setattr(analysis_viewers, "viewers_public", lambda ws_root: [])

    c = inproc_client(_ws(tmp_path))
    r = c.get("/api/plugins/viewers-bridge/viewers")
    assert r.status_code == 200
    assert r.json() == []


def test_saved_visualizations_lists_packs_for_the_run_picker(inproc_client, tmp_path, monkeypatch):
    """The 3D (bundle) viewer's run picker lists the workspace's saved 3D packs — the data
    source that lets it open saved runs from the runs DB, as the old Explore viewer did."""
    payload = {
        "saved": [{"study": "s1", "name": "scene", "pack_url": "/ws/s1/viz/3d/scene.pack.json",
                   "viewer_bundle_package": "pbg_parsimony"}],
        "report_cards": [],
    }
    monkeypatch.setattr(saved_visualizations, "build_saved_visualizations", lambda ws_root: payload)

    c = inproc_client(_ws(tmp_path))
    r = c.get("/api/plugins/viewers-bridge/saved-visualizations")
    assert r.status_code == 200
    assert r.json() == payload


def test_saved_visualizations_degrades_to_empty_on_error(inproc_client, tmp_path, monkeypatch):
    """A scan error yields the empty shape with 200 — never a 500 (the picker shows no runs)."""
    def boom(ws_root):
        raise RuntimeError("scan failed")
    monkeypatch.setattr(saved_visualizations, "build_saved_visualizations", boom)

    c = inproc_client(_ws(tmp_path))
    r = c.get("/api/plugins/viewers-bridge/saved-visualizations")
    assert r.status_code == 200
    assert r.json() == {"saved": [], "report_cards": []}


def test_launch_threads_context_through_to_resolve_launch(inproc_client, tmp_path, monkeypatch):
    captured = {}

    def fake_resolve(ws_root, uid, study=None, run=None, ctx=None):
        captured.update(ws_root=ws_root, uid=uid, study=study, run=run, ctx=ctx)
        return {"url": "http://viewer.example/open"}

    monkeypatch.setattr(analysis_viewers, "resolve_launch", fake_resolve)

    c = inproc_client(_ws(tmp_path))
    r = c.post(
        "/api/plugins/viewers-bridge/launch?study=my-study&run=run-42",
        json={"id": "ptools"},
    )
    assert r.status_code == 200
    assert r.json() == {"url": "http://viewer.example/open"}
    assert captured["uid"] == "ptools"
    assert captured["study"] == "my-study"
    assert captured["run"] == "run-42"
    assert "public_base" in (captured["ctx"] or {})
