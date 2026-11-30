"""Pure builder for the ``POST /api/study-create`` route.

Behaviour-preserving port of the stdlib handler
``server.Handler._post_study_create`` — the "scaffold a new
study" flow: it creates ``investigations/<name>/`` (well, the workspace's
``studies/`` dir keyed by the canonical name) with a ``data/.keep`` plus one of
three scaffold shapes depending on the resolved ``source`` composite:

  * ``@composite_generator`` ref  → ``study.yaml`` via
    :func:`lib.scaffold_yaml.v4_study_scaffold` (dotted ref in ``baseline:``,
    no sidecar).
  * YAML source ref               → ``spec.yaml`` (the legacy v2 shape) plus a
    ``composites/<baseline>.yaml`` sidecar copied verbatim from the source.
  * no ``source``                 → a blank ``study.yaml`` via
    :func:`lib.scaffold_yaml.v4_study_scaffold` with no composite (placeholder
    ``baseline:`` block). Matters because ``WorkspacePaths.iter_study_dirs()``
    only recognizes ``study.yaml`` for the flat ``studies/<name>/`` layout —
    ``spec.yaml`` there is invisible to ``/api/investigations`` and
    ``/api/study/{slug}`` (that legacy shape is only honored under
    ``investigations/<name>/``). A blank study written as ``spec.yaml`` here
    used to return ``{"ok": true}`` yet never appear anywhere.

The single behavioural difference from the live handler is that the git
**commit is DEFERRED**: the legacy server wraps the scaffold in
``_active_branch_action(commit_msg, action)`` (commit-on-active-branch); the
FastAPI path instead runs the ``action`` inline and returns the success body
directly.  All other outcomes are reproduced byte-identically:

  * missing name                 → ``({"error": "name is required"}, 400)``
  * bad name regex               → ``({"error": "name must match [a-zA-Z0-9_-]+"}, 400)``
  * already exists               → ``({"error": "investigation '<name>' already exists"}, 409)``
  * source not resolvable        → ``({"error": "source composite not found: …"}, 404)``
  * action raises                → ``({"error": "action failed: <e>"}, 500)``
                                   (matching ``_active_branch_action``'s no-workstream
                                   fallback shape in ``_commit_or_run``)
  * success                      → ``({"ok": True, "name": <name>}, 200)``

The ``action`` closure is moved verbatim from the handler (``WORKSPACE`` →
``ws_root``, ``workspace_paths()`` → ``WorkspacePaths.load(ws_root)``).  No
``import server`` here.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from vivarium_workbench.lib.workspace_paths import WorkspacePaths


from vivarium_workbench.lib.workspace_paths import add_ws_to_sys_path as _ws_add_to_sys_path


def _append_investigation_member(ws_root: Path, investigation: str, study_name: str) -> None:
    """Add ``study_name`` to ``investigation``'s own member list.

    Real bug found live-testing Vignette-1 (docs/deliverable/cd2/README.md
    §5): the UI's own study-creation dialog already sends ``investigation``
    in its POST body (``walkthrough.js``'s ``post('/api/study-create',
    {name, investigation, ...})``), but nothing on this side ever read it —
    a new study silently landed "Ungrouped" regardless of the dropdown's
    selected value.

    Preserves whichever key the target ``investigation.yaml`` already uses —
    ``studies:`` (legacy) if non-empty, else ``members:`` (current) — mirroring
    :func:`investigation_members.investigation_member_slugs`'s own read-side
    priority exactly, so a newly-added member is never appended to a key
    nothing reads (confirmed live: a real investigation.yaml in this
    workspace, ``whole-cell-model-comparison``, already uses ``members:``,
    with its own comment noting the dashboard reads member studies from
    exactly that key). Idempotent: a slug already present is not duplicated.

    Comment-preserving: the file is a hand-authored document (like that
    ``members:`` comment), so it goes through the same ruamel round-trip the
    feedback writers use (``feedback_actions._ruamel``), with the file's own
    block-sequence indentation detected by ruamel's ``load_yaml_guess_indent``
    so an indented ``  - item`` list is not re-indented.
    """
    from io import StringIO

    from ruamel.yaml.util import load_yaml_guess_indent

    from vivarium_workbench.lib.atomic_io import atomic_write_text
    from vivarium_workbench.lib.feedback_actions import _ruamel
    from vivarium_workbench.lib.investigation_members import investigation_member_slugs

    inv_yaml = WorkspacePaths.load(ws_root).investigations / investigation / "investigation.yaml"
    text = inv_yaml.read_text(encoding="utf-8")
    y = _ruamel()
    _, seq_indent, seq_offset = load_yaml_guess_indent(text)
    if seq_indent is not None:
        y.indent(mapping=2, sequence=seq_indent, offset=seq_offset)
    data = y.load(text) or {}
    key = "studies" if data.get("studies") else "members"
    if study_name in investigation_member_slugs(data):
        return
    if isinstance(data.get(key), list):
        data[key].append(study_name)
    else:
        data[key] = [study_name]
    buf = StringIO()
    y.dump(data, buf)
    atomic_write_text(inv_yaml, buf.getvalue())


def _investigation_is_nested(paths: WorkspacePaths, investigation: str) -> bool:
    """True when ``investigation``'s studies live nested under
    ``investigations/<inv>/studies/`` rather than in the flat ``studies/`` dir.

    This is the viva-superpowers convention (and what
    ``discovery_engine.migrations.nested`` produces). An investigation is treated
    as nested when either:

      * it already has a nested studies dir
        (``investigations/<inv>/studies/`` exists — so a new study joins its
        siblings there), or
      * the workspace has no flat ``studies/`` dir on disk at all (e.g. after a
        nested migration that dropped the ``studies:`` layout key, which would
        otherwise strand a new study in a fresh top-level ``studies/``).

    Otherwise the workspace is flat and the default behavior is preserved. The
    nested studies root is formed the same way the canonical
    :meth:`WorkspacePaths.iter_study_dirs` resolver walks it
    (``investigations`` layout dir + ``studies``), never a hardcoded literal.
    """
    nested_root = paths.investigations / investigation / "studies"
    if nested_root.is_dir():
        return True
    if not paths.studies.is_dir():
        return True
    return False


def _study_slug_exists(paths: WorkspacePaths, slug: str) -> bool:
    """Whether a study named ``slug`` already exists anywhere the layout-aware
    resolver can see it — flat ``studies/<slug>/`` OR nested
    ``investigations/<inv>/studies/<slug>/`` (via :meth:`WorkspacePaths.study_dir`
    with ``must_exist=True``). Used so the 409 existence check covers the nested
    path, not just the flat one."""
    try:
        paths.study_dir(slug, must_exist=True)
        return True
    except FileNotFoundError:
        return False


def _record_investigation_backref(inv_dir: Path, investigation: str) -> None:
    """Write ``investigation: <slug>`` onto the new study's spec file.

    For a nested study the enclosing path already encodes ownership, but the
    explicit back-ref makes the study.yaml self-describing and matches what
    :meth:`WorkspacePaths.study_owner` reads for the flat layout. Inserted as a
    live top-level field right after the ``name:`` line so the scaffold's
    commented narrative spine is preserved; idempotent (skips a file that
    already declares ``investigation:``)."""
    for fname in ("study.yaml", "spec.yaml"):
        spec = inv_dir / fname
        if not spec.is_file():
            continue
        text = spec.read_text(encoding="utf-8")
        if re.search(r"(?m)^investigation:\s", text):
            return
        line = f"investigation: {investigation}\n"
        lines = text.splitlines(keepends=True)
        for i, ln in enumerate(lines):
            if re.match(r"^name:\s", ln):
                lines.insert(i + 1, line)
                spec.write_text("".join(lines), encoding="utf-8")
                return
        spec.write_text(line + text, encoding="utf-8")
        return


def study_create(ws_root: Path, body: dict) -> "tuple[dict, int]":
    """Scaffold a new study directory.

    Pure file-side-effect builder — no HTTP, no git.  ``source`` is an optional
    composite ref (e.g. ``pkg.composites.foo``) that seeds the investigation
    with a baseline composite.  If omitted an empty study is created.  The
    legacy ``composite`` field is accepted but ignored when ``source`` is
    provided.

    ``investigation`` (optional): slug of an existing investigation to add
    this study to as a member (see :func:`_append_investigation_member`).
    Validated up front — an unknown investigation is a 404, same as every
    other pre-flight check here, rather than silently creating an
    unassociated study.

    Returns ``(response_dict, status_code)``.
    """
    name = (body.get("name") or "").strip()
    source = (body.get("source") or "").strip()
    investigation = (body.get("investigation") or "").strip()
    # The "+ Study" dialog sends the free-text research question; persist it on
    # the scaffold so it is not dropped (issue #1618, bug 1).
    question = (body.get("question") or "").strip()
    if not name:
        return {"error": "name is required"}, 400
    if not re.match(r"^[a-zA-Z0-9_-]+$", name):
        return {"error": "name must match [a-zA-Z0-9_-]+"}, 400

    paths = WorkspacePaths.load(ws_root)

    # Validate the target investigation first — an unknown one is a 404 (same as
    # every other pre-flight check), and knowing it exists lets us consult its
    # layout before choosing where the study folder lands.
    nested = False
    if investigation:
        target_inv_yaml = paths.investigations / investigation / "investigation.yaml"
        if not target_inv_yaml.is_file():
            return {"error": f"investigation {investigation!r} not found"}, 404
        nested = _investigation_is_nested(paths, investigation)

    # Nested investigations keep their studies under
    # investigations/<inv>/studies/<name>/ (viva-superpowers convention / what
    # discovery_engine.migrations.nested produces) so a new study lands with its
    # siblings; otherwise keep the flat studies/<name>/ layout (issue #1819).
    if nested:
        inv_dir = paths.investigations / investigation / "studies" / name
    else:
        inv_dir = paths.studies / name

    # 409 if the chosen target dir is occupied, an investigation already owns the
    # name, or a study by that name already exists anywhere (flat OR nested).
    if inv_dir.exists() \
            or (paths.investigations / name).exists() \
            or _study_slug_exists(paths, name):
        return {"error": f"investigation '{name}' already exists"}, 409

    # Resolve source composite if provided. YAML refs land in the
    # legacy v2-shape with a copied sidecar; @composite_generator refs
    # land in the v3 shape (no sidecar — just store the dotted ref in
    # `baseline:`), which sidesteps the "can't serialize live Process
    # instances" problem for v2ecoli-style composites.
    source_path = None
    is_generator = False
    baseline_name = None
    if source:
        _ws_add_to_sys_path(ws_root)
        from vivarium_workbench.lib.investigation_migrate import (
            _resolve_composite_source_or_generate,
        )
        try:
            source_path, is_generator, baseline_name = (
                _resolve_composite_source_or_generate(source, ws_root)
            )
        except (FileNotFoundError, ValueError) as e:
            return {"error": f"source composite not found: {e}"}, 404

    def action():
        import shutil as _shutil
        inv_dir.mkdir(parents=True, exist_ok=False)
        (inv_dir / "data").mkdir()
        (inv_dir / "data" / ".keep").write_text("", encoding="utf-8")

        if is_generator and baseline_name:
            # v4-shape scaffold: dotted ref lives in `baseline:` (no
            # sidecar — sidesteps the "can't serialize live Process
            # instances" problem for @composite_generator refs). The 14-
            # section narrative spine is emitted as commented placeholders
            # so the user sees the target shape — the same shape the
            # dnaa-replication investigation evolved through use — without
            # having to read docs first.
            from vivarium_workbench.lib.scaffold_yaml import (
                v4_study_scaffold,
            )
            body_yaml = v4_study_scaffold(
                name,
                composite=source,
                baseline_name=baseline_name,
                question=question,
            )
            (inv_dir / "study.yaml").write_text(body_yaml, encoding="utf-8")
        elif source_path and baseline_name:
            # Legacy v2-shape spec: seed with a baseline composite entry.
            composites_dir = inv_dir / "composites"
            composites_dir.mkdir(parents=True, exist_ok=True)
            sidecar = composites_dir / f"{baseline_name}.yaml"
            _shutil.copy2(source_path, sidecar)
            spec = {
                "name": name,
                "description": question,
                "composites": [
                    {
                        "name": baseline_name,
                        "source": source,
                        "document": f"./composites/{baseline_name}.yaml",
                    }
                ],
                "simulations": [
                    {
                        "name": "baseline",
                        "composite": baseline_name,
                        "kind": "single",
                        "overrides": {},
                        "steps": 10,
                    }
                ],
                "observables": [],
                "visualizations": [],
                "status": "planned",
            }
            (inv_dir / "spec.yaml").write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
        else:
            # Blank study — no composite yet. Must be the v4 study.yaml shape
            # (not spec.yaml): iter_study_dirs() only recognizes study.yaml
            # under the flat studies/<name>/ layout, so a spec.yaml here would
            # be scaffolded successfully yet stay permanently invisible to
            # /api/investigations and /api/study/{slug}.
            from vivarium_workbench.lib.scaffold_yaml import v4_study_scaffold
            body_yaml = v4_study_scaffold(name, question=question)
            (inv_dir / "study.yaml").write_text(body_yaml, encoding="utf-8")

        if nested:
            # Self-describing back-ref for the nested study (the path already
            # encodes ownership, but study_owner also reads this field).
            _record_investigation_backref(inv_dir, investigation)

        if investigation:
            _append_investigation_member(ws_root, investigation, name)

    # Deferred commit: the live handler wraps ``action`` in
    # ``_active_branch_action(commit_msg, action)`` (commit-on-active-branch).
    # The FastAPI path runs the action inline; on raise it mirrors the
    # ``_commit_or_run`` no-workstream fallback shape ``{"error": "action
    # failed: <e>"}, 500``.
    try:
        action()
    except Exception as e:
        return {"error": f"action failed: {e}"}, 500
    return {"ok": True, "name": name}, 200
