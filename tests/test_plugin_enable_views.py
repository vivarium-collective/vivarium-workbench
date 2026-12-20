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
    from viva_core import _root
    saved = _root._WS_ROOT
    _root.set_workspace_root(tmp_path)
    monkeypatch.setattr(v, "load_plugins", lambda: [
        {"name": "parsimony-3d", "pip": "viva-parsimony[workbench]"}])
    calls = []

    def fake_install(ws_root, spec, fallback=None):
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
                        lambda r, s, fallback=None: ({"error": "boom", "log": "trace"}, 500))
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


# --- YAML round-trip -------------------------------------------------------

_EXTRA = (
    'schema_version: 3\nname: t\ncreated: "2026-01-01"\nplugin_version: "0.14.0"\n'
    "package_path: pbg_t\ndatasets: [{name: d1, path: data/d1.csv, claims: []}]\n"
    "expert_docs: [{name: a, path: docs/a.md}]\nimports:\n  foo: {source: 'https://x/foo.git', ref: main, mode: reference, path: external/foo, installed: true}\n"
)


def test_other_keys_survive_enable_and_disable(ws):
    (ws / "workspace.yaml").write_text(_EXTRA, encoding="utf-8")
    before = yaml.safe_load(_EXTRA)
    v.plugin_enable(ws, {"name": "parsimony-3d"})
    after = yaml.safe_load((ws / "workspace.yaml").read_text())
    assert after.pop("plugins") == ["parsimony-3d"]
    assert after == before
    v.plugin_disable(ws, {"name": "parsimony-3d"})
    after = yaml.safe_load((ws / "workspace.yaml").read_text())
    assert not after.get("plugins")
    after.pop("plugins", None)
    assert after == before


# --- pip_install -----------------------------------------------------------

import subprocess  # noqa: E402


class _CP:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _mkvenv(ws, pip=True):
    b = ws / ".venv" / "bin"
    b.mkdir(parents=True)
    (b / "python3").write_text("")
    if pip:
        (b / "pip").write_text("")


def test_pip_install_argv_is_list_spec_bare_no_shell(tmp_path, monkeypatch):
    _mkvenv(tmp_path)
    seen = {}

    def run(cmd, **kw):
        seen["cmd"], seen["kw"] = cmd, kw
        return _CP(0, "ok")

    monkeypatch.setattr(v.subprocess, "run", run)
    spec = "viva-parsimony[workbench]; rm -rf /"
    body, st = v.pip_install(tmp_path, spec)
    assert st == 200 and body["ok"]
    assert isinstance(seen["cmd"], list) and spec in seen["cmd"]
    assert not seen["kw"].get("shell")


def test_pip_install_nonzero_returns_error_and_trimmed_log(tmp_path, monkeypatch):
    _mkvenv(tmp_path)
    monkeypatch.setattr(v.subprocess, "run", lambda *a, **k: _CP(1, "x" * 5000, "boom"))
    body, st = v.pip_install(tmp_path, "pkg")
    assert st == 500 and body["error"] == "install failed"
    assert len(body["log"]) <= 1000 and body["log"].endswith("boom")


def test_pip_install_timeout(tmp_path, monkeypatch):
    _mkvenv(tmp_path)

    def run(*a, **k):
        raise subprocess.TimeoutExpired("pip", 300)

    monkeypatch.setattr(v.subprocess, "run", run)
    body, st = v.pip_install(tmp_path, "pkg")
    assert st == 500 and "timed out" in body["error"]


def test_pip_install_uv_fallback(tmp_path, monkeypatch):
    _mkvenv(tmp_path, pip=False)
    seen = {}
    monkeypatch.setattr(v.shutil, "which", lambda n: "/usr/bin/uv")
    monkeypatch.setattr(v.subprocess, "run",
                        lambda cmd, **k: seen.update(cmd=cmd) or _CP(0))
    body, st = v.pip_install(tmp_path, "pkg")
    assert st == 200
    assert seen["cmd"][:3] == ["/usr/bin/uv", "pip", "install"] and "pkg" in seen["cmd"]


