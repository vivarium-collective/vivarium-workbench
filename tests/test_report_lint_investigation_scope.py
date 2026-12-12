"""#1873: GET /api/report-lint?investigation=<slug> (and build_report_lint's
``investigation`` kwarg) scope the report lint to one investigation's member
studies — nested investigations/<inv>/studies/* plus flat studies whose
``investigation:`` back-reference names it — instead of the whole workspace.
"""
from __future__ import annotations

from pathlib import Path

from vivarium_workbench.lib.report_views import (
    build_report_lint,
    _investigation_member_study_slugs,
)


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    _write(ws / "workspace.yaml", "name: ws\n")
    # investigation inv-a: two NESTED member studies
    _write(ws / "investigations/inv-a/investigation.yaml", "name: inv-a\n")
    _write(ws / "investigations/inv-a/studies/a1/study.yaml", "name: a1\n")
    _write(ws / "investigations/inv-a/studies/a2/study.yaml", "name: a2\n")
    # a FLAT study that back-refs inv-a — also a member
    _write(ws / "studies/a3-flat/study.yaml", "name: a3-flat\ninvestigation: inv-a\n")
    # investigation inv-b: its own nested study (must NOT appear scoped to inv-a)
    _write(ws / "investigations/inv-b/investigation.yaml", "name: inv-b\n")
    _write(ws / "investigations/inv-b/studies/b1/study.yaml", "name: b1\n")
    # an unrelated flat study with no back-ref (must NOT be pulled in)
    _write(ws / "studies/orphan/study.yaml", "name: orphan\n")
    return ws


def test_member_slugs_nested_and_flat_backref(tmp_path):
    ws = _ws(tmp_path)
    slugs = _investigation_member_study_slugs(ws, "inv-a")
    assert slugs == {"a1", "a2", "a3-flat"}
    assert "b1" not in slugs      # sibling investigation's nested study
    assert "orphan" not in slugs  # flat study with no back-ref


def test_build_report_lint_scopes_to_investigation(tmp_path):
    ws = _ws(tmp_path)
    full_body, _ = build_report_lint(ws)
    scoped_body, _ = build_report_lint(ws, investigation="inv-a")
    full = {f.get("study") for f in full_body["findings"]}
    scoped = {f.get("study") for f in scoped_body["findings"]}
    # workspace-wide lint sees the sibling investigation's study and the orphan
    assert "b1" in full and "orphan" in full
    # scoped lint drops both
    assert "b1" not in scoped and "orphan" not in scoped
    # scoped lint still covers inv-a's members (plus the inv/workspace sentinels)
    assert scoped <= {"a1", "a2", "a3-flat", "inv-a", "<workspace>"}
    assert {"a1", "a2", "a3-flat"} & scoped


def test_build_report_lint_unscoped_unchanged(tmp_path):
    """No investigation = the existing workspace-wide behavior (200, all studies)."""
    ws = _ws(tmp_path)
    body, status = build_report_lint(ws)
    assert status == 200
    studies = {f.get("study") for f in body["findings"]}
    assert {"a1", "a2", "a3-flat", "b1", "orphan"} <= studies


def test_report_lint_endpoint_accepts_investigation_query(tmp_path, inproc_client):
    """GET /api/report-lint?investigation=<slug> binds the query param and scopes
    the response end-to-end through the route."""
    ws = _ws(tmp_path)
    client = inproc_client(workspace=ws)
    r = client.get("/api/report-lint?investigation=inv-a")
    assert r.status_code == 200, r.text
    studies = {f.get("study") for f in r.json()["findings"]}
    assert "b1" not in studies and "orphan" not in studies
    assert {"a1", "a2", "a3-flat"} & studies
