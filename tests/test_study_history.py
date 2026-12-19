"""Tests for lib/study_history — the read-only per-study version record.

Each fixture builds a real git workspace in tmp_path so the git-backed reader is
exercised against actual `git log/show/diff` output (no mocking of git).
"""
import datetime
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from vivarium_workbench.lib.study_history import (
    is_git_workspace,
    study_commit_history,
    study_history,
    study_text_diff,
    study_tracked_paths,
    study_version_at,
)


def _git(ws: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(ws), *args], check=True,
                   capture_output=True, text=True)


def _init_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    _git(ws, "init", "-q")
    _git(ws, "config", "user.email", "t@example.com")
    _git(ws, "config", "user.name", "Test")
    _git(ws, "config", "commit.gpgsign", "false")
    return ws


def _write_study(ws: Path, slug: str, body: str) -> None:
    d = ws / "studies" / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / "study.yaml").write_text(body)


def _commit(ws: Path, msg: str) -> None:
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", msg)


_STUDY = "schema_version: 4\nname: alpha\nverdict: {v}\nbaseline:\n  - name: b\n"


def _add_run(ws: Path, slug: str, run_id="run-1", name="baseline",
             started="2026-02-01T00:00:00", completed="2026-02-01T00:01:00") -> None:
    """A process_bigraph SQLiteEmitter-shaped runs.db with one run."""
    d = ws / "studies" / slug
    d.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(d / "runs.db"))
    conn.executescript(
        """
        CREATE TABLE simulations (
            simulation_id TEXT PRIMARY KEY, name TEXT,
            started_at TEXT, completed_at TEXT, elapsed_seconds REAL
        );
        CREATE TABLE history (
            simulation_id TEXT, step INTEGER, global_time REAL, state TEXT
        );
        """
    )
    conn.execute("INSERT INTO simulations VALUES (?,?,?,?,?)",
                 (run_id, name, started, completed, 60.0))
    conn.execute("INSERT INTO history VALUES (?,?,?,?)",
                 (run_id, 0, 0.0, json.dumps({"x": 1})))
    conn.commit()
    conn.close()


@pytest.fixture
def tmp_git_ws(tmp_path):
    ws = _init_ws(tmp_path)
    _write_study(ws, "alpha", _STUDY.format(v="pending"))
    _commit(ws, "seed study")
    _write_study(ws, "alpha", _STUDY.format(v="supported"))
    _commit(ws, "edit verdict")
    return ws, "alpha"


@pytest.fixture
def tmp_git_ws_no_composite(tmp_path):
    ws = _init_ws(tmp_path)
    _write_study(ws, "beta", "schema_version: 4\nname: beta\nstatus: planned\n")
    _commit(ws, "seed beta")
    return ws, "beta"


@pytest.fixture
def tmp_git_ws_many(tmp_path):
    ws = _init_ws(tmp_path)
    for i in range(5):
        _write_study(ws, "gamma", f"schema_version: 4\nname: gamma\nn: {i}\nbaseline:\n  - name: b\n")
        _commit(ws, f"edit {i}")
    return ws, "gamma"


def test_commit_history_lists_study_yaml_commits(tmp_git_ws):
    ws, slug = tmp_git_ws
    hist = study_commit_history(ws, slug)
    assert [h["subject"] for h in hist] == ["edit verdict", "seed study"]  # newest first
    assert all(any("study.yaml" in p for p in h["touched"]) for h in hist)
    assert all(h["sha"] and h["short"] and h["timestamp"] for h in hist)


def test_history_empty_on_non_git_workspace(tmp_path):
    ws = tmp_path / "plain"
    (ws / "studies" / "s").mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: t\n")
    (ws / "studies" / "s" / "study.yaml").write_text("name: s\n")
    assert study_commit_history(ws, "s") == []
    assert is_git_workspace(ws) is False


def test_tracked_paths_without_composite_is_just_study_yaml(tmp_git_ws_no_composite):
    ws, slug = tmp_git_ws_no_composite
    assert study_tracked_paths(ws, slug) == [f"studies/{slug}/study.yaml"]


def test_history_respects_limit(tmp_git_ws_many):
    ws, slug = tmp_git_ws_many
    assert len(study_commit_history(ws, slug, limit=2)) == 2
    assert len(study_commit_history(ws, slug)) == 5


# ── Task 2: view a past version + text diff ─────────────────────────────────

