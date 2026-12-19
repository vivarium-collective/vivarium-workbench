"""Endpoint tests for the read-only study history routes (Project A, Task 4):
``GET /api/study/{slug}/history|version|diff`` via the in-process client.
"""
import subprocess
from pathlib import Path

import pytest

_STUDY = "schema_version: 4\nname: alpha\nverdict: {v}\nbaseline:\n  - name: b\n"


def _git(ws: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(ws), *args], check=True,
                   capture_output=True, text=True)


@pytest.fixture
def git_ws(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    _git(ws, "init", "-q")
    _git(ws, "config", "user.email", "t@example.com")
    _git(ws, "config", "user.name", "Test")
    _git(ws, "config", "commit.gpgsign", "false")
    d = ws / "studies" / "alpha"
    d.mkdir(parents=True)
    (d / "study.yaml").write_text(_STUDY.format(v="pending"))
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "seed study")
    (d / "study.yaml").write_text(_STUDY.format(v="supported"))
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "edit verdict")
    return ws


@pytest.fixture
def plain_ws(tmp_path):
    ws = tmp_path / "plain"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    d = ws / "studies" / "alpha"
    d.mkdir(parents=True)
    (d / "study.yaml").write_text("name: alpha\n")
    return ws


def _commits(client):
    hist = client.get("/api/study/alpha/history").json()
    return [e for e in hist["entries"] if e["kind"] == "commit"]


def test_history_route_returns_entries(inproc_client, git_ws):
    c = inproc_client(workspace=git_ws)
    r = c.get("/api/study/alpha/history")
    assert r.status_code == 200
    data = r.json()
    assert data["git_available"] is True
    assert any(e["kind"] == "commit" for e in data["entries"])


def test_version_route_returns_old_text(inproc_client, git_ws):
    c = inproc_client(workspace=git_ws)
    oldest = _commits(c)[-1]["sha"]
    r = c.get(f"/api/study/alpha/version?ref={oldest}&path=studies/alpha/study.yaml")
    assert r.status_code == 200
    assert "verdict: pending" in r.json()["text"]


def test_diff_route_returns_unified_diff(inproc_client, git_ws):
    c = inproc_client(workspace=git_ws)
    commits = _commits(c)
    a, b = commits[-1]["sha"], commits[0]["sha"]
    r = c.get(f"/api/study/alpha/diff?a={a}&b={b}&path=studies/alpha/study.yaml")
    assert r.status_code == 200
    d = r.json()["diff"]
    assert "-verdict: pending" in d and "+verdict: supported" in d


def test_history_route_on_non_git_ws_is_200_empty(inproc_client, plain_ws):
    c = inproc_client(workspace=plain_ws)
    r = c.get("/api/study/alpha/history")
    assert r.status_code == 200
    assert r.json()["git_available"] is False


def test_version_route_rejects_traversal(inproc_client, git_ws):
    c = inproc_client(workspace=git_ws)
    r = c.get("/api/study/alpha/version?ref=HEAD&path=../../etc/passwd")
    assert r.status_code == 400
