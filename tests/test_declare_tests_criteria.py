"""Declaring acceptance tests up front from the GUI (#1618, Rashmi's 2nd pass).

A study's ``behavior_tests[]`` and an investigation's ``acceptance_criteria[]``
were rendered but never written, so a new user could not state the tests that
would settle the question. These builders write the DECLARATION only (name /
classification / description / statement) plus a server-stamped ``declared_at``;
the grading machinery (``measure``/``pass_if``) is left empty for ``/tests``.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml

from vivarium_workbench.lib import study_crud_mutations as scm


def _study_ws(tmp_path: Path, spec: dict) -> Path:
    ws = tmp_path / "ws"
    sd = ws / "studies" / spec["name"]
    sd.mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: ws\n")
    (sd / "study.yaml").write_text(yaml.safe_dump(spec))
    return ws


def _investigation_ws(tmp_path: Path, name: str) -> Path:
    ws = tmp_path / "ws"
    idir = ws / "investigations" / name
    idir.mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: ws\n")
    (idir / "investigation.yaml").write_text(yaml.safe_dump({"schema_version": 3, "name": name}))
    return ws


# --- study behavior_tests[] ------------------------------------------------


def test_behavior_test_add_writes_declaration_with_server_stamped_date(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    body, status = scm.study_behavior_test_add(ws, {
        "study": "s1", "name": "daughters-hydrated",
        "classification": "primary", "description": "both daughters advance",
    })
    assert status == 200 and body["ok"]
    assert body["declared_at"] == date.today().isoformat()
    spec = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())
    bt = spec["behavior_tests"]
    assert len(bt) == 1
    t = bt[0]
    assert t["name"] == "daughters-hydrated"
    assert t["classification"] == "primary"
    assert t["description"] == "both daughters advance"
    assert t["declared_at"] == date.today().isoformat()
    # grading machinery left empty for /tests to fill — never a half-graded card
    assert t["measure"] == {} and t["pass_if"] == {}


def test_behavior_test_add_defaults_classification_and_requires_name(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    b, s = scm.study_behavior_test_add(ws, {"study": "s1", "name": "t"})
    assert s == 200
    spec = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())
    assert spec["behavior_tests"][0]["classification"] == "primary"
    b2, s2 = scm.study_behavior_test_add(ws, {"study": "s1", "name": "  "})
    assert s2 == 400


def test_behavior_test_add_rejects_bad_classification_and_dupes(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    assert scm.study_behavior_test_add(ws, {"study": "s1", "name": "t", "classification": "x"})[1] == 400
    scm.study_behavior_test_add(ws, {"study": "s1", "name": "t"})
    assert scm.study_behavior_test_add(ws, {"study": "s1", "name": "t"})[1] == 409


def test_behavior_test_update_fills_measure_and_pass_if(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    scm.study_behavior_test_add(ws, {"study": "s1", "name": "t"})
    body, status = scm.study_behavior_test_update(ws, {
        "study": "s1", "name": "t",
        "measure": "final_biomass",
        "pass_if": {"operator": "<=", "value": 0.5},
    })
    assert status == 200 and body["ok"] and body["graded"] is True
    spec = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())
    t = spec["behavior_tests"][0]
    assert t["measure"] == "final_biomass"
    assert t["pass_if"] == {"operator": "<=", "value": 0.5}


def test_behavior_test_update_is_partial_keeps_untouched_field(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    scm.study_behavior_test_add(ws, {"study": "s1", "name": "t"})
    scm.study_behavior_test_update(ws, {"study": "s1", "name": "t", "pass_if": {"low": 1, "high": 2}})
    # a measure-only edit must not clobber the pass_if set above
    b, s = scm.study_behavior_test_update(ws, {"study": "s1", "name": "t", "measure": "obs"})
    assert s == 200 and b["graded"] is True
    t = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())["behavior_tests"][0]
    assert t["measure"] == "obs"
    assert t["pass_if"] == {"low": 1, "high": 2}


def test_behavior_test_update_unknown_name_404(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    scm.study_behavior_test_add(ws, {"study": "s1", "name": "t"})
    assert scm.study_behavior_test_update(ws, {"study": "s1", "name": "nope", "measure": "x"})[1] == 404


def test_behavior_test_update_rejects_bad_types(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    scm.study_behavior_test_add(ws, {"study": "s1", "name": "t"})
    assert scm.study_behavior_test_update(ws, {"study": "s1", "name": "t", "pass_if": "nope"})[1] == 400
    assert scm.study_behavior_test_update(ws, {"study": "s1", "name": "t", "measure": [1, 2]})[1] == 400
    assert scm.study_behavior_test_update(
        ws, {"study": "s1", "name": "t", "classification": "x"})[1] == 400


def test_behavior_test_update_edits_classification_and_description(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    scm.study_behavior_test_add(ws, {"study": "s1", "name": "t", "description": "old"})
    scm.study_behavior_test_update(
        ws, {"study": "s1", "name": "t", "classification": "secondary", "description": "new"})
    t = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())["behavior_tests"][0]
    assert t["classification"] == "secondary"
    assert t["description"] == "new"
    # declaration-only test stays ungraded until both measure and pass_if are set
    b, _ = scm.study_behavior_test_update(ws, {"study": "s1", "name": "t", "measure": "obs"})
    assert b["graded"] is False  # pass_if still empty


def test_behavior_test_delete_by_name(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    scm.study_behavior_test_add(ws, {"study": "s1", "name": "t1"})
    scm.study_behavior_test_add(ws, {"study": "s1", "name": "t2"})
    assert scm.study_behavior_test_delete(ws, {"study": "s1", "name": "t1"})[1] == 200
    spec = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())
    assert [t["name"] for t in spec["behavior_tests"]] == ["t2"]
    assert scm.study_behavior_test_delete(ws, {"study": "s1", "name": "nope"})[1] == 404


# --- investigation acceptance_criteria[] -----------------------------------


def test_acceptance_criterion_add_writes_investigation_yaml_with_date(tmp_path):
    ws = _investigation_ws(tmp_path, "inv1")
    body, status = scm.investigation_acceptance_criterion_add(
        ws, {"investigation": "inv1", "statement": "D period resets upon division"})
    assert status == 200 and body["ok"]
    assert body["declared_at"] == date.today().isoformat()
    spec = yaml.safe_load((ws / "investigations" / "inv1" / "investigation.yaml").read_text())
    ac = spec["acceptance_criteria"]
    assert len(ac) == 1
    assert ac[0]["statement"] == "D period resets upon division"
    assert ac[0]["declared_at"] == date.today().isoformat()
    assert ac[0]["id"].startswith("ac")


def test_acceptance_criterion_add_does_not_touch_a_same_named_study(tmp_path):
    """bug-11 sibling: resolve investigations/ only, never studies-first."""
    ws = _investigation_ws(tmp_path, "foo")
    sd = ws / "studies" / "foo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({"schema_version": 3, "name": "foo"}))
    b, s = scm.investigation_acceptance_criterion_add(
        ws, {"investigation": "foo", "statement": "crit"})
    assert s == 200
    inv = yaml.safe_load((ws / "investigations" / "foo" / "investigation.yaml").read_text())
    study = yaml.safe_load((sd / "study.yaml").read_text())
    assert inv["acceptance_criteria"][0]["statement"] == "crit"
    assert "acceptance_criteria" not in study


def test_acceptance_criterion_delete_by_id(tmp_path):
    ws = _investigation_ws(tmp_path, "inv1")
    b1, _ = scm.investigation_acceptance_criterion_add(ws, {"investigation": "inv1", "statement": "a"})
    scm.investigation_acceptance_criterion_add(ws, {"investigation": "inv1", "statement": "b"})
    assert scm.investigation_acceptance_criterion_delete(
        ws, {"investigation": "inv1", "id": b1["id"]})[1] == 200
    spec = yaml.safe_load((ws / "investigations" / "inv1" / "investigation.yaml").read_text())
    assert [c["statement"] for c in spec["acceptance_criteria"]] == ["b"]
    assert scm.investigation_acceptance_criterion_delete(
        ws, {"investigation": "inv1", "id": "acnope"})[1] == 404


# --- route smoke (inproc) --------------------------------------------------


def test_routes_declare_and_persist(inproc_client, tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1"})
    (ws / "investigations" / "inv1").mkdir(parents=True)
    (ws / "investigations" / "inv1" / "investigation.yaml").write_text(
        yaml.safe_dump({"schema_version": 3, "name": "inv1"}))
    c = inproc_client(workspace=ws)

    r = c.post("/api/study-behavior-test-add",
               json={"study": "s1", "name": "t1", "description": "expect X"})
    assert r.status_code == 200 and r.json()["declared_at"] == date.today().isoformat()
    spec = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())
    assert spec["behavior_tests"][0]["name"] == "t1"

    # fill in grading via the real route (exercises exclude_unset partial writes)
    r = c.post("/api/study-behavior-test-update",
               json={"study": "s1", "name": "t1", "pass_if": {"low": 0, "high": 1}})
    assert r.status_code == 200 and r.json()["graded"] is False
    r = c.post("/api/study-behavior-test-update",
               json={"study": "s1", "name": "t1", "measure": "final_biomass"})
    assert r.status_code == 200 and r.json()["graded"] is True
    spec = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())
    bt = spec["behavior_tests"][0]
    assert bt["measure"] == "final_biomass" and bt["pass_if"] == {"low": 0, "high": 1}

    r = c.post("/api/investigation-acceptance-criterion-add",
               json={"investigation": "inv1", "statement": "resets on division"})
    assert r.status_code == 200
    cid = r.json()["id"]
    inv = yaml.safe_load((ws / "investigations" / "inv1" / "investigation.yaml").read_text())
    assert inv["acceptance_criteria"][0]["statement"] == "resets on division"

    r = c.post("/api/investigation-acceptance-criterion-delete",
               json={"investigation": "inv1", "id": cid})
    assert r.status_code == 200
    inv = yaml.safe_load((ws / "investigations" / "inv1" / "investigation.yaml").read_text())
    assert inv["acceptance_criteria"] == []