def test_version_at_returns_old_study_yaml(tmp_git_ws):
    ws, slug = tmp_git_ws
    first = study_commit_history(ws, slug)[-1]["sha"]  # oldest
    text = study_version_at(ws, slug, first, f"studies/{slug}/study.yaml")
    assert "verdict: pending" in text


def test_text_diff_shows_the_change(tmp_git_ws):
    ws, slug = tmp_git_ws
    h = study_commit_history(ws, slug)
    d = study_text_diff(ws, slug, h[-1]["sha"], h[0]["sha"], f"studies/{slug}/study.yaml")
    assert "-verdict: pending" in d and "+verdict: supported" in d


def test_diff_against_working_tree_when_b_none(tmp_git_ws):
    ws, slug = tmp_git_ws
    # Working tree == HEAD, so diff(HEAD, None) is empty.
    head = study_commit_history(ws, slug)[0]["sha"]
    assert study_text_diff(ws, slug, head, None, f"studies/{slug}/study.yaml") == ""


def test_version_rejects_path_outside_tracked(tmp_git_ws):
    ws, slug = tmp_git_ws
    with pytest.raises(ValueError):
        study_version_at(ws, slug, "HEAD", "../../etc/passwd")


def test_version_rejects_bad_ref(tmp_git_ws):
    ws, slug = tmp_git_ws
    with pytest.raises(ValueError):
        study_version_at(ws, slug, "--output=/tmp/x", f"studies/{slug}/study.yaml")


# ── Task 3: merge runs into the timeline ────────────────────────────────────

@pytest.fixture
def tmp_git_ws_with_run(tmp_git_ws):
    ws, slug = tmp_git_ws
    _add_run(ws, slug)
    return ws, slug


@pytest.fixture
def tmp_plain_ws_with_run(tmp_path):
    ws = tmp_path / "plain"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    _add_run(ws, "alpha")
    return ws, "alpha"


def test_history_merges_runs_and_commits_time_desc(tmp_git_ws_with_run):
    ws, slug = tmp_git_ws_with_run
    h = study_history(ws, slug)
    assert h["git_available"] is True
    kinds = {e["kind"] for e in h["entries"]}
    assert "run" in kinds and "commit" in kinds
    eps = [datetime.datetime.fromisoformat(e["timestamp"]).timestamp()
           for e in h["entries"]]
    assert eps == sorted(eps, reverse=True)


def test_runs_only_when_not_git(tmp_plain_ws_with_run):
    ws, slug = tmp_plain_ws_with_run
    h = study_history(ws, slug)
    assert h["git_available"] is False
    assert [e["kind"] for e in h["entries"]] == ["run"]


# ── Review fix #1: a commit that touches a declared composite ───────────────
# study_tracked_paths lists the composite DIRECTORY, but `git log --name-only`
# reports the FILE that changed under it. The version/diff viewer is handed that
# file path (touched[0]), so it must be accepted — while `..` stays blocked.

@pytest.fixture
def tmp_git_ws_composite(tmp_path):
    ws = _init_ws(tmp_path)
    (ws / "composites" / "mymodel").mkdir(parents=True)
    (ws / "composites" / "mymodel" / "model.py").write_text("X = 1\n")
    _write_study(ws, "alpha",
                 "schema_version: 4\nname: alpha\nbaseline:\n"
                 "  - name: b\n    composite: mymodel\n")
    _commit(ws, "seed with composite")
    (ws / "composites" / "mymodel" / "model.py").write_text("X = 2\n")
    _commit(ws, "edit model")
    return ws, "alpha"


def test_tracked_paths_includes_composite_dir(tmp_git_ws_composite):
    ws, slug = tmp_git_ws_composite
    tracked = study_tracked_paths(ws, slug)
    assert f"studies/{slug}/study.yaml" in tracked
    assert "composites/mymodel" in tracked


def test_version_at_accepts_composite_file(tmp_git_ws_composite):
    ws, slug = tmp_git_ws_composite
    hist = study_commit_history(ws, slug)
    model_commit = [h for h in hist
                    if any("model.py" in p for p in h["touched"])][0]
    text = study_version_at(ws, slug, model_commit["sha"],
                            "composites/mymodel/model.py")
    assert text is not None and "X =" in text


def test_tracked_path_rejects_dotdot_under_composite(tmp_git_ws_composite):
    ws, slug = tmp_git_ws_composite
    with pytest.raises(ValueError):
        study_version_at(ws, slug, "HEAD",
                         "composites/mymodel/../../../etc/passwd")
