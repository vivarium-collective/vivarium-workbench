"""Warm fast-path for short local composite runs (plan 2027 §1.2).

A SHORT LOCAL run executes synchronously in the warm env-worker (reusing its
loaded stack + core) instead of a cold ``run-composite`` subprocess. Opt-in via
VIVARIUM_WORKBENCH_WARM_RUN, gated to short local runs, with a fail-safe fallback
to the detached subprocess. These pin the gating + fallback (fast, mocked pool)
and the real synchronous completion (one real run).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from vivarium_workbench.lib import cli_runs, smoke
from vivarium_workbench.lib import composite_test_run_views as ctv


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="warm-ws", with_example_study=True)


# --------------------------------------------------------------------------- #
# Gating (fast, no run)
# --------------------------------------------------------------------------- #
def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("VIVARIUM_WORKBENCH_WARM_RUN", raising=False)
    assert ctv._warm_run_enabled() is False
    # ...so _try_warm_run short-circuits to the cold path without touching the pool
    assert ctv._try_warm_run(Path("."), Path("r.json"), "rid", 60, "local") is False


def test_enabled_by_env(monkeypatch):
    for v in ("1", "true", "on", "YES"):
        monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN", v)
        assert ctv._warm_run_enabled() is True
    monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN", "0")
    assert ctv._warm_run_enabled() is False


def _fake_pool(monkeypatch, result):
    """Point env_worker_pool.get_pool() at a stub whose .call returns ``result``."""
    calls = {}

    class _Pool:
        def call(self, ws_root, method, params):
            calls["method"] = method
            calls["params"] = params
            if isinstance(result, Exception):
                raise result
            return result

    import vivarium_workbench.lib.env_worker_pool as pool_mod
    monkeypatch.setattr(pool_mod, "get_pool", lambda: _Pool())
    return calls


def test_warm_run_routes_to_pool_op(monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN", "1")
    calls = _fake_pool(monkeypatch, {"ok": True, "return_code": 0})
    assert ctv._try_warm_run(Path("."), Path("r.json"), "rid", 60, "local") is True
    assert calls["method"] == "run_composite"
    assert calls["params"]["request_path"].endswith("r.json")


def test_long_run_skips_warm(monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN", "1")
    _fake_pool(monkeypatch, {"ok": True})
    monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN_MAX_STEPS", "200")
    assert ctv._try_warm_run(Path("."), Path("r.json"), "rid", 5000, "local") is False


def test_deployment_run_skips_warm(monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN", "1")
    _fake_pool(monkeypatch, {"ok": True})
    assert ctv._try_warm_run(Path("."), Path("r.json"), "rid", 60, "deployment") is False


def test_pool_error_falls_back(monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN", "1")
    _fake_pool(monkeypatch, RuntimeError("worker down"))
    # Fail-safe: a pool/worker error never fails the run, it takes the cold path.
    assert ctv._try_warm_run(Path("."), Path("r.json"), "rid", 60, "local") is False


def test_worker_not_ok_falls_back(monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN", "1")
    _fake_pool(monkeypatch, {"ok": False, "error": "boom"})
    assert ctv._try_warm_run(Path("."), Path("r.json"), "rid", 60, "local") is False


# --------------------------------------------------------------------------- #
# Real synchronous completion (one real run)
# --------------------------------------------------------------------------- #
def _status(ws: Path, run_id: str):
    for db in ws.rglob("*.db"):
        try:
            c = sqlite3.connect(str(db))
            row = c.execute("select status from runs_meta where run_id=?", (run_id,)).fetchone()
            c.close()
            if row:
                return row[0]
        except Exception:  # noqa: BLE001
            pass
    return None


def test_warm_run_completes_synchronously(ws: Path, monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_WARM_RUN", "1")
    resp, code = cli_runs.run_composite(ws, "pbg_smoke.composites.lotka-volterra", steps=40)
    # The warm path runs it IN the worker and returns only once done, so the run
    # is already completed in runs.db (no polling) — the subprocess path would
    # still be 'running' here.
    assert _status(ws, resp["run_id"]) == "completed"
