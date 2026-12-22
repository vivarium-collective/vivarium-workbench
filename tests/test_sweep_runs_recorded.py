"""Phase 0 Task 4 — sweeps/ensembles stop vanishing.

tool_run_ensemble wrapped viva_basic_processes.ensemble.run_ensemble and wrote
NOTHING to any runs DB, so a swept run never appeared in the Simulations view.
Record each sweep as one parent run (the grid in params_json) through the
save_metadata chokepoint, so it lands in the runs DB with full provenance +
history. See docs/plans Phase 0 / P0.2.
"""
import json

from vivarium_workbench.lib import composite_runs as cr


def _fake_grid(*_a, **_k):
    return {"grid": [{"x": 0, "value": 1.0}, {"x": 1, "value": 2.0}],
            "value_min": 1.0, "value_max": 2.0, "value_spread": 1.0}


def test_ensemble_sweep_records_runs_meta(tmp_path, monkeypatch):
    import viva_basic_processes.ensemble as ens
    monkeypatch.setattr(ens, "run_ensemble", _fake_grid)
    from vivarium_workbench.lib import mcp_server
    ws = tmp_path / "ws"
    (ws / ".pbg").mkdir(parents=True)

    res = mcp_server.tool_run_ensemble(
        ws, "pkg.mod.gen", sweep={"severity": [0, 1]}, observable="a.b", steps=5)

    assert "error" not in res
    assert res.get("run_id")                     # the recorded parent run
    conn = cr.connect(ws / ".pbg" / "composite-runs.db")
    rows = conn.execute(
        "SELECT run_id, spec_id, status, params_json FROM runs_meta").fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0]["spec_id"] == "pkg.mod.gen"
    assert rows[0]["status"] == "completed"
    assert json.loads(rows[0]["params_json"])["sweep"] == {"severity": [0, 1]}


def test_ensemble_sweep_records_into_study_db_when_scoped(tmp_path, monkeypatch):
    import viva_basic_processes.ensemble as ens
    monkeypatch.setattr(ens, "run_ensemble", _fake_grid)
    from vivarium_workbench.lib import mcp_server
    ws = tmp_path / "ws"
    (ws / "studies" / "foo").mkdir(parents=True)

    res = mcp_server.tool_run_ensemble(
        ws, "pkg.mod.gen", sweep={"severity": [0, 1]}, observable="a.b",
        steps=5, study_slug="foo")

    assert res.get("run_id")
    conn = cr.connect(ws / "studies" / "foo" / "runs.db")
    n = conn.execute("SELECT COUNT(*) FROM runs_meta").fetchone()[0]
    conn.close()
    assert n == 1
    # and the study-scoped sweep lands in the study's run-history ledger too.
    assert (ws / "studies" / "foo" / "runs" / "history.jsonl").exists()


def test_ensemble_unexpected_error_marks_failed_not_running(tmp_path, monkeypatch):
    """An unexpected exception from run_ensemble (not Value/RuntimeError) must
    still finalize the parent row as 'failed' — never leave it stuck 'running'
    (and must not leak the open connection). The error still propagates."""
    import pytest
    import viva_basic_processes.ensemble as ens

    def boom(*_a, **_k):
        raise KeyError("explode")

    monkeypatch.setattr(ens, "run_ensemble", boom)
    from vivarium_workbench.lib import mcp_server
    ws = tmp_path / "ws"
    (ws / ".pbg").mkdir(parents=True)
    with pytest.raises(KeyError):
        mcp_server.tool_run_ensemble(ws, "pkg.mod.gen", sweep={"x": [0]},
                                     observable="a.b", steps=2)
    conn = cr.connect(ws / ".pbg" / "composite-runs.db")
    rows = conn.execute("SELECT status FROM runs_meta").fetchall()
    conn.close()
    assert len(rows) == 1 and rows[0]["status"] == "failed"


def test_ensemble_missing_args_records_nothing(tmp_path):
    """A sweep that never runs (bad args) records no run."""
    from vivarium_workbench.lib import mcp_server
    ws = tmp_path / "ws"
    (ws / ".pbg").mkdir(parents=True)
    out = mcp_server.tool_run_ensemble(ws, "", sweep=None, observable="")
    assert "error" in out
    assert not (ws / ".pbg" / "composite-runs.db").exists()
