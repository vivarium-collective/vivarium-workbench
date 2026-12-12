"""build_bundle snapshots the plugin manifest + static assets + bridge payloads."""
import json

import pytest
import yaml


@pytest.fixture
def tmp_workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text(
        yaml.safe_dump({"name": "test-ws", "plugins": ["viewers-bridge"]}))
    sd = ws / "studies" / "alpha"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({
        "name": "alpha", "schema_version": 3, "status": "draft",
        "baseline": [{"name": "core", "composite": "pkg.alpha.Core"}], "variants": [],
    }))
    from vivarium_workbench.lib import _root
    _root.set_workspace_root(ws)
    return ws


def _build(ws, tmp_path):
    from vivarium_workbench import publish
    out = tmp_path / "bundle"
    publish.build_bundle(ws, out)
    return out


def test_bundle_writes_manifest_and_plugin_assets(tmp_workspace, tmp_path):
    out = _build(tmp_workspace, tmp_path)
    manifest = json.loads((out / "api" / "plugins" / "manifest.json").read_text())
    names = [p["name"] for p in manifest]
    assert "viewers-bridge" in names
    assert (out / "plugins" / "viewers-bridge" / "bridge.js").is_file()
    assert (out / "plugins" / "viewers-bridge" / "bridge.css").is_file()


def test_bundle_snapshots_viewers_payload(tmp_workspace, tmp_path):
    out = _build(tmp_workspace, tmp_path)
    d = out / "api" / "plugins" / "viewers-bridge"
    # The viewer_rows surface renders from viewers.json; the 3D viewer's run picker lists the
    # saved 3D packs from saved-visualizations.json. The Simularium panel/route was dropped.
    assert isinstance(json.loads((d / "viewers.json").read_text()), list)
    saved = json.loads((d / "saved-visualizations.json").read_text())
    assert set(saved) >= {"saved", "report_cards"}
    assert not (d / "simularium.json").exists()


def test_bundle_bakes_plugins_catalog(tmp_workspace, tmp_path):
    # The Catalog → Plugins artifact reads /api/plugins-catalog, which is a live
    # endpoint. Without a baked static copy the published bundle shows
    # "Plugin catalog unavailable." publish.py must bake it (fail-soft).
    out = _build(tmp_workspace, tmp_path)
    cat = out / "api" / "plugins-catalog.json"
    assert cat.is_file(), "publish must bake api/plugins-catalog.json"
    body = json.loads(cat.read_text())
    assert isinstance(body.get("plugins"), list)  # the merged ledger (may be empty)


def test_registry_run_plugin_marked_view_only():
    from vivarium_workbench.publish import _mark_view_only
    entries = [{"name": "a", "capabilities": ["registry:run"]},
               {"name": "b", "capabilities": ["runs.db:read"]}]
    out = _mark_view_only(entries)
    assert out[0]["view_only"] is True
    assert out[1]["view_only"] is False


def test_no_plugins_still_publishes(tmp_workspace, tmp_path, monkeypatch):
    from vivarium_workbench.plugins import discovery
    monkeypatch.setattr(discovery, "builtin_plugins", lambda: [])
    monkeypatch.setattr(discovery, "discover_plugins", lambda env=None: [])
    out = _build(tmp_workspace, tmp_path)
    assert json.loads((out / "api" / "plugins" / "manifest.json").read_text()) == []


# --- plugin-declared offline snapshot (reg.snapshot): routes + assets + viewer bundle ---

def _ws_with_pack(tmp_path):
    ws = tmp_path / "snapws"
    pack = ws / "studies" / "s1" / "viz" / "3d" / "a.pack.json"
    pack.parent.mkdir(parents=True)
    pack.write_text('{"placements": []}', encoding="utf-8")
    (pack.parent / "a.meta.json").write_text('{"ingredients": {}}', encoding="utf-8")
    return ws


