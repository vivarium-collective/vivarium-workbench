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
        "discovery_status", "discovery_progress", "discovery_next", "discovery_apply",
    } <= names
    for _n, (fn, desc) in mcp_server.TOOLS.items():
        assert callable(fn) and isinstance(desc, str) and desc


def test_investigation_nested_studies_are_visible(ws: Path):
    # inflect-sim-core's layout: a study lives ONLY under investigations/<inv>/studies/<slug>,
    # not at the top level. It used to be invisible to list_studies and unresolvable by
    # study_detail (available: []). Now the study tools resolve it nested-first.
    nested = ws / "investigations" / "demo-inv" / "studies" / "02-ensembles"
    nested.mkdir(parents=True)
    (nested / "study.yaml").write_text(STUDY_YAML.replace("demo-study", "02-ensembles"))

    slugs = [s["slug"] for s in mcp_study.tool_list_studies(ws)["studies"]]
    assert "02-ensembles" in slugs                    # nested study now listed
    assert "demo-study" in slugs                       # top-level still listed

    det = mcp_study.tool_study_detail(ws, "02-ensembles")
    assert det.get("error") is None
    assert det["slug"] == "02-ensembles"
    assert det["question"] == "Does the system oscillate?"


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


def _write_sqlite_run(study_dir: Path) -> None:
    """A minimal process_bigraph SQLiteEmitter-shaped runs.db (simulations +
    history, one state blob per step) with two observables."""
    import json
    import sqlite3

    db = study_dir / "runs.db"
    con = sqlite3.connect(str(db))
    con.executescript(
        "CREATE TABLE simulations (simulation_id TEXT PRIMARY KEY, name TEXT,"
        " started_at TEXT, completed_at TEXT, elapsed_seconds REAL);"
        "CREATE TABLE history (simulation_id TEXT, step INTEGER, global_time REAL, state TEXT);"
    )
    con.execute("INSERT INTO simulations VALUES (?,?,?,?,?)",
                ("r", "base", "t0", "t1", 1.0))
    for step in range(6):
        state = {"prey": 10.0 + step, "predator": 5.0 + step}
        con.execute("INSERT INTO history VALUES (?,?,?,?)",
                    ("r", step, float(step), json.dumps(state)))
    con.commit()
    con.close()


def test_study_results_surfaces_sqlite_series(ws: Path):
    """A runs.db-backed study must return its observable paths AND numeric series.

    Regression: tool_study_results read list_observables' legacy ``paths`` key,
    but that reader returns ``{"categories": {...}}`` — so observables/series came
    back empty for every study that had actually run (has_runs true, series {})."""
    _write_sqlite_run(ws / "studies" / "demo-study")
    out = mcp_study.tool_study_results(ws, "demo-study")
    assert out["has_runs"] is True
    assert "prey" in out["observables"] and "predator" in out["observables"]
    series = out["series"].get("series") or {}
    assert series.get("prey") == [10.0, 11.0, 12.0, 13.0, 14.0, 15.0]
    assert out["series"].get("time")  # a time axis is present


def test_study_results_discovers_zarr_run_store(ws: Path):
    """A study whose run store is an XArray ``runs.<id>.zarr`` (spatio-flux writes
    these and NO runs.db) must report has_runs true and return its series —
    discovery previously looked only for runs.db."""
    xr = pytest.importorskip("xarray")
    pytest.importorskip("zarr")
    DataTree = getattr(xr, "DataTree", None)
    if DataTree is None:  # older xarray shipped DataTree in the datatree pkg
        DataTree = pytest.importorskip("datatree").DataTree

    study_dir = ws / "studies" / "demo-study"
    base = "experiment_id=E/variant=0/lineage_seed=0"
    tree = DataTree.from_dict({
        base: xr.Dataset({"time_gen=1": ("t", [0.0, 1.0, 2.0])}),
        f"{base}/stores/species/prey": xr.Dataset({"generation=1": ("t", [10.0, 11.0, 12.0])}),
        f"{base}/stores/species/predator": xr.Dataset({"generation=1": ("t", [5.0, 6.0, 7.0])}),
    })
    tree.to_zarr(str(study_dir / "runs.E.zarr"))

    out = mcp_study.tool_study_results(ws, "demo-study")
    assert out["has_runs"] is True
    assert any("prey" in p for p in out["observables"])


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


