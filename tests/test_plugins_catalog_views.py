"""``GET /api/plugins-catalog`` — published plugin ledger merged with workspace state."""

from vivarium_workbench.lib import plugins_catalog_views as pcv


def _ledger():
    return [
        {"name": "parsimony-3d", "display_name": "Parsimony 3D", "description": "3D viewer",
         "adds": ["panel"], "requires": ["viva-parsimony"], "repo": "r/p", "pip": "viva-parsimony",
         "entry_point": "parsimony_3d", "tags": ["viz"], "status": "stable"},
        {"name": "knowledge-layer", "display_name": "Knowledge layer", "description": "KG",
         "adds": [], "requires": ["viva-knowledge"], "repo": "r/k", "pip": "viva-knowledge",
         "entry_point": "kl", "tags": [], "status": "beta"},
    ]


def test_plugins_catalog_merges_ledger_and_state(monkeypatch, tmp_path):
    monkeypatch.setattr(pcv, "load_plugins", _ledger)
    monkeypatch.setattr(
        pcv, "plugin_status",
        lambda ws: [{"name": "parsimony-3d", "installed": True, "enabled": True, "api_version": 1}],
    )
    body, status = pcv.plugins_catalog(tmp_path)
    assert status == 200
    by_name = {p["name"]: p for p in body["plugins"]}
    assert set(by_name) == {"parsimony-3d", "knowledge-layer"}
    assert by_name["parsimony-3d"]["installed"] is True
    assert by_name["parsimony-3d"]["enabled"] is True
    assert by_name["knowledge-layer"]["installed"] is False
    assert by_name["knowledge-layer"]["enabled"] is False
    assert by_name["parsimony-3d"]["description"] == "3D viewer"
    assert by_name["parsimony-3d"]["pip"] == "viva-parsimony"
    assert by_name["knowledge-layer"]["requires"] == ["viva-knowledge"]


def test_plugins_catalog_offline_fallback(monkeypatch, tmp_path):
    def boom():
        raise RuntimeError("offline")

    monkeypatch.setattr(pcv, "load_plugins", boom)
    monkeypatch.setattr(pcv, "plugin_status", lambda ws: [])
    assert pcv.plugins_catalog(tmp_path) == ({"plugins": []}, 200)