def test_pip_install_no_venv_no_uv(tmp_path, monkeypatch):
    monkeypatch.setattr(v.shutil, "which", lambda n: None)
    called = []
    monkeypatch.setattr(v.subprocess, "run", lambda *a, **k: called.append(1))
    body, st = v.pip_install(tmp_path, "pkg")
    assert st == 500 and "pip" in body["error"] and not called


def test_pip_install_falls_back_to_git_on_failure(tmp_path, monkeypatch):
    """The published PyPI name doesn't resolve → retry from the catalog git URL."""
    _mkvenv(tmp_path)
    calls = []

    def run(cmd, **k):
        calls.append(cmd[-1])
        if cmd[-1].startswith("pkg @ git+"):
            return _CP(0, "installed from git")
        return _CP(1, "", "not found in the package registry")

    monkeypatch.setattr(v.subprocess, "run", run)
    body, st = v.pip_install(tmp_path, "pkg", "pkg @ git+https://x/pkg")
    assert st == 200 and body["ok"]
    assert calls == ["pkg", "pkg @ git+https://x/pkg"]


def test_pip_install_both_specs_fail_reports_tried(tmp_path, monkeypatch):
    _mkvenv(tmp_path)
    monkeypatch.setattr(v.subprocess, "run", lambda *a, **k: _CP(1, "", "boom"))
    body, st = v.pip_install(tmp_path, "pkg", "pkg @ git+https://x/pkg")
    assert st == 500 and body["error"] == "install failed"
    assert body["tried"] == ["pkg", "pkg @ git+https://x/pkg"]


def test_pip_install_no_fallback_single_attempt(tmp_path, monkeypatch):
    _mkvenv(tmp_path)
    calls = []
    monkeypatch.setattr(v.subprocess, "run",
                        lambda cmd, **k: calls.append(cmd[-1]) or _CP(1, "", "boom"))
    body, st = v.pip_install(tmp_path, "pkg")
    assert st == 500 and body["error"] == "install failed" and "tried" not in body
    assert calls == ["pkg"]


def test_enable_builds_git_fallback_from_repo(ws, monkeypatch):
    """plugin_enable hands pip_install a `<spec> @ git+<repo>` fallback."""
    monkeypatch.setattr(v, "load_plugins", lambda: [
        {"name": "knowledge-layer", "pip": "viva-knowledge-layer",
         "repo": "https://github.com/vivarium-collective/viva-knowledge-layer"}])
    seen = {}

    def fake(ws_root, spec, fallback=None):
        seen["spec"], seen["fallback"] = spec, fallback
        return {"ok": True, "log": ""}, 200

    monkeypatch.setattr(v, "pip_install", fake)
    body, st = v.plugin_enable(ws, {"name": "knowledge-layer"})
    assert st == 200
    assert seen["spec"] == "viva-knowledge-layer"
    assert seen["fallback"] == (
        "viva-knowledge-layer @ git+https://github.com/vivarium-collective/viva-knowledge-layer")


def test_enable_git_fallback_preserves_extras_and_ref(ws, monkeypatch):
    monkeypatch.setattr(v, "load_plugins", lambda: [
        {"name": "parsimony-3d", "pip": "viva-parsimony[workbench]",
         "repo": "https://github.com/x/viva-parsimony", "ref": "v1.2"}])
    seen = {}
    monkeypatch.setattr(v, "pip_install",
                        lambda r, s, fallback=None: seen.update(spec=s, fallback=fallback) or ({"ok": True}, 200))
    v.plugin_enable(ws, {"name": "parsimony-3d"})
    assert seen["fallback"] == "viva-parsimony[workbench] @ git+https://github.com/x/viva-parsimony@v1.2"


def test_enable_no_repo_means_no_fallback(ws, monkeypatch):
    seen = {}
    monkeypatch.setattr(v, "pip_install",
                        lambda r, s, fallback=None: seen.update(fallback=fallback) or ({"ok": True}, 200))
    v.plugin_enable(ws, {"name": "parsimony-3d"})  # fixture entry has no repo
    assert seen["fallback"] is None


def test_enable_yaml_failure_after_install_is_clean_error(ws, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(v, "save_workspace", boom)
    body, st = v.plugin_enable(ws, {"name": "parsimony-3d"})
    assert st == 500
    assert body["installed"] is True
    assert body["error"].startswith("installed but not enabled:") and "disk full" in body["error"]
