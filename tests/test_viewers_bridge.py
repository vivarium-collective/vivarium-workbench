"""Task 4: the always-on ``viewers-bridge`` built-in plugin.

The bridge surfaces the workspace's contributed ``workbench_viewers`` (discovered and
launched in the env worker, via ``lib.analysis_viewers``) as a plugin panel + router,
so the Explore tab can be retired without losing any view. These tests monkeypatch
``analysis_viewers`` so they are fast and deterministic — no real env worker is spun.
"""
from __future__ import annotations

from vivarium_workbench.lib import analysis_viewers


def _ws(tmp_path):
    (tmp_path / "workspace.yaml").write_text("name: t\n", encoding="utf-8")
    return tmp_path


def test_bridge_is_loaded_for_every_workspace(inproc_client, tmp_path):
    """Always-on: the built-in bridge loads WITHOUT any ``plugins:`` opt-in."""
    c = inproc_client(_ws(tmp_path))
    names = [p["name"] for p in c.get("/api/plugins/manifest").json()]
    assert "viewers-bridge" in names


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
