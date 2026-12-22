"""Phase 0 Task 3 — a version-controlled per-study run-history ledger.

runs.db is gitignored, so completed runs vanish from version control. On every
run completion we append a compact provenance record to a git-TRACKABLE
``studies/<slug>/runs/history.jsonl`` so past runs are retained in history.
See docs/plans Phase 0 / P0.4.
"""
import json
import time

from vivarium_workbench.lib import run_history_ledger as ledger
from vivarium_workbench.lib import composite_runs as cr


def _rec(run_id, **kw):
    base = {"run_id": run_id, "spec_id": "demo", "status": "completed",
            "started_at": 1.0, "completed_at": 2.0, "github_user": "octocat",
            "git_sha": "abc123", "git_dirty": 0, "env_id": None,
            "result_fingerprint": None, "params": {}}
    base.update(kw)
    return base


def test_append_creates_and_appends(tmp_path):
    study_dir = tmp_path / "studies" / "foo"
    study_dir.mkdir(parents=True)
    p1 = ledger.append_run_history(study_dir, _rec("r1"))
    p2 = ledger.append_run_history(study_dir, _rec("r2", status="failed"))
    assert p1 == p2 == study_dir / "runs" / "history.jsonl"
    lines = p1.read_text().splitlines()
    assert len(lines) == 2
    recs = [json.loads(ln) for ln in lines]
    assert [r["run_id"] for r in recs] == ["r1", "r2"]
    assert recs[0]["github_user"] == "octocat" and recs[0]["git_sha"] == "abc123"
    assert recs[1]["status"] == "failed"


def test_append_idempotent_per_run_id(tmp_path):
    study_dir = tmp_path / "studies" / "foo"
    study_dir.mkdir(parents=True)
    ledger.append_run_history(study_dir, _rec("r1"))
    ledger.append_run_history(study_dir, _rec("r1"))  # same run_id again
    lines = (study_dir / "runs" / "history.jsonl").read_text().splitlines()
    assert len(lines) == 1


def test_append_noop_without_study(tmp_path):
    assert ledger.append_run_history(None, _rec("r1")) is None


def test_append_creates_missing_runs_dir(tmp_path):
    """A study dir with no runs/ subdir yet still gets the ledger written."""
    study_dir = tmp_path / "studies" / "bar"
    study_dir.mkdir(parents=True)
    assert not (study_dir / "runs").exists()
    p = ledger.append_run_history(study_dir, _rec("r1"))
    assert p.exists() and p.read_text().strip()


def test_complete_metadata_appends_history(tmp_path):
    """complete_metadata on a study runs.db appends the run to its ledger; a
    workspace-level (.pbg) runs.db does NOT (no study)."""
    ws = tmp_path / "ws"
    study_db = ws / "studies" / "foo" / "runs.db"
    conn = cr.connect(study_db)
    cr.save_metadata(conn, spec_id="demo", run_id="r1", params={}, label=None,
                     started_at=time.time(), n_steps=1, workspace=ws,
                     study_slug="foo")
    cr.complete_metadata(conn, run_id="r1", n_steps=1, status="completed",
                         workspace=ws)
    hist = ws / "studies" / "foo" / "runs" / "history.jsonl"
    assert hist.exists()
    rec = json.loads(hist.read_text().splitlines()[0])
    assert rec["run_id"] == "r1" and rec["status"] == "completed"

    # A workspace-level scratch DB has no study -> no ledger.
    scratch = ws / ".pbg" / "composite-runs.db"
    c2 = cr.connect(scratch)
    cr.save_metadata(c2, spec_id="demo", run_id="s1", params={}, label=None,
                     started_at=time.time(), n_steps=1, workspace=ws)
    cr.complete_metadata(c2, run_id="s1", n_steps=1, status="completed",
                         workspace=ws)
    assert not (ws / ".pbg" / "runs" / "history.jsonl").exists()
