"""Tests for ``lib.study_create_views.study_create``.

Behaviour-preserving port of ``server.Handler._post_study_create``
(scaffold a new study directory) with the ``_active_branch_action``
commit DEFERRED — the builder runs the scaffold inline and returns
``{ok, name}`` directly.

Hermetic: a tmp ws_root, NO real git. The composite-source resolver
(``investigation_migrate._resolve_composite_source_or_generate``) and the v4
scaffold emitter (``scaffold_yaml.v4_study_scaffold``) are monkeypatched so no
registry / pbg-superpowers import is required.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from vivarium_workbench.lib import study_create_views as views
from vivarium_workbench.lib import investigation_migrate
from vivarium_workbench.lib import scaffold_yaml


def _make_ws(tmp_path: Path, *, name: str = "demo-ws") -> Path:
    (tmp_path / "workspace.yaml").write_text(f"name: {name}\n", encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def test_missing_name_400(tmp_path):
    ws = _make_ws(tmp_path)
    body, status = views.study_create(ws, {})
    assert status == 400
    assert body == {"error": "name is required"}


def test_blank_name_400(tmp_path):
    ws = _make_ws(tmp_path)
    body, status = views.study_create(ws, {"name": "   "})
    assert status == 400
    assert body == {"error": "name is required"}


def test_bad_name_regex_400(tmp_path):
    ws = _make_ws(tmp_path)
    body, status = views.study_create(ws, {"name": "bad name!"})
    assert status == 400
    assert body == {"error": "name must match [a-zA-Z0-9_-]+"}


def test_already_exists_studies_dir_409(tmp_path):
    ws = _make_ws(tmp_path)
    (ws / "studies" / "dup").mkdir(parents=True)
    body, status = views.study_create(ws, {"name": "dup"})
    assert status == 409
    assert body == {"error": "investigation 'dup' already exists"}


def test_already_exists_investigations_dir_409(tmp_path):
    ws = _make_ws(tmp_path)
    (ws / "investigations" / "dup2").mkdir(parents=True)
    body, status = views.study_create(ws, {"name": "dup2"})
    assert status == 409
    assert body == {"error": "investigation 'dup2' already exists"}


# ---------------------------------------------------------------------------
# source resolution 404
# ---------------------------------------------------------------------------

def test_source_not_found_404(tmp_path, monkeypatch):
    ws = _make_ws(tmp_path)

    def _boom(ref, root):
        raise FileNotFoundError("nope")

    monkeypatch.setattr(
        investigation_migrate, "_resolve_composite_source_or_generate", _boom)
    body, status = views.study_create(
        ws, {"name": "inv-x", "source": "pkg.composites.missing"})
    assert status == 404
    assert body == {"error": "source composite not found: nope"}


def test_source_value_error_404(tmp_path, monkeypatch):
    ws = _make_ws(tmp_path)

    def _boom(ref, root):
        raise ValueError("bad ref")

    monkeypatch.setattr(
        investigation_migrate, "_resolve_composite_source_or_generate", _boom)
    body, status = views.study_create(
        ws, {"name": "inv-y", "source": "garbage"})
    assert status == 404
    assert body == {"error": "source composite not found: bad ref"}


# ---------------------------------------------------------------------------
# the three scaffold shapes
# ---------------------------------------------------------------------------

def test_generator_shape_writes_study_yaml(tmp_path, monkeypatch):
    ws = _make_ws(tmp_path)

    def _gen(ref, root):
        return (None, True, "base")

    canned = "schema_version: 4\nname: inv-gen\n"

    def _scaffold(name, *, composite=None, baseline_name=None, created=None,
                  question=None):
        assert composite == "pkg.composites.base"
        assert baseline_name == "base"
        return canned

    monkeypatch.setattr(
        investigation_migrate, "_resolve_composite_source_or_generate", _gen)
    monkeypatch.setattr(scaffold_yaml, "v4_study_scaffold", _scaffold)

    body, status = views.study_create(
        ws, {"name": "inv-gen", "source": "pkg.composites.base"})
    assert status == 200
    assert body == {"ok": True, "name": "inv-gen"}

    inv_dir = ws / "studies" / "inv-gen"
    assert (inv_dir / "study.yaml").read_text() == canned
    assert (inv_dir / "data" / ".keep").exists()
    # generator shape writes NO spec.yaml + NO composites sidecar
    assert not (inv_dir / "spec.yaml").exists()
    assert not (inv_dir / "composites").exists()


def test_source_path_shape_copies_sidecar_and_writes_spec_yaml(tmp_path, monkeypatch):
    ws = _make_ws(tmp_path)
    src = tmp_path / "source_base.yaml"
    src.write_text("# baseline composite doc\nkey: value\n")

    def _yaml_src(ref, root):
        return (src, False, "base")

    monkeypatch.setattr(
        investigation_migrate, "_resolve_composite_source_or_generate", _yaml_src)

    body, status = views.study_create(
        ws, {"name": "inv-src", "source": "pkg.composites.base"})
    assert status == 200
    assert body == {"ok": True, "name": "inv-src"}

    inv_dir = ws / "studies" / "inv-src"
    assert (inv_dir / "data" / ".keep").exists()
    # sidecar copied verbatim
    sidecar = inv_dir / "composites" / "base.yaml"
    assert sidecar.read_text() == src.read_text()
    # v2-shape spec.yaml
    assert not (inv_dir / "study.yaml").exists()
    spec = yaml.safe_load((inv_dir / "spec.yaml").read_text())
    assert spec == {
        "name": "inv-src",
        "description": "",
        "composites": [
            {
                "name": "base",
                "source": "pkg.composites.base",
                "document": "./composites/base.yaml",
            }
        ],
        "simulations": [
            {
                "name": "baseline",
                "composite": "base",
                "kind": "single",
                "overrides": {},
                "steps": 10,
            }
        ],
        "observables": [],
        "visualizations": [],
        "status": "planned",
    }


def test_blank_shape_writes_study_yaml(tmp_path):
    ws = _make_ws(tmp_path)
    body, status = views.study_create(ws, {"name": "inv-blank"})
    assert status == 200
    assert body == {"ok": True, "name": "inv-blank"}

    inv_dir = ws / "studies" / "inv-blank"
    assert (inv_dir / "data" / ".keep").exists()
    # blank shape must be study.yaml, NOT spec.yaml: iter_study_dirs() only
    # recognizes study.yaml under the flat studies/<name>/ layout, so a
    # spec.yaml here would scaffold successfully yet stay invisible to every
    # read route (see test_blank_shape_is_visible_to_iter_study_dirs below).
    assert not (inv_dir / "spec.yaml").exists()
    text = (inv_dir / "study.yaml").read_text()
    assert "name: inv-blank" in text
    assert "schema_version" in text


def test_question_persisted_on_blank_study(tmp_path):
    """The "+ Study" dialog's question is saved to study.yaml, not dropped
    (issue #1618, bug 1)."""
    ws = _make_ws(tmp_path)
    q = "Does more DnaA shorten the initiation delay?"
    body, status = views.study_create(ws, {"name": "inv-q", "question": q})
    assert status == 200
    spec = yaml.safe_load((ws / "studies" / "inv-q" / "study.yaml").read_text())
    assert spec.get("question", "").strip() == q


def test_blank_shape_is_visible_to_iter_study_dirs(tmp_path):
    """Regression: a blank (no-source) study must be discoverable by the same
    scan /api/investigations and /api/study/{slug} use — a study.yaml the
    scaffold writes but iter_study_dirs() can't see is a study that exists on
    disk yet 404s everywhere."""
    from vivarium_workbench.lib.investigations_index import _iter_study_dirs

    ws = _make_ws(tmp_path)
    body, status = views.study_create(ws, {"name": "inv-blank"})
    assert status == 200

    names = [d.name for d in _iter_study_dirs(ws)]
    assert names == ["inv-blank"]


# ---------------------------------------------------------------------------
# deferred-commit: action raise → 500
# ---------------------------------------------------------------------------

def test_action_failure_500(tmp_path, monkeypatch):
    ws = _make_ws(tmp_path)

    def _gen(ref, root):
        return (None, True, "base")

    def _boom(name, *, composite=None, baseline_name=None, created=None,
              question=None):
        raise RuntimeError("scaffold boom")

    monkeypatch.setattr(
        investigation_migrate, "_resolve_composite_source_or_generate", _gen)
    monkeypatch.setattr(scaffold_yaml, "v4_study_scaffold", _boom)

    body, status = views.study_create(
        ws, {"name": "inv-fail", "source": "pkg.composites.base"})
    assert status == 500
    assert body == {"error": "action failed: scaffold boom"}


def test_no_real_git_no_commit(tmp_path):
    """The deferred-commit port must NOT create a git repo / commit."""
    ws = _make_ws(tmp_path)
    body, status = views.study_create(ws, {"name": "inv-nogit"})
    assert status == 200
    assert not (ws / ".git").exists()


# ---------------------------------------------------------------------------
# investigation membership: comment-preserving append (regression)
# ---------------------------------------------------------------------------

_COMMENTED_INV_YAML = """\
# Investigation header comment -- hand-authored, must survive.
name: inv1
title: Investigation One  # inline comment on title
# The dashboard reads member studies from `members:` (keep this note).
members:
- existing-study  # the first member
status: in-progress
"""


# ---------------------------------------------------------------------------
# nested investigations: study folder lands under investigations/<inv>/studies/
# (issue #1819)
# ---------------------------------------------------------------------------

def _make_investigation(ws: Path, slug: str, *, members=(), nested_studies=()) -> None:
    """Write investigations/<slug>/investigation.yaml, optionally seeding nested
    sibling studies under investigations/<slug>/studies/<s>/study.yaml."""
    inv_dir = ws / "investigations" / slug
    inv_dir.mkdir(parents=True, exist_ok=True)
    doc = {"name": slug, "members": list(members)}
    (inv_dir / "investigation.yaml").write_text(
        yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    for s in nested_studies:
        sd = inv_dir / "studies" / s
        sd.mkdir(parents=True, exist_ok=True)
        (sd / "study.yaml").write_text(f"schema_version: 4\nname: {s}\n", encoding="utf-8")


def test_nested_investigation_places_study_nested_with_backref(tmp_path):
    """A new study in an investigation whose studies are nested lands under
    investigations/<inv>/studies/<name>/ (with its siblings), carries the
    `investigation:` back-ref, and is added to the investigation's members —
    NOT dropped into a flat studies/<name>/ (issue #1819)."""
    ws = _make_ws(tmp_path)
    inv = "dnaa-parca-calibration"
    _make_investigation(ws, inv, members=["existing-study"],
                        nested_studies=["existing-study"])

    body, status = views.study_create(
        ws, {"name": "dpc-test-new", "investigation": inv})
    assert status == 200, body

    nested_dir = ws / "investigations" / inv / "studies" / "dpc-test-new"
    assert (nested_dir / "study.yaml").is_file()
    assert (nested_dir / "data" / ".keep").exists()
    # NOT placed flat
    assert not (ws / "studies" / "dpc-test-new").exists()

    spec = yaml.safe_load((nested_dir / "study.yaml").read_text())
    assert spec["name"] == "dpc-test-new"
    assert spec["investigation"] == inv

    inv_data = yaml.safe_load(
        (ws / "investigations" / inv / "investigation.yaml").read_text())
    assert "dpc-test-new" in inv_data["members"]


def test_nested_study_visible_to_iter_study_dirs(tmp_path):
    """The nested study the fix creates is discoverable by the same scan
    /api/investigations and /api/study/{slug} use."""
    from vivarium_workbench.lib.investigations_index import _iter_study_dirs

    ws = _make_ws(tmp_path)
    inv = "nested-inv"
    _make_investigation(ws, inv, members=["sib"], nested_studies=["sib"])

    body, status = views.study_create(ws, {"name": "nn", "investigation": inv})
    assert status == 200, body

    names = sorted(d.name for d in _iter_study_dirs(ws))
    assert names == ["nn", "sib"]


def test_flat_investigation_unchanged(tmp_path):
    """An investigation with no nested studies dir, in a workspace that has a
    flat studies/ dir, keeps the flat behavior: the study lands at
    studies/<name>/ and no nested studies dir is created."""
    ws = _make_ws(tmp_path)
    inv = "flat-inv"
    _make_investigation(ws, inv)
    # a flat studies/ dir already exists with a sibling study
    (ws / "studies" / "sibling").mkdir(parents=True)
    (ws / "studies" / "sibling" / "study.yaml").write_text(
        "schema_version: 4\nname: sibling\n", encoding="utf-8")

    body, status = views.study_create(
        ws, {"name": "flat-new", "investigation": inv})
    assert status == 200, body

    assert (ws / "studies" / "flat-new" / "study.yaml").is_file()
    assert not (ws / "investigations" / inv / "studies").exists()
    # flat case writes no back-ref (ownership stays on the investigation's
    # forward member list, as before)
    spec = yaml.safe_load((ws / "studies" / "flat-new" / "study.yaml").read_text())
    assert "investigation" not in spec


def test_no_flat_studies_dir_places_study_nested(tmp_path):
    """After a nested migration drops the flat studies/ layout (no studies/ dir
    on disk), a new study in the investigation lands nested rather than
    stranding a fresh top-level studies/<name>/ (issue #1819, 2nd repro case)."""
    ws = _make_ws(tmp_path)
    inv = "post-migration"
    _make_investigation(ws, inv)
    assert not (ws / "studies").exists()

    body, status = views.study_create(
        ws, {"name": "pm-new", "investigation": inv})
    assert status == 200, body

    assert (ws / "investigations" / inv / "studies" / "pm-new" / "study.yaml").is_file()
    assert not (ws / "studies" / "pm-new").exists()


def test_409_covers_nested_study_name_collision(tmp_path):
    """A slug that already exists as a nested study is a 409 even when the new
    request would otherwise place it flat (the existence check covers the
    nested path, not just the flat one)."""
    ws = _make_ws(tmp_path)
    inv = "coll-inv"
    _make_investigation(ws, inv, members=["dup-nested"],
                        nested_studies=["dup-nested"])

    # no investigation arg -> would be a flat create, but the nested study with
    # this slug already exists
    body, status = views.study_create(ws, {"name": "dup-nested"})
    assert status == 409
    assert body == {"error": "investigation 'dup-nested' already exists"}


def test_unknown_investigation_404(tmp_path):
    """An unknown investigation slug is a 404, before any folder is created."""
    ws = _make_ws(tmp_path)
    body, status = views.study_create(
        ws, {"name": "orphan", "investigation": "does-not-exist"})
    assert status == 404
    assert body == {"error": "investigation 'does-not-exist' not found"}
    assert not (ws / "studies" / "orphan").exists()


@pytest.mark.parametrize("seq_prefix", ["", "  "], ids=["flush-list", "indented-list"])
def test_study_create_with_investigation_preserves_comments(tmp_path, seq_prefix):
    """Both block-list styles real investigation.yaml files use survive verbatim."""
    ws = _make_ws(tmp_path)
    inv_yaml = ws / "investigations" / "inv1" / "investigation.yaml"
    inv_yaml.parent.mkdir(parents=True)
    original = _COMMENTED_INV_YAML.replace("\n- ", "\n" + seq_prefix + "- ")
    inv_yaml.write_text(original, encoding="utf-8")

    body, status = views.study_create(ws, {"name": "new-study", "investigation": "inv1"})
    assert status == 200, body

    text = inv_yaml.read_text(encoding="utf-8")
    for comment in (
        "# Investigation header comment -- hand-authored, must survive.",
        "# inline comment on title",
        "# The dashboard reads member studies from `members:` (keep this note).",
        "# the first member",
    ):
        assert comment in text, text
    data = yaml.safe_load(text)
    assert data["members"] == ["existing-study", "new-study"]
    assert data["status"] == "in-progress"
    # Only the member line was added: the rest of the document is byte-identical.
    assert text == original.replace(
        "- existing-study  # the first member\n",
        f"- existing-study  # the first member\n{seq_prefix}- new-study\n",
    )