def test_discovery_progress_is_render_ready(ws: Path):
    p = mcp_study.tool_discovery_progress(ws, "demo-inv")
    assert "error" not in p, p
    # engine half: closure (incl. the #333 testable-claim signal), counts, frontier
    assert "closed" in p["closure"] and "has_testable_claim" in p["closure"]
    # the engine's human-readable "why still open" list (incl. #333's no-testable-claim)
    assert "missing_content" in p["closure"]
    assert {"planned", "running", "done", "runs", "verdicts"} <= set(p["counts"])
    assert isinstance(p["frontier"], list)
    # every frontier item carries a stage slot (the engine's own, or the kind fallback)
    assert all("stage" in it for it in p["frontier"])
    assert set(p["frontier_by_stage"]) == {
        "Question", "Hypothesize", "Model", "Experiment", "Evaluate", "Synthesize"
    }
    # the by-stage tally counts exactly the staged frontier items
    staged = sum(1 for it in p["frontier"] if it.get("stage"))
    assert sum(p["frontier_by_stage"].values()) == staged
    assert isinstance(p["frontier_ready_to_fill"], int)
    assert isinstance(p["frontier_needs_human_sanction"], int)
    assert "engine_verdicts" in p
    # plain-language layer (FTU feedback #8): a report readable without engine jargon
    assert isinstance(p["summary_lines"], list) and len(p["summary_lines"]) == 3
    assert all(isinstance(s, str) and s for s in p["summary_lines"])
    assert isinstance(p["closure"]["reason_plain"], str) and p["closure"]["reason_plain"]
    assert isinstance(p["next_action_plain"], str) and p["next_action_plain"]
    assert isinstance(p["frontier_by_kind_plain"], dict)
    # verdict counts bucket every study, and sum to the member count
    v = p["counts"]["verdicts"]
    assert set(v) == {"pass", "fail", "mixed", "unassessed"}
    assert sum(v.values()) == len(p["studies"])
    # per-study rows carry the render fields, including the #333 claim signal
    assert isinstance(p["studies"], list)
    if p["studies"]:
        row = p["studies"][0]
        assert {"slug", "status", "verdict", "has_testable_claim",
                "key_metric", "latest_figure"} <= set(row)
        # the row verdict is the ENGINE's canonical value (knowledge.verdicts[slug]),
        # not the workbench's separate run-derived axis
        assert row["verdict"] == (p["engine_verdicts"].get(row["slug"]) or {}).get("verdict")
        # arms: baseline + variants with their changed params + latest run status (2b-iii)
        assert isinstance(row.get("arms"), list)
        assert all({"name", "changed_params", "run_id", "status"} <= set(a) for a in row["arms"])
    # cheap-polling layer (2b-i): cursor + events + changed flag
    assert isinstance(p["cursor"], float)
    assert isinstance(p["events"], list)
    assert isinstance(p["changed_since_cursor"], bool)
    # polling with the just-returned cursor as `since` reports no new activity
    again = mcp_study.tool_discovery_progress(ws, "demo-inv", since=p["cursor"])
    assert again["changed_since_cursor"] is False and again["events"] == []


def test_run_activity_cursor_and_events(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "runs.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE runs_meta (run_id TEXT, label TEXT, "
                "started_at REAL, completed_at REAL, status TEXT)")
    con.executemany("INSERT INTO runs_meta VALUES (?,?,?,?,?)", [
        ("r1", "core", 100.0, 110.0, "completed"),
        ("r2", "core", 200.0, None, "running"),
    ])
    con.commit(); con.close()
    monkeypatch.setattr(mcp_study, "_study_runs_db", lambda ws, slug: db)

    cursor, events = mcp_study._run_activity(tmp_path, ["s1"], since=0.0)
    assert cursor == 200.0  # latest activity timestamp
    seen = {(e["type"], e["t"]) for e in events}
    assert ("run_started", 100.0) in seen and ("run_graded", 110.0) in seen
    assert ("run_started", 200.0) in seen

    # the `since` filter returns only activity strictly after it
    cursor2, events2 = mcp_study._run_activity(tmp_path, ["s1"], since=110.0)
    assert cursor2 == 200.0
    assert [e["type"] for e in events2] == ["run_started"]  # only r2's start (t=200)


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


