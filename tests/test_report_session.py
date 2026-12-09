"""Tests for the session report (``vwb report --session``)."""
from __future__ import annotations

import time

import pytest

from vivarium_workbench.lib import composite_runs as cr
from vivarium_workbench.lib import report_session
from vivarium_workbench.lib.smoke import scaffold_workspace


def _make_study(ws, slug: str, composite: str = "increase-demo") -> None:
    """Create a minimal study dir with a study.yaml under the workspace."""
    sd = ws / "studies" / slug
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "study.yaml").write_text(
        f"name: {slug}\n"
        f"title: Study {slug}\n"
        f"baseline:\n"
        f"  - {{name: base, composite: {composite}}}\n",
        encoding="utf-8",
    )


def _record_run(ws, slug: str, run_id: str, *, composite="increase-demo",
                status="completed", params=None, label="baseline") -> None:
    """Record a real run into the study's runs.db via the dashboard's own seam
    (composite_runs.save_metadata + complete_metadata), then reconcile it into
    study.yaml runs[] the way the dashboard does (outcomes.sync -> record_runs)."""
    sd = ws / "studies" / slug
    conn = cr.connect(str(sd / "runs.db"))
    try:
        cr.save_metadata(
            conn, spec_id=composite, run_id=run_id, params=params or {},
            label=label, started_at=time.time(), n_steps=5,
        )
        cr.complete_metadata(conn, run_id=run_id, n_steps=5, status=status)
    finally:
        conn.close()
    # The dashboard's reconcile seam: runs.db -> study.yaml runs[].
    from discovery_engine.study.outcomes import sync
    sync(sd)


# --- end-to-end on a scaffolded workspace with a really-recorded run ---------

def test_recorded_run_appears_in_report(tmp_path):
    ws = scaffold_workspace(tmp_path)
    _make_study(ws, "demo_study")
    _record_run(ws, "demo_study", "run-0001", params={"alpha": 1.5})

    report = report_session.build_session_report(ws)

    assert report["workspace"]
    assert report["generated_at"]
    study = next(s for s in report["studies"] if s["slug"] == "demo_study")
    assert study["title"] == "Study demo_study"
    run = next(r for r in study["runs"] if r["run_id"] == "run-0001")
    assert run["status"] == "completed"
    assert run["composite"] == "increase-demo"
    assert run["params"] == {"alpha": 1.5}
    assert run["timestamp"]
    assert "tests" in run and isinstance(run["tests"], list)

    assert report["totals"]["runs"] >= 1
    assert report["totals"]["by_status"].get("completed", 0) >= 1

    md = report_session.render_markdown(report)
    assert "demo_study" in md
    assert "run-0001" in md
    assert "completed" in md


def test_variant_label_is_reported_as_variant(tmp_path):
    ws = scaffold_workspace(tmp_path)
    _make_study(ws, "demo_study")
    _record_run(ws, "demo_study", "run-v1", label="high-alpha")

    report = report_session.build_session_report(ws)
    study = next(s for s in report["studies"] if s["slug"] == "demo_study")
    run = next(r for r in study["runs"] if r["run_id"] == "run-v1")
    assert run["variant"] == "high-alpha"


# --- fresh workspace: well-formed and empty ----------------------------------

def test_fresh_workspace_is_well_formed_and_empty(tmp_path):
    ws = scaffold_workspace(tmp_path)
    report = report_session.build_session_report(ws)
    assert report["studies"] == []
    assert report["totals"] == {"studies": 0, "runs": 0, "by_status": {}}
    md = report_session.render_markdown(report)
    assert "Session report" in md
    assert "No studies" in md


# --- renderer + filters on a synthetic report dict ---------------------------

def _synthetic_report() -> dict:
    return {
        "workspace": "ws",
        "generated_at": "2026-12-08T00:00:00+00:00",
        "studies": [
            {
                "slug": "s1",
                "title": "First",
                "runs": [
                    {"run_id": "r1", "timestamp": "2026-12-08T00:00:00+00:00",
                     "composite": "c1", "variant": None, "params": {"a": 1},
                     "status": "completed", "verdict": "pass",
                     "tests": [{"name": "t1", "result": "PASS"}],
                     "published_pages": []},
                ],
            },
        ],
        "totals": {"studies": 1, "runs": 1, "by_status": {"completed": 1}},
    }


def test_render_markdown_contains_study_and_run():
    md = report_session.render_markdown(_synthetic_report())
    assert "# Session report — ws" in md
    assert "## s1 — First" in md
    assert "| r1 |" in md
    assert "pass" in md
    assert "1 PASS" in md


def test_verdict_from_tests():
    vft = report_session._verdict_from_tests
    assert vft([]) is None
    assert vft([{"name": "a", "result": "PASS"}]) == "pass"
    assert vft([{"name": "a", "result": "PASS"}, {"name": "b", "result": "FAIL"}]) == "fail"
    assert vft([{"name": "a", "result": "PARTIAL"}]) == "partial"
    assert vft([{"name": "a", "result": "PASS"}, {"name": "b", "result": "SKIP"}]) == "pass"
    assert vft([{"name": "a", "result": "unknown"}]) == "pending"


def test_parse_since_relative_and_iso():
    ps = report_session.parse_since
    now = 1_000_000.0
    assert ps(None) is None
    assert ps("") is None
    assert ps("garbage") is None
    assert ps("1d", now=now) == now - 86400.0
    assert ps("2h", now=now) == now - 7200.0
    assert ps("30m", now=now) == now - 1800.0
    # ISO date resolves to a real epoch (UTC midnight).
    assert ps("2026-12-08") == pytest.approx(
        report_session._iso_to_epoch("2026-12-08T00:00:00+00:00"))


def test_limit_caps_runs_per_study(tmp_path):
    ws = scaffold_workspace(tmp_path)
    _make_study(ws, "demo_study")
    _record_run(ws, "demo_study", "run-a")
    time.sleep(0.01)
    _record_run(ws, "demo_study", "run-b")

    full = report_session.build_session_report(ws)
    assert len(full["studies"][0]["runs"]) == 2

    capped = report_session.build_session_report(ws, limit=1)
    assert len(capped["studies"][0]["runs"]) == 1


def test_since_filter_excludes_old_runs(tmp_path):
    ws = scaffold_workspace(tmp_path)
    _make_study(ws, "demo_study")
    _record_run(ws, "demo_study", "run-now")

    # A cutoff in the far future excludes every (just-recorded) run.
    future = report_session.build_session_report(ws, since="2999-01-01")
    assert future["studies"][0]["runs"] == []
    # A generous relative window keeps it.
    recent = report_session.build_session_report(ws, since="365d")
    assert any(r["run_id"] == "run-now" for r in recent["studies"][0]["runs"])
