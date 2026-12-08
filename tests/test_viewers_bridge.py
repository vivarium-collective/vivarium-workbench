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


# --- launch: a viewer that asks to be hosted is served under the workbench's address ------------

def _launch_returning(monkeypatch, result):
    monkeypatch.setattr(analysis_viewers, "resolve_launch",
                        lambda ws_root, uid, study=None, run=None, ctx=None: dict(result))


def test_a_proxied_viewer_is_hosted_under_the_workbench(inproc_client, tmp_path, monkeypatch):
    """``"proxy": true`` on a loopback url: the launch returns the workbench-hosted address the
    old ``GET /api/analysis-viewer/{uid}/launch`` returns, so the page can reach the workbench
    (the v2ecoli Explorer's chat calls ``/api/chat/turn`` relative to it)."""
    from urllib.parse import quote

    from vivarium_workbench.lib import viewer_proxy
    uid, suffix = "pkg::explorer", "#lineage=/runs/a_s0"
    _launch_returning(monkeypatch, {"url": "http://127.0.0.1:8334/" + suffix, "proxy": True})
    ws = _ws(tmp_path)
    r = inproc_client(ws).post("/api/plugins/viewers-bridge/launch", json={"id": uid})
    assert r.status_code == 200
    url = r.json()["url"]
    assert url.startswith(f"/api/analysis-viewer/{quote(uid, safe='')}/app/") and url.endswith("/" + suffix), url
    assert "proxy" not in r.json()                       # consumed, not passed to the page
    key = url.split("/app/", 1)[1].split("/", 1)[0]
    hosted = viewer_proxy.lookup(uid, key)
    assert hosted is not None and hosted.origin.endswith(":8334"), hosted   # recorded for the proxy route


def test_a_viewer_not_asking_to_be_hosted_is_returned_as_is(inproc_client, tmp_path, monkeypatch):
    c = inproc_client(_ws(tmp_path))
    for result in ({"url": "http://127.0.0.1:8335/"},                        # loopback, no proxy flag
                   {"url": "https://viewer.example/open", "proxy": True},   # not loopback: nothing to host
                   {"error": "viewer not found: pkg::gone", "status": 404}):
        _launch_returning(monkeypatch, result)
        body = c.post("/api/plugins/viewers-bridge/launch", json={"id": "pkg::x"}).json()
        assert body == {k: v for k, v in result.items() if k != "proxy"}, (result, body)
