"""Tests for POST /api/plugin-enable + /api/plugin-disable builders."""
from __future__ import annotations

from pathlib import Path

import pytest
import viva_superpowers
import yaml

from vivarium_workbench.lib import plugin_enable_views as v


@pytest.fixture
def ws(tmp_path, monkeypatch):
    (tmp_path / "workspace.yaml").write_text('schema_version: 3\nname: t\ncreated: "2026-01-01"\nplugin_version: "0.14.0"\npackage_path: pbg_t\ndatasets: []\nexpert_docs: []\nimports: {}\n', encoding="utf-8")
    sch = tmp_path / ".pbg" / "schemas"
    sch.mkdir(parents=True)
    src = Path(viva_superpowers.__file__).parent / "schemas" / "workspace.schema.json"
    (sch / "workspace.schema.json").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    from vivarium_workbench.lib import _root
    saved = _root._WS_ROOT
    _root.set_workspace_root(tmp_path)
    monkeypatch.setattr(v, "load_plugins", lambda: [
        {"name": "parsimony-3d", "pip": "viva-parsimony[workbench]"}])
    calls = []

    def fake_install(ws_root, spec):
        calls.append(spec)
        return {"ok": True, "log": "installed"}, 200

    monkeypatch.setattr(v, "pip_install", fake_install)
    monkeypatch.setattr(v, "BUILTIN_PLUGIN_NAMES", frozenset({"core"}))
    monkeypatch.setattr(v, "_calls", calls, raising=False)
    yield tmp_path
    _root._WS_ROOT = saved
    _root._WS_PATHS = None


def _plugins(ws):
    return (yaml.safe_load((ws / "workspace.yaml").read_text()) or {}).get("plugins")


def test_enable_installs_and_adds_slug(ws):
    body, st = v.plugin_enable(ws, {"name": "parsimony-3d"})
    assert st == 200
    assert body["ok"] and body["installed"] and body["restart_required"]
    assert body["name"] == "parsimony-3d"
    assert v._calls == ["viva-parsimony[workbench]"]
    assert _plugins(ws) == ["parsimony-3d"]


def test_enable_idempotent(ws):
    v.plugin_enable(ws, {"name": "parsimony-3d"})
    v.plugin_enable(ws, {"name": "parsimony-3d"})
    assert _plugins(ws) == ["parsimony-3d"]


def test_enable_unknown_slug_404(ws):
    body, st = v.plugin_enable(ws, {"name": "nope"})
    assert st == 404
    assert _plugins(ws) is None and v._calls == []


def test_enable_builtin_400(ws):
    body, st = v.plugin_enable(ws, {"name": "core"})
    assert st == 400
    assert _plugins(ws) is None and v._calls == []


def test_enable_install_failure_leaves_yaml_untouched(ws, monkeypatch):
    before = (ws / "workspace.yaml").read_text()
    monkeypatch.setattr(v, "pip_install",
                        lambda r, s: ({"error": "boom", "log": "trace"}, 500))
    body, st = v.plugin_enable(ws, {"name": "parsimony-3d"})
    assert st == 500 and body["error"] == "boom" and body["log"] == "trace"
    assert (ws / "workspace.yaml").read_text() == before


def test_disable_removes_slug(ws):
    v.plugin_enable(ws, {"name": "parsimony-3d"})
    body, st = v.plugin_disable(ws, {"name": "parsimony-3d"})
    assert st == 200 and body == {"ok": True, "name": "parsimony-3d", "restart_required": True}
    assert "parsimony-3d" not in (_plugins(ws) or [])


def test_disable_not_enabled_noops(ws):
    body, st = v.plugin_disable(ws, {"name": "parsimony-3d"})
    assert st == 200 and body["ok"]


def test_disable_builtin_400(ws):
    assert v.plugin_disable(ws, {"name": "core"})[1] == 400