# --- P1: audit / figures / enriched detail (the Claude connector consuming more
#         of the studies infrastructure) ------------------------------------- #
def test_study_detail_surfaces_model_conclusions_provenance(ws: Path):
    det = mcp_study.tool_study_detail(ws, "demo-study")
    assert isinstance(det.get("model"), dict)
    assert "composite" in det["model"] and "parameters" in det["model"]
    assert "conclusions" in det                      # authored prose (may be None)
    assert "provenance" in det                       # None when no captured run


def test_study_audit_returns_the_three_reports(ws: Path):
    out = mcp_study.tool_study_audit(ws, "demo-study")
    assert out["slug"] == "demo-study"
    for key in ("rigor", "reproducibility", "test_sufficiency"):
        assert isinstance(out[key], dict)            # data OR an {unavailable} block


def test_study_audit_missing_lists_available(ws: Path):
    out = mcp_study.tool_study_audit(ws, "nope")
    assert "error" in out and out["available"] == ["demo-study"]


def test_study_figures_returns_metadata_without_image_bytes(ws: Path):
    out = mcp_study.tool_study_figures(ws, "demo-study")
    assert out["slug"] == "demo-study"
    assert isinstance(out["figures"], list) and out["count"] == len(out["figures"])
    for f in out["figures"]:
        assert "svg" not in f and "img" not in f     # heavy bytes stripped
        assert "has_image" in f and "title" in f


def test_audit_and_figures_reachable_through_call_tool(ws: Path):
    assert {"study_audit", "study_figures"} <= set(mcp_server.TOOLS)
    assert "slug" in mcp_server.call_tool(ws, "study_audit", {"slug": "demo-study"})
    assert "figures" in mcp_server.call_tool(ws, "study_figures", {"slug": "demo-study"})


# --- I3.2: create_investigation (the connector's first authoring tool) -------- #
def test_create_investigation_scaffolds_and_lists(ws: Path):
    r = mcp_study.tool_create_investigation(ws, "glucose-limitation", overview="Does growth track glucose?")
    assert r["created"] is True and r["slug"] == "glucose-limitation"
    slugs = [i["slug"] for i in mcp_study.tool_list_investigations(ws)["investigations"]]
    assert "glucose-limitation" in slugs


def test_create_investigation_rejects_duplicate_and_bad_name(ws: Path):
    mcp_study.tool_create_investigation(ws, "dup-inv")
    assert mcp_study.tool_create_investigation(ws, "dup-inv")["status"] == 409
    assert mcp_study.tool_create_investigation(ws, "Not Kebab!")["status"] == 400


def test_create_investigation_on_the_surface_and_via_call_tool(ws: Path):
    assert "create_investigation" in mcp_server.TOOLS
    assert mcp_server.call_tool(ws, "create_investigation", {"name": "via-call"})["created"] is True


def test_create_study_scaffolds_and_lists(ws: Path):
    r = mcp_study.tool_create_study(ws, "new-study", question="How does growth depend on glucose?")
    assert r["created"] is True and r["slug"] == "new-study"
    slugs = [s["slug"] for s in mcp_study.tool_list_studies(ws)["studies"]]
    assert "new-study" in slugs
    # the research question is persisted on the scaffold (live top-level question:)
    det = mcp_study.tool_study_detail(ws, "new-study")
    assert "glucose" in (det.get("question") or "").lower()


def test_create_study_rejects_duplicate_and_bad_name(ws: Path):
    assert mcp_study.tool_create_study(ws, "dup-study")["created"] is True
    assert mcp_study.tool_create_study(ws, "dup-study")["status"] == 409
    assert mcp_study.tool_create_study(ws, "Bad Name!")["status"] == 400


