"""`/api/prose-edit` — authoring a top-level scalar that doesn't yet exist.

The Overview's Claim / Model / Result blocks are inline-editable even when their
underlying field (`claim:` / `objective:` / `result:`) is absent from study.yaml
(see test_study_detail_render.test_overview_text_blocks_are_editable_even_when_fields_empty).
For that pencil to actually save, prose_edit must (a) whitelist `claim`/`result`
and (b) create a whitelisted TOP-LEVEL key when it's missing — while still
refusing to invent nested/indexed leaves.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from vivarium_workbench.lib import prose_edit_views as pe


def _study_ws(tmp_path: Path, spec: dict) -> Path:
    ws = tmp_path / "ws"
    sd = ws / "studies" / spec["name"]
    sd.mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: ws\n")
    (sd / "study.yaml").write_text(yaml.safe_dump(spec))
    return ws


def _investigation_ws(tmp_path: Path, spec: dict) -> Path:
    ws = tmp_path / "ws"
    idir = ws / "investigations" / spec["name"]
    idir.mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: ws\n")
    (idir / "investigation.yaml").write_text(yaml.safe_dump(spec))
    return ws


def test_claim_and_result_are_whitelisted():
    assert pe._allowed("study", "claim")
    assert pe._allowed("study", "result")
    assert not pe._allowed("study", "not_a_field")


def test_set_path_creates_a_missing_top_level_scalar():
    data = {"name": "s1", "question": "q?"}
    pe._set_path(data, "claim", "Area caps abundance, not richness.")
    assert data["claim"] == "Area caps abundance, not richness."


def test_set_path_still_refuses_to_create_a_missing_nested_leaf():
    data = {"name": "s1", "purpose": {}}
    try:
        pe._set_path(data, "purpose.question", "q?")
    except KeyError:
        pass
    else:  # pragma: no cover
        raise AssertionError("nested key creation should be refused")


def test_prose_edit_writes_claim_when_absent(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1", "question": "q?"})
    body, status = pe.prose_edit(ws, {
        "kind": "study", "slug": "s1", "field": "claim",
        "value": "Area caps abundance, not richness.",
    })
    assert status == 200 and body["saved"] is True
    saved = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())
    assert saved["claim"] == "Area caps abundance, not richness."
    assert saved["question"] == "q?"  # untouched


def test_prose_edit_writes_result_when_absent(tmp_path):
    ws = _study_ws(tmp_path, {"schema_version": 3, "name": "s1", "question": "q?"})
    body, status = pe.prose_edit(ws, {
        "kind": "study", "slug": "s1", "field": "result", "value": "Richness ~ constant in area.",
    })
    assert status == 200 and body["saved"] is True
    saved = yaml.safe_load((ws / "studies" / "s1" / "study.yaml").read_text())
    assert saved["result"] == "Richness ~ constant in area."


# --- investigation Question/Hypothesis (the always-shown brief editors, #1618) ---


def test_investigation_question_and_hypothesis_are_whitelisted():
    assert pe._allowed("investigation", "question")
    assert pe._allowed("investigation", "hypothesis")


def test_prose_edit_creates_investigation_question_and_hypothesis_when_absent(tmp_path):
    """A GUI-created investigation has neither field (the scaffold leaves
    ``question:`` commented). The always-shown Question/Hypothesis editors
    (#1618, Rashmi's second pass) save through prose_edit, so creating the absent
    top-level field must succeed and land in ``investigation.yaml`` — never a
    same-named study (bug 11: ``kind='investigation'`` resolves investigations/
    directly, not studies-first)."""
    ws = _investigation_ws(tmp_path, {"schema_version": 3, "name": "inv1"})
    b1, s1 = pe.prose_edit(
        ws,
        {"kind": "investigation", "slug": "inv1", "field": "question",
         "value": "Is the D period a timer?"},
    )
    b2, s2 = pe.prose_edit(
        ws,
        {"kind": "investigation", "slug": "inv1", "field": "hypothesis",
         "value": "It resets upon division."},
    )
    assert (s1, s2) == (200, 200)
    assert b1["saved"] and b2["saved"]
    saved = yaml.safe_load(
        (ws / "investigations" / "inv1" / "investigation.yaml").read_text()
    )
    assert saved["question"] == "Is the D period a timer?"
    assert saved["hypothesis"] == "It resets upon division."
    assert b1["file"].endswith("investigation.yaml")


def test_prose_edit_investigation_field_does_not_touch_a_same_named_study(tmp_path):
    """bug-11 sibling: with both a study and an investigation named ``foo``, an
    investigation prose-edit must write the investigation's file, not the study's."""
    ws = _investigation_ws(tmp_path, {"schema_version": 3, "name": "foo"})
    sd = ws / "studies" / "foo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({"schema_version": 3, "name": "foo"}))

    body, status = pe.prose_edit(
        ws,
        {"kind": "investigation", "slug": "foo", "field": "question", "value": "Q?"},
    )
    assert status == 200 and body["saved"]
    inv = yaml.safe_load((ws / "investigations" / "foo" / "investigation.yaml").read_text())
    study = yaml.safe_load((sd / "study.yaml").read_text())
    assert inv["question"] == "Q?"
    assert "question" not in study, "the same-named study must be untouched"
