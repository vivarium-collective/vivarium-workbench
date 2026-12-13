"""E0.1 (workbench side): auto-evaluate must scope grading to each run's sim.

Mirror of the engine's regression. ``_evaluator_test_runner`` opened
``RunReader`` without a ``simulation_id`` filter, so runs sharing one study
``runs.db`` all graded on the pooled rows. A run is stored under
``simulation_id == run_id == run["name"]`` (``lib/study_run_post``), so two runs
in one db must grade on disjoint rows.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from vivarium_workbench.lib import auto_evaluate as ae


def _write_two_sim_db(runs_db: Path) -> None:
    conn = sqlite3.connect(runs_db)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS history ("
            " simulation_id TEXT NOT NULL, step INTEGER NOT NULL,"
            " global_time REAL, state TEXT NOT NULL,"
            " PRIMARY KEY (simulation_id, step))"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS simulations ("
            " simulation_id TEXT PRIMARY KEY, name TEXT, started_at TEXT NOT NULL,"
            " completed_at TEXT, elapsed_seconds REAL, composite_config TEXT, metadata TEXT)"
        )
        for sim_id, val in (("in-band", 5.0), ("out-band", 50.0)):
            conn.execute(
                "INSERT OR REPLACE INTO simulations (simulation_id, name, started_at)"
                " VALUES (?, ?, '2026-12-13T00:00:00Z')", (sim_id, sim_id))
            for step in range(3):
                conn.execute(
                    "INSERT OR REPLACE INTO history (simulation_id, step, global_time, state)"
                    " VALUES (?, ?, ?, ?)",
                    (sim_id, step, float(step), json.dumps({"obs": {"val": val}})))
        conn.commit()
    finally:
        conn.close()


_SPEC = {
    "schema_version": 4,
    "name": "colony-scope-regression",
    "tests": [{
        "name": "band-test",
        "measure": {"kind": "range_check_per_generation", "path": "obs.val",
                    "window": "full_lineage_from_gen_0"},
        "pass_if": {"op": "range", "low": 0, "high": 10},
    }],
}


def test_simulation_id_for_scopes_multi_sim_store(tmp_path: Path):
    runs_db = tmp_path / "runs.db"
    _write_two_sim_db(runs_db)
    # multi-sim store → scope to the named run
    assert ae._simulation_id_for({"name": "in-band"}, str(runs_db)) == "in-band"
    assert ae._simulation_id_for({"name": "out-band"}, str(runs_db)) == "out-band"
    # a run not present in the store → no scoping (fall back, don't read empty)
    assert ae._simulation_id_for({"name": "ghost"}, str(runs_db)) is None


def test_two_runs_in_one_db_grade_differently(tmp_path: Path):
    """Done-when (E0.1): two runs sharing one db grade on their OWN rows."""
    study_dir = tmp_path / "study"
    study_dir.mkdir()
    runs_db = study_dir / "runs.db"
    _write_two_sim_db(runs_db)

    def _run(name: str) -> dict:
        return {"name": name, "status": "completed", "emitter": {"store": str(runs_db)}}

    out_in = ae._evaluator_test_runner(study_dir, _SPEC, _run("in-band"), ws_root=None)
    out_out = ae._evaluator_test_runner(study_dir, _SPEC, _run("out-band"), ws_root=None)

    assert out_in["band-test"]["result"] == "PASS", out_in
    assert out_out["band-test"]["result"] == "FAIL", out_out