def test_create_study_joins_investigation_or_404(ws: Path):
    r = mcp_study.tool_create_study(ws, "member-study", investigation="demo-inv")
    assert r["created"] is True and r["investigation"] == "demo-inv"
    assert "member-study" in mcp_study.tool_investigation_detail(ws, "demo-inv")["members"]
    # an unknown investigation is a 404, not a silently-unassociated study
    assert mcp_study.tool_create_study(ws, "orphan", investigation="nope")["status"] == 404


def test_create_study_on_the_surface_and_via_call_tool(ws: Path):
    assert "create_study" in mcp_server.TOOLS
    assert mcp_server.call_tool(ws, "create_study", {"name": "via-call-study"})["created"] is True


def test_job_status_no_id_lists_recent(ws: Path):
    out = mcp_study.tool_job_status(ws, "")
    assert "jobs" in out and isinstance(out["jobs"], list)


def test_job_status_unknown_id_is_404(ws: Path):
    out = mcp_study.tool_job_status(ws, "no-such-job")
    assert out.get("status") == 404 and "not found" in out.get("error", "").lower()


def test_job_status_on_the_surface_and_via_call_tool(ws: Path):
    assert "job_status" in mcp_server.TOOLS
    assert "jobs" in mcp_server.call_tool(ws, "job_status", {})


def test_fetch_figure_unknown_study_and_key(ws: Path):
    assert "error" in mcp_study.tool_fetch_figure(ws, "no-such-study", "k")
    out = mcp_study.tool_fetch_figure(ws, "demo-study", "no-such-key")
    assert "error" in out and "available" in out  # resolves the study, lists its figure keys


def test_fetch_figure_on_the_surface(ws: Path):
    assert "fetch_figure" in mcp_server.TOOLS
    # no figures in the fixture study, but the tool resolves and reports available keys
    assert "error" in mcp_server.call_tool(ws, "fetch_figure", {"study": "demo-study", "key": "x"})


# --- I3.2: discovery_drive (chat-native loop, hermetic) ---------------------- #
def test_discovery_drive_partitions_requests_by_gate(ws: Path, monkeypatch):
    monkeypatch.setattr(mcp_study, "tool_discovery_status",
                        lambda w, i: {"closure": {"closed": False}, "next_action": "author", "frontier": []})
    monkeypatch.setattr(mcp_study, "tool_discovery_next", lambda w, i, **kw: {"requests": [
        {"id": "r1", "gate": "auto", "produces": "test"},
        {"id": "r2", "gate": "review", "produces": "study"},
        {"id": "r3", "produces": "viz"},  # no gate -> ready
    ], "result_contract": {"x": 1}})
    out = mcp_study.tool_discovery_drive(ws, "demo-inv")
    assert [r["id"] for r in out["ready_to_fill"]] == ["r1", "r3"]
    assert [r["id"] for r in out["needs_human_sanction"]] == ["r2"]
    assert out["done"] is False and "how_to" in out


def test_discovery_drive_done_when_no_requests(ws: Path, monkeypatch):
    monkeypatch.setattr(mcp_study, "tool_discovery_status", lambda w, i: {"closure": {"closed": True}})
    monkeypatch.setattr(mcp_study, "tool_discovery_next", lambda w, i, **kw: {"requests": []})
    out = mcp_study.tool_discovery_drive(ws, "demo-inv")
    assert out["done"] is True and out["ready_to_fill"] == []


def test_discovery_drive_budget_caps_the_batch(ws: Path, monkeypatch):
    seen = {}
    monkeypatch.setattr(mcp_study, "tool_discovery_status", lambda w, i: {"closure": {}})
    def fake_next(w, i, **kw):
        seen["limit"] = kw.get("limit")
        return {"requests": []}
    monkeypatch.setattr(mcp_study, "tool_discovery_next", fake_next)
    mcp_study.tool_discovery_drive(ws, "demo-inv", budget={"generation_calls": 2}, limit=10)
    assert seen["limit"] == 2


def test_discovery_drive_surfaces_status_errors(ws: Path, monkeypatch):
    monkeypatch.setattr(mcp_study, "tool_discovery_status", lambda w, i: {"error": "cycle failed"})
    assert mcp_study.tool_discovery_drive(ws, "nope")["error"] == "cycle failed"


def test_discovery_drive_on_surface(ws: Path):
    assert "discovery_drive" in mcp_server.TOOLS
