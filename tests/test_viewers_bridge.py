"""The built-in viewer plugins (``viewers`` / ``simularium`` / ``saved-visualizations``) are
opt-in, standalone plugins — no always-on ``viewers-bridge`` umbrella.

The ``viewers`` plugin surfaces the workspace's contributed ``workbench_viewers`` (discovered
and launched in the env worker, via ``lib.analysis_viewers``) as a plugin panel + router.
These tests monkeypatch ``analysis_viewers`` so they are fast and deterministic — no real env
worker is spun.
"""
from __future__ import annotations

import yaml

from vivarium_workbench.lib import analysis_viewers


def _ws(tmp_path, plugins=()):
    data = {"name": "t"}
    if plugins:
        data["plugins"] = list(plugins)
    (tmp_path / "workspace.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return tmp_path


def test_viewer_plugins_are_off_by_default(inproc_client, tmp_path):
    """Opt-in: with no ``plugins:`` list, none of the viewer plugins load."""
    c = inproc_client(_ws(tmp_path))
    names = [p["name"] for p in c.get("/api/plugins/manifest").json()]
    assert "viewers" not in names
    assert "simularium" not in names
    assert "saved-visualizations" not in names


def test_viewers_plugin_loads_when_enabled(inproc_client, tmp_path):
    """Listed in ``plugins:``, the standalone ``viewers`` plugin loads on its own."""
    c = inproc_client(_ws(tmp_path, ["viewers"]))
    names = [p["name"] for p in c.get("/api/plugins/manifest").json()]
    assert "viewers" in names


def test_viewers_lists_discovered_descriptors(inproc_client, tmp_path, monkeypatch):
    viewer = {"id": "ptools", "title": "Pathway Tools", "kind": "launcher"}
    monkeypatch.setattr(analysis_viewers, "viewers_public", lambda ws_root: [viewer])

    c = inproc_client(_ws(tmp_path, ["viewers"]))
    r = c.get("/api/plugins/viewers/viewers")
    assert r.status_code == 200
    assert r.json() == [viewer]


def test_viewers_degrades_to_empty_when_worker_unavailable(inproc_client, tmp_path, monkeypatch):
    """An unavailable env worker yields ``[]`` with 200 — never a 500."""
    monkeypatch.setattr(analysis_viewers, "viewers_public", lambda ws_root: [])

    c = inproc_client(_ws(tmp_path, ["viewers"]))
    r = c.get("/api/plugins/viewers/viewers")
    assert r.status_code == 200
    assert r.json() == []


def test_launch_threads_context_through_to_resolve_launch(inproc_client, tmp_path, monkeypatch):
    captured = {}

    def fake_resolve(ws_root, uid, study=None, run=None, ctx=None):
        captured.update(ws_root=ws_root, uid=uid, study=study, run=run, ctx=ctx)
        return {"url": "http://viewer.example/open"}

    monkeypatch.setattr(analysis_viewers, "resolve_launch", fake_resolve)

    c = inproc_client(_ws(tmp_path, ["viewers"]))
    r = c.post(
        "/api/plugins/viewers/launch?study=my-study&run=run-42",
        json={"id": "ptools"},
    )
    assert r.status_code == 200
    assert r.json() == {"url": "http://viewer.example/open"}
    assert captured["study"] == "my-study"
    assert captured["run"] == "run-42"
