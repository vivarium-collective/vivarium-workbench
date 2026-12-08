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