def test_export_plugins_bakes_snapshot_route_assets_and_viewer(tmp_path, monkeypatch):
    from vivarium_workbench import publish
    from vivarium_workbench.plugins.base import PluginContributions

    ws = _ws_with_pack(tmp_path)
    out = tmp_path / "out"
    out.mkdir()

    viewer_src = tmp_path / "pkgviewer"
    viewer_src.mkdir()
    (viewer_src / "index.html").write_text("<!doctype html><title>viewer</title>", encoding="utf-8")

    contrib = PluginContributions(name="parsimony-3d")
    contrib.snapshot.routes["/packs"] = lambda ws_root: {
        "packs": [{"pack_url": "/studies/s1/viz/3d/a.pack.json"}],
        "viewer_package": "myviewer",
        "count": 1,
    }
    contrib.snapshot.asset_globs.append("**/viz/3d/*.pack.json")
    contrib.snapshot.asset_globs.append("**/viz/3d/*.meta.json")
    contrib.snapshot.viewer_packages.append("myviewer")

    monkeypatch.setattr(publish, "_mark_view_only", lambda m: m)
    import vivarium_workbench.plugins.loader as loader
    monkeypatch.setattr(loader, "load_plugins", lambda app, ws_root: [contrib])
    monkeypatch.setattr(loader, "build_manifest", lambda contribs: [])
    from vivarium_workbench.lib import saved_visualizations
    monkeypatch.setattr(saved_visualizations, "contributed_viewer_bundle_dir",
                        lambda pkg, *a, **k: viewer_src if pkg == "myviewer" else None)

    publish._export_plugins(ws, out)

    # (1) the plugin's /packs route baked exactly where pluginApiUrl points ctx.api('/packs')
    baked = out / "api" / "plugins" / "parsimony-3d" / "packs.json"
    assert baked.is_file()
    assert json.loads(baked.read_text())["count"] == 1
    # (2) the pack files the route references are staged at their workspace-relative path
    assert (out / "studies" / "s1" / "viz" / "3d" / "a.pack.json").is_file()
    assert (out / "studies" / "s1" / "viz" / "3d" / "a.meta.json").is_file()
    # (3) the contributed-viewer bundle is staged under contributed-viewer/<pkg>/
    assert (out / "contributed-viewer" / "myviewer" / "index.html").is_file()


def test_export_plugins_without_snapshot_bakes_nothing_extra(tmp_path, monkeypatch):
    from vivarium_workbench import publish
    from vivarium_workbench.plugins.base import PluginContributions

    ws = _ws_with_pack(tmp_path)
    out = tmp_path / "out2"
    out.mkdir()

    contrib = PluginContributions(name="plain")  # no snapshot declared
    monkeypatch.setattr(publish, "_mark_view_only", lambda m: m)
    import vivarium_workbench.plugins.loader as loader
    monkeypatch.setattr(loader, "load_plugins", lambda app, ws_root: [contrib])
    monkeypatch.setattr(loader, "build_manifest", lambda contribs: [])

    publish._export_plugins(ws, out)

    assert not (out / "api" / "plugins" / "plain").exists()
    assert not (out / "contributed-viewer").exists()
    assert (out / "api" / "plugins" / "manifest.json").is_file()


def test_export_plugins_stages_launcher_viewer_dirs(tmp_path, monkeypatch):
    """A viewers-bridge launcher opens a static target href offline, so the WHOLE viewer
    directory (viewer.js + data, not just index.html) must be staged in the bundle."""
    from vivarium_workbench import publish
    from vivarium_workbench.plugins.base import PluginContributions

    ws = tmp_path / "ws"
    vdir = ws / "studies" / "atlas" / "viz" / "atlas"
    vdir.mkdir(parents=True)
    (vdir / "index.html").write_text("<!doctype html><script src=viewer.js></script>", encoding="utf-8")
    (vdir / "viewer.js").write_text("fetch('atlas.json')", encoding="utf-8")
    (vdir / "atlas.json").write_text('{"organs": []}', encoding="utf-8")

    out = tmp_path / "out"
    out.mkdir()

    contrib = PluginContributions(name="viewers-bridge")
    monkeypatch.setattr(publish, "_mark_view_only", lambda m: m)
    import vivarium_workbench.plugins.loader as loader
    monkeypatch.setattr(loader, "load_plugins", lambda app, ws_root: [contrib])
    monkeypatch.setattr(loader, "build_manifest", lambda contribs: [])
    from vivarium_workbench.lib import analysis_viewers, saved_visualizations
    monkeypatch.setattr(analysis_viewers, "viewers_public", lambda ws_root: [
        {"id": "atlas", "kind": "launcher",
         "targets": [{"study": "atlas", "href": "/studies/atlas/viz/atlas/index.html"}]},
    ])
    monkeypatch.setattr(saved_visualizations, "build_saved_visualizations",
                        lambda ws_root: {"saved": [], "report_cards": []})

    publish._export_plugins(ws, out)

    base = out / "studies" / "atlas" / "viz" / "atlas"
    assert (base / "index.html").is_file()
    assert (base / "viewer.js").is_file(), "the viewer's own JS must be staged, not just index.html"
    assert (base / "atlas.json").is_file(), "the viewer's data must be staged too"
