"""Continuity gate — a param-varied rerun records its lineage (plan 2027 §2.4).

The continuity gate is "a fresh session pulls, reproduces within tolerance, varies
one parameter and records a linked run." Reproduce-without-the-original-runs.db is
covered by the reproduce spine + the spatio-flux reproduce workflow; this pins the
remaining piece — ``cli_runs.rerun`` with a changed parameter records
``reran_from`` (the original run) on the new run's durable manifest, so the lineage
is explicit. Composite-origin lineage used to be unwired (`run_composite` had no
``reran_from`` seam); these tests pin that it now threads end to end.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from vivarium_workbench.lib import cli_runs, smoke
from vivarium_workbench.lib import composite_test_run_views as ctv


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="lineage-ws")


def _manifest(ws: Path, run_id: str) -> dict:
    for db in ws.rglob("*.db"):
        try:
            conn = sqlite3.connect(str(db))
            row = conn.execute(
                "select manifest_json from runs_meta where run_id=?", (run_id,)
            ).fetchone()
            conn.close()
            if row and row[0]:
                return json.loads(row[0])
        except Exception:  # noqa: BLE001
            pass
    return {}


def test_run_composite_carries_reran_from(ws: Path):
    # The request + durable manifest record the original run when reran_from is set.
    body = {"id": "pbg_smoke.composites.lotka-volterra", "steps": 10,
            "reran_from": "the-original-run"}
    resp, code = ctv.composite_test_run(ws, body)
    assert code in (200, 202)
    time.sleep(0.5)
    assert _manifest(ws, resp["run_id"]).get("reran_from") == "the-original-run"


def test_rerun_with_changed_param_links_to_original(ws: Path):
    r, _ = cli_runs.run_composite(
        ws, "pbg_smoke.composites.lotka-volterra", steps=20, params={"alpha": 1.1})
    original = r["run_id"]
    time.sleep(0.6)
    rr, _ = cli_runs.rerun(ws, original, params={"alpha": 1.4})
    derived = rr["run_id"]
    assert derived != original
    # the derived (param-varied) run records its lineage back to the original
    assert _manifest(ws, derived).get("reran_from") == original


def test_plain_run_has_no_reran_from(ws: Path):
    r, _ = cli_runs.run_composite(ws, "pbg_smoke.composites.lotka-volterra", steps=10)
    time.sleep(0.5)
    assert _manifest(ws, r["run_id"]).get("reran_from") is None
