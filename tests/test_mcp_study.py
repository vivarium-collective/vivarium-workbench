"""``vwb mcp`` study / investigation / discovery tools (lib/mcp_study.py).

Server-free: every tool body is a plain ``tool_*(ws_root, …)`` over the workspace
files. These scaffold a smoke workspace, add a study (referencing the smoke
lotka-volterra composite) and a minimal investigation, and drive the tools
directly — no FastAPI app, no fastmcp.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
import yaml

from vivarium_workbench.lib import mcp_server, mcp_study, smoke

STUDY_YAML = textwrap.dedent("""
    schema_version: 3
    name: demo-study
    title: Demo Study
    question: Does the system oscillate?
    hypothesis: prey and predator oscillate
    baseline:
      - name: base
        composite: pbg_smoke.composites.lotka-volterra
""")

INV_YAML = textwrap.dedent("""
    schema_version: 2
    name: demo-inv
    title: Demo Investigation
    question: Does the system oscillate?
    status: running
    acceptance_criteria:
      - id: ac1
        text: oscillation is demonstrated
    members:
      - demo-study
""")


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = smoke.scaffold_workspace(tmp_path, name="sci")
    sd = root / "studies" / "demo-study"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(STUDY_YAML)
    idir = root / "investigations" / "demo-inv"
    idir.mkdir(parents=True)
    (idir / "investigation.yaml").write_text(INV_YAML)
    return root


# --- surface ---------------------------------------------------------------- #
def test_science_tools_are_on_the_surface():
    names = set(mcp_server.TOOLS)
    assert {
        "list_studies", "study_detail", "study_results", "list_investigations",
        "investigation_detail", "run_study", "run_investigation",
        "discovery_status", "discovery_next", "discovery_apply",
    } <= names
    for _n, (fn, desc) in mcp_server.TOOLS.items():
        assert callable(fn) and isinstance(desc, str) and desc


# --- browse ----------------------------------------------------------------- #
def test_list_studies_and_detail(ws: Path):
    studies = mcp_study.tool_list_studies(ws)["studies"]
    assert [s["slug"] for s in studies] == ["demo-study"]
    assert studies[0]["title"] == "Demo Study"

    det = mcp_study.tool_study_detail(ws, "demo-study")
    assert det["slug"] == "demo-study"
    assert det["question"] == "Does the system oscillate?"
    assert det["baseline"] == ["base"]
    assert "verdict" in det and "key_metrics" in det and "tests" in det


def test_study_detail_missing_lists_available(ws: Path):
    out = mcp_study.tool_study_detail(ws, "nope")
    assert "error" in out and out["available"] == ["demo-study"]


def test_study_results_shape(ws: Path):
    out = mcp_study.tool_study_results(ws, "demo-study")
    assert out["slug"] == "demo-study"
    assert set(out) >= {"verdict", "key_metrics", "tests", "observables", "series", "has_runs"}
    assert out["has_runs"] is False  # no run recorded yet


def test_list_studies_surfaces_run_verdict_provenance(ws: Path):
    """list_studies/study_detail must surface a run-derived verdict with
    provenance: a study authored 'passed' whose latest run fails a test shows a
    run-sourced verdict, not the stale file value (P2)."""
    import time as _t
    import yaml as _y
    sd = ws / "studies" / "demo-study"
    spec = _y.safe_load((sd / "study.yaml").read_text())
    spec["pipeline_gate"] = {"gate_evaluator": {"result": "passed"}}
    spec["runs"] = [{
        "name": "r1", "run_id": "r1", "status": "completed",
        "timestamp": _t.time() - 1800,
        "outcomes": {"growth": {"result": "FAIL"}},
    }]
    (sd / "study.yaml").write_text(_y.safe_dump(spec, sort_keys=False))

    row = next(s for s in mcp_study.tool_list_studies(ws)["studies"]
               if s["slug"] == "demo-study")
    assert row["verdict"] == "failing-bio"          # run truth, not stale "passing"
    assert row["verdict_source"] == "run"
    assert 1700 < row["verdict_run_age_seconds"] < 1900

    det = mcp_study.tool_study_detail(ws, "demo-study")
    assert det["verdict"] == "failing-bio"
    assert det["verdict_source"] == "run"
    assert det["verdict_run_id"] == "r1"


def test_list_and_detail_investigation(ws: Path):
    invs = mcp_study.tool_list_investigations(ws)["investigations"]
    assert any(i["slug"] == "demo-inv" for i in invs)
    assert next(i for i in invs if i["slug"] == "demo-inv")["title"] == "Demo Investigation"

    det = mcp_study.tool_investigation_detail(ws, "demo-inv")
    assert det["slug"] == "demo-inv"
    assert det["members"] == ["demo-study"]
    assert "closed" in det["closure"]


# --- run -------------------------------------------------------------------- #
def test_run_study_inline_completes(ws: Path):
    out = mcp_study.tool_run_study(ws, "demo-study", steps=10, wait=True)
    assert out["status"] == "completed", out
    assert out["run_id"]
    assert out["n_points"] >= 2  # a real trajectory was emitted


# --- discovery -------------------------------------------------------------- #
def test_discovery_status_reads_closure(ws: Path):
    st = mcp_study.tool_discovery_status(ws, "demo-inv")
    assert "error" not in st, st
    assert "closed" in st["closure"]
    assert st["next_action"]


def test_discovery_next_emits_requests_with_goal(ws: Path):
    nx = mcp_study.tool_discovery_next(ws, "demo-inv", goal="show oscillation")
    assert "error" not in nx, nx
    reqs = nx["requests"]
    assert reqs and all({"id", "kind", "produces", "gate"} <= set(r) for r in reqs)
    # the goal is threaded into each request's context (steers generation)
    assert all(r["context"].get("goal") == "show oscillation" for r in reqs)


def test_discovery_apply_full_loop_writes_the_artifact(ws: Path):
    nx = mcp_study.tool_discovery_next(ws, "demo-inv")
    req = next(r for r in nx["requests"] if r["kind"] == "author_tests")
    result = {
        "request_id": req["id"],
        "artifact": {"study": "demo-study", "behavior_tests": [
            {"name": "oscillates", "measure": "prey_peak_count", "pass_if": {"op": ">=", "threshold": 2}}]},
        "filler": {"kind": "ai", "id": "claude"},
        "rationale": "LV structure implies oscillation",
        "confidence": 0.6,
    }
    out = mcp_study.tool_discovery_apply(ws, "demo-inv", req, result)
    assert out["ok"] is True, out
    spec = yaml.safe_load((ws / "studies" / "demo-study" / "study.yaml").read_text())
    assert any(t.get("name") == "oscillates" for t in (spec.get("behavior_tests") or []))


def test_discovery_apply_rejects_schema_invalid_result(ws: Path):
    nx = mcp_study.tool_discovery_next(ws, "demo-inv")
    req = nx["requests"][0]
    out = mcp_study.tool_discovery_apply(ws, "demo-inv", req, {"artifact": {}})  # no request_id
    assert out["ok"] is False and "schema" in out["error"]


def test_discovery_apply_rejects_request_id_mismatch(ws: Path):
    nx = mcp_study.tool_discovery_next(ws, "demo-inv")
    req = nx["requests"][0]
    result = {"request_id": "WRONG", "artifact": {"x": 1}, "filler": {"kind": "ai"}}
    out = mcp_study.tool_discovery_apply(ws, "demo-inv", req, result)
    assert out["ok"] is False and "does not match" in out["error"]


def test_discovery_apply_surfaces_engine_rejection(ws: Path):
    # interpret_finding layers onto a PRE-EXISTING finding; a fresh study has none,
    # so the engine refuses — the tool must surface that, not swallow it.
    nx = mcp_study.tool_discovery_next(ws, "demo-inv")
    req = next(r for r in nx["requests"] if r["kind"] == "interpret_finding")
    result = {
        "request_id": req["id"],
        "artifact": {"study": "demo-study", "finding": {"statement": "x", "explanation": "y"}},
        "filler": {"kind": "ai"}, "rationale": "r", "confidence": 0.5,
    }
    out = mcp_study.tool_discovery_apply(ws, "demo-inv", req, result)
    assert out["ok"] is False and out["kind"] == "interpret_finding"
