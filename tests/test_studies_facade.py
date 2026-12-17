"""The public ``vivarium_workbench.studies`` facade: scaffold -> run -> grade,
then the investigation/discovery verbs, all in-process (no server, no LLM).

These exercise the same library orchestration the dashboard uses, but through
the thin public API a coder (or a tutorial notebook) is meant to call.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from vivarium_workbench import studies


def test_scaffold_run_grade_roundtrip(tmp_path):
    ws = studies.scaffold_workspace(tmp_path / "ws", name="demo")
    assert (Path(ws) / "studies" / "lotka-volterra-persists" / "study.yaml").is_file()

    resp = studies.run_study(ws, "lotka-volterra-persists", steps=20)
    # the run produced per-step observables, in-process
    assert "simulation_id" in resp
    assert resp["results"]["emitter"], "run returned no observables"

    rollup = studies.grade_study(ws, "lotka-volterra-persists")["outcome_rollup"]
    # the shipped study is pre-registered to PASS both persistence tests
    assert rollup["total"] == 2
    assert rollup["PASS"] == 2
    assert rollup["FAIL"] == 0


def test_load_study_exposes_behavior_tests(tmp_path):
    ws = studies.scaffold_workspace(tmp_path / "ws", name="demo")
    spec = studies.load_study(ws, "lotka-volterra-persists")
    names = {t["name"] for t in spec.get("behavior_tests", [])}
    assert {"prey-persists", "predator-persists"} <= names


def test_run_study_raises_on_unknown_slug(tmp_path):
    ws = studies.scaffold_workspace(tmp_path / "ws", name="demo")
    with pytest.raises(RuntimeError):
        studies.run_study(ws, "no-such-study", steps=5)


def test_investigation_and_deterministic_cycle_status(tmp_path):
    ws = studies.scaffold_workspace(tmp_path / "ws", name="demo")
    studies.make_investigation(ws, "LV persistence", "pbg_smoke.composites.lotka-volterra")
    assert (Path(ws) / "investigations" / "lv-persistence" / "investigation.yaml").is_file()

    # deterministic projection — no LLM, no network
    status = studies.cycle_status(ws, "lv-persistence")
    assert isinstance(status, str) and "verdicts" in status


def test_investigate_loop_runs_with_a_stub_fill(tmp_path):
    # The generation seam is the only place a model runs; a stub GenerationResult
    # makes the bounded loop deterministic (what a CI notebook demonstrates).
    from discovery_engine.phases.generation import GenerationResult

    ws = studies.scaffold_workspace(tmp_path / "ws", name="demo")
    studies.make_investigation(ws, "LV persistence", "pbg_smoke.composites.lotka-volterra")

    def fill(req):
        return GenerationResult(
            request_id=getattr(req, "id", None),
            artifact={"text": "stub"},
            filler={"kind": "ai", "id": "stub"},
            status="applied",
        )

    out = studies.investigate(
        ws, "lv-persistence", fill=fill, goal="demonstrate persistence", max_iterations=3
    )
    assert "stop_reason" in out
    assert isinstance(out.get("iterations"), int)
