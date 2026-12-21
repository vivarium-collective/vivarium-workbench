"""Investigation scaffold POST mutation builders.

Pure builders for investigation creation, cloning, and deletion:

    (ws_root: Path, body: dict) -> tuple[dict, int]

File side-effects only — no HTTP, no server imports, no git operations.
The two iset builders are moved verbatim from their ``_for_test`` seams in
``server.py``. The delete builder extracts the rmtree from the server's
``_post_investigation_delete`` action closure.

Batch 21 of the FastAPI strangler-fig migration (POST phase, Phase C).
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

_ISET_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _extract_name(body: dict[str, Any]) -> str:
    """Extract investigation/study identifier from body (name | study | investigation)."""
    return (
        (body.get("name") or body.get("study") or body.get("investigation") or "")
        .strip()
    )


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def investigation_create(ws_root: Path, body: dict[str, Any]) -> "tuple[dict, int]":
    """POST /api/investigation-create — scaffold a new investigation.yaml.

    Moved verbatim from ``server._post_iset_create_for_test``.  Returns the
    new investigation in the same shape as ``GET /api/investigation/<name>``.

    Body:
        name:           required, kebab-case slug (^[a-z0-9][a-z0-9-]*$).
        overview:       optional, becomes the ``description:`` field.
        question:       optional, becomes a live top-level ``question:`` field.
        parent_studies: optional list of study slugs.

    Returns (response_dict, status_code).  File side-effects only — no git.
    """
    name = (body.get("name") or "").strip()
    overview = body.get("overview") or ""
    question = body.get("question") or ""
    parent_studies = body.get("parent_studies") or []

    if not name:
        return {"error": "name is required"}, 400
    if not _ISET_SLUG_RE.match(name):
        return {"error": "name must be kebab-case (^[a-z0-9][a-z0-9-]*$)"}, 400

    # Resolve through WorkspacePaths (not a hardcoded "investigations" literal):
    # a workspace may relocate the investigations dir via a `layout:` map in
    # workspace.yaml (e.g. sms-ecoli maps it to `workspace/investigations`).
    # build_iset_detail below always resolves this way, so writing to the
    # unmapped default here would create a file every read path is blind to.
    from viva_core.workspace_paths import WorkspacePaths

    inv_dir = WorkspacePaths.load(ws_root).investigations / name
    target = inv_dir / "investigation.yaml"
    if target.exists():
        return {"error": f"investigation '{name}' already exists"}, 409

    # Emit a v2-shape investigation.yaml with the narrative spine commented
    # in as TODOs (executive / scientific_argument / biological_story /
    # at_a_glance / glossary / guidelines). The user sees the target shape
    # — the same shape dnaa-replication evolved through use — without having
    # to read docs first. All v2 fields are optional, so the spec validates
    # on day one and the user opts in by uncommenting sections.
    from viva_core.scaffold_yaml import v2_investigation_scaffold
    from viva_core.atomic_io import atomic_write_text

    body_yaml = v2_investigation_scaffold(
        name,
        title=name,
        overview=overview or None,
        question=question or None,
        parent_studies=list(parent_studies) if parent_studies else None,
    )

    inv_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, body_yaml)

    # build_iset_detail returns an additive SUPERSET of the legacy seam's
    # minimal `_build_iset_detail_for_test` shape (every legacy key present with
    # an equal value, plus richer fields). Verified additive-only by
    # tests/test_scaffold_mutations_lib.py::TestIsetDetailAdditive.
    from vivarium_workbench.lib.report_views import build_iset_detail as _bld
    detail = _bld(ws_root, name)
    if detail is None:
        return {"error": "created investigation but failed to load detail"}, 500
    return detail, 200


def iset_clone(ws_root: Path, body: dict[str, Any]) -> "tuple[dict, int]":
    """POST /api/investigation-clone — clone an investigation into a fresh planning state.

    Moved verbatim from ``server._post_iset_clone_for_test``.  Shells out to
    the workspace's ``scripts/clone_investigation.py`` so the dashboard and the
    standalone CLI share a single source of truth.  Returns the new
    investigation in the same shape as ``GET /api/investigation/<target>`` with an extra
    ``clone_summary`` field.

    Body:
        source:         required, slug of the source investigation.
        target:         required, slug of the target investigation.
        source_prefix:  optional, defaults to first dash-segment of source.
        target_prefix:  optional, defaults to first dash-segment of target.

    Returns (response_dict, status_code).  File side-effects only — no git.
    """
    source = (body.get("source") or "").strip()
    target = (body.get("target") or "").strip()
    if not source or not target:
        return {"error": "source and target are required"}, 400
    if not _ISET_SLUG_RE.match(source) or not _ISET_SLUG_RE.match(target):
        return {"error": "source and target must be kebab-case (^[a-z0-9][a-z0-9-]*$)"}, 400
    if source == target:
        return {"error": "source and target must differ"}, 400

    # Same rationale as investigation_create: resolve through WorkspacePaths so
    # a workspace's `layout:` override is honored, matching build_iset_detail.
    from viva_core.workspace_paths import WorkspacePaths

    inv_root = WorkspacePaths.load(ws_root).investigations
    src_dir = inv_root / source
    if not src_dir.is_dir():
        return {"error": f"source investigation '{source}' not found"}, 404
    dst_dir = inv_root / target
    if dst_dir.exists():
        return {"error": f"target investigation '{target}' already exists"}, 409

    script = ws_root / "scripts" / "clone_investigation.py"
    if not script.is_file():
        return {"error": "workspace is missing scripts/clone_investigation.py"}, 501

    # The workspace's own clone script imports its dependencies, so run it on the
    # WORKSPACE's interpreter when it can serve it (the hosted layout: workbench
    # image + workspace venv); else keep this interpreter. See #1604.
    from vivarium_workbench.lib import env_resolver as _env_resolver
    _py = _env_resolver.resolve_run_interpreter(ws_root)
    argv = [
        _py, str(script),
        "--source", source,
        "--target", target,
        "--source-root", str(ws_root),
        "--target-root", str(ws_root),
        "--json",
    ]
    if body.get("source_prefix"):
        argv += ["--source-prefix", str(body["source_prefix"])]
    if body.get("target_prefix"):
        argv += ["--target-prefix", str(body["target_prefix"])]

    proc = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        return {
            "error": "clone script failed",
            "stderr": (proc.stderr or proc.stdout)[-2000:],
        }, 500
    try:
        summary = json.loads(proc.stdout.strip().split("\n")[-1])
    except (json.JSONDecodeError, IndexError):
        summary = {"stdout_tail": proc.stdout[-500:]}

    # build_iset_detail returns an additive SUPERSET of the legacy seam's
    # minimal shape (see investigation_create) plus the clone_summary field below.
    from vivarium_workbench.lib.report_views import build_iset_detail as _bld
    detail = _bld(ws_root, target)
    if detail is None:
        return {"error": "cloned investigation but failed to load detail"}, 500
    detail["clone_summary"] = summary
    return detail, 200


def delete_investigation(ws_root: Path, body: dict[str, Any]) -> "tuple[dict, int]":
    """POST /api/investigation-delete — remove an investigation directory.

    Resolves the target under ``investigations/<name>/`` ONLY. Previously it
    used ``study_spec.study_dir`` (which prefers ``studies/`` and only falls
    back to ``investigations/``), so "delete investigation foo" would delete a
    *study* named ``foo`` when one existed — a silent data-loss bug (issue
    #1618, bug 11). Studies are deleted through :func:`delete_study` instead.

    Returns (response_dict, status_code). Performs validation + file deletion;
    NO git — the git commit is not yet wired under the FastAPI route (same as
    the sibling create/clone routes).

    Body:
        name / study / investigation: the investigation slug (any alias accepted).

    Status codes:
        400 — name missing.
        404 — investigation directory not found.
        200 — deletion succeeded.
    """
    import shutil

    from viva_core.path_safety import plain_name
    from viva_core.workspace_paths import WorkspacePaths

    name = _extract_name(body)
    if not name:
        return {"error": "name is required"}, 400
    name = plain_name(name, "investigation name")

    # Resolve under investigations/ ONLY — never studies/, so a same-named study
    # can never be the target.
    inv_dir = WorkspacePaths.load(ws_root).investigations / name
    if not inv_dir.is_dir():
        return {"error": f"investigation '{name}' not found"}, 404

    shutil.rmtree(inv_dir)
    return {"ok": True, "name": name}, 200


def delete_study(ws_root: Path, body: dict[str, Any]) -> "tuple[dict, int]":
    """POST /api/study-delete — remove a study directory.

    Resolves the target as a STUDY (``study_spec.study_dir``: studies/ first,
    nested ``investigations/<inv>/studies/<slug>/`` aware) and refuses a dir
    that is actually an investigation (carries ``investigation.yaml``) — that is
    :func:`delete_investigation`'s job. Split out from the old overloaded
    ``investigation-delete`` so the study page's Delete button no longer relies
    on the studies-first resolution of an investigation route (issue #1618,
    bug 11).

    Body:
        name / study / investigation: the study slug (any alias accepted).

    Status codes:
        400 — name missing.
        404 — study directory not found.
        409 — resolved target is an investigation (use investigation-delete).
        200 — deletion succeeded.
    """
    import shutil

    from vivarium_workbench.lib import study_spec as _study_spec

    name = _extract_name(body)
    if not name:
        return {"error": "name is required"}, 400

    # study_dir applies plain_name internally and prefers studies/ over
    # investigations/, so a name that is both a study and an investigation
    # resolves to the study — exactly what a study-delete should target.
    sdir = _study_spec.study_dir(ws_root, name)
    if not sdir.is_dir():
        return {"error": f"study '{name}' not found"}, 404
    if (sdir / "investigation.yaml").is_file():
        # study_dir fell back to an investigations/<name>/ dir — it's an
        # investigation, not a study. Refuse rather than delete the wrong thing.
        return {
            "error": f"'{name}' is an investigation, not a study — "
                     "use investigation-delete",
        }, 409

    shutil.rmtree(sdir)
    return {"ok": True, "name": name}, 200
