"""Phase 0 Task 1 — every run records the GitHub user + git commit/dirty as
queryable runs_meta columns (not only JSON-buried in manifest_json).

Regression target: github_user was captured NOWHERE, even though
github_auth._gh_login() already provides it; git_sha/dirty lived only inside
manifest_json.code_version. See docs/plans Phase 0.
"""
import subprocess
import time

import pytest

from vivarium_workbench.lib import composite_runs as cr
from vivarium_workbench.lib import github_auth


@pytest.fixture(autouse=True)
def _clear_gh_user_cache():
    """The run's github_user lookup is memoized per process; clear it around
    each test so a monkeypatched _gh_login is reflected (and no cross-test
    bleed)."""
    fn = getattr(cr, "_github_user_for_runs", None)
    if fn is not None:
        fn.cache_clear()
    yield
    fn = getattr(cr, "_github_user_for_runs", None)
    if fn is not None:
        fn.cache_clear()


def _init_git_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    import os
    env = {**os.environ, **env}
    subprocess.run(["git", "init", "-q"], cwd=path, check=True, env=env)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "--allow-empty", "-qm", "init"], cwd=path, check=True, env=env)
    return path


def test_build_run_manifest_captures_github_user(tmp_path, monkeypatch):
    ws = _init_git_repo(tmp_path / "ws")
    monkeypatch.setattr(github_auth, "_gh_login", lambda: "octocat")
    m = cr.build_run_manifest(
        spec_id="demo", params={}, n_steps=1, emitter="sqlite",
        emit_paths=[], runtime={}, origin="local", ws_root=ws)
    cv = m.get("code_version") or {}
    assert cv.get("github_user") == "octocat"
    assert cv.get("git_sha")              # real commit on the temp repo
    assert "git_dirty" in cv


def test_save_metadata_writes_user_commit_columns(tmp_path, monkeypatch):
    ws = _init_git_repo(tmp_path / "ws")
    monkeypatch.setattr(github_auth, "_gh_login", lambda: "octocat")
    manifest = cr.build_run_manifest(
        spec_id="demo", params={}, n_steps=1, emitter="sqlite",
        emit_paths=[], runtime={}, origin="local", ws_root=ws)
    conn = cr.connect(tmp_path / "runs.db")
    cr.save_metadata(conn, spec_id="demo", run_id="r1", params={}, label=None,
                     started_at=time.time(), n_steps=1,
                     workspace=ws, study_slug="s1", manifest=manifest)
    row = conn.execute(
        "SELECT github_user, git_sha, git_dirty FROM runs_meta WHERE run_id='r1'"
    ).fetchone()
    assert row["github_user"] == "octocat"
    assert row["git_sha"]
    assert row["git_dirty"] in (0, 1)


def test_save_metadata_no_user_when_not_signed_in(tmp_path, monkeypatch):
    """Not signed into GitHub -> github_user is NULL and the run still records
    (a run must never fail because GH auth is absent)."""
    ws = _init_git_repo(tmp_path / "ws")
    monkeypatch.setattr(github_auth, "_gh_login", lambda: None)
    manifest = cr.build_run_manifest(
        spec_id="demo", params={}, n_steps=1, emitter="sqlite",
        emit_paths=[], runtime={}, origin="local", ws_root=ws)
    conn = cr.connect(tmp_path / "runs.db")
    cr.save_metadata(conn, spec_id="demo", run_id="r1", params={}, label=None,
                     started_at=time.time(), n_steps=1,
                     workspace=ws, study_slug="s1", manifest=manifest)
    row = conn.execute(
        "SELECT github_user, status FROM runs_meta WHERE run_id='r1'").fetchone()
    assert row["github_user"] is None
    assert row["status"] == "running"


def test_simulations_row_exposes_ran_by(tmp_path):
    """The Simulations view surfaces who ran each run (github_user) as
    ``ran_by``, read from the queryable column."""
    from vivarium_workbench.lib.simulations_index import list_simulations
    ws = tmp_path / "ws"
    (ws / "studies" / "foo").mkdir(parents=True)
    conn = cr.connect(ws / "studies" / "foo" / "runs.db")
    cr.save_metadata(conn, spec_id="pkg.y", run_id="r1", params={}, label="",
                     started_at=20.0, n_steps=3, log_path=None)
    conn.execute("UPDATE runs_meta SET github_user='octocat', git_sha='abc123'"
                 " WHERE run_id='r1'")
    conn.commit()
    conn.close()
    rows = list_simulations(ws)
    row = next(r for r in rows if r["run_id"] == "r1")
    assert row["ran_by"] == "octocat"


def test_github_user_lookup_memoized_per_process(tmp_path, monkeypatch):
    """build_run_manifest must not shell out `gh api user` on every run: the
    github_user lookup is memoized, so many manifest builds hit _gh_login once
    (it blocks up to 5s offline — a per-run regression otherwise)."""
    calls = {"n": 0}

    def counting():
        calls["n"] += 1
        return "octocat"

    monkeypatch.setattr(github_auth, "_gh_login", counting)
    ws = _init_git_repo(tmp_path / "ws")
    for _ in range(3):
        cr.build_run_manifest(spec_id="demo", params={}, n_steps=1,
                              emitter="sqlite", emit_paths=[], runtime={},
                              origin="local", ws_root=ws)
    assert calls["n"] == 1


def test_migrate_runs_meta_idempotent(tmp_path):
    """Old 8-column DB gains the new columns exactly once; a second migrate is a
    no-op."""
    import sqlite3
    db = tmp_path / "old.db"
    c = sqlite3.connect(str(db))
    c.execute(
        "CREATE TABLE runs_meta (run_id TEXT PRIMARY KEY, spec_id TEXT NOT NULL,"
        " label TEXT, params_json TEXT, started_at REAL NOT NULL, completed_at"
        " REAL, n_steps INTEGER, status TEXT NOT NULL, sim_name TEXT)")
    c.commit()
    cr._migrate_runs_meta(c)
    cr._migrate_runs_meta(c)  # second call must not raise
    cols = {r[1] for r in c.execute("PRAGMA table_info(runs_meta)")}
    assert {"github_user", "git_sha", "git_dirty"} <= cols
