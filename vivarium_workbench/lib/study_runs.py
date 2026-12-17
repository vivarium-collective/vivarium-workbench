"""Study-run orchestrators extracted from server.py.

These are the ``ws_root``-parameterized study-run engine entrypoints (study-run
engine extraction, phase E4) — the orchestration stage that drives a study run
end to end: resolve the study spec, build/resolve the baseline (or variant)
composite state, dispatch the simulation subprocess (or delegate an ensemble
sweep to v2ecoli-workflow), then fire the post-run side-effects (render viz,
post-run scripts, analyses, outcome sync). These orchestrators are called
directly by the FastAPI study-run routes (and the tests import them from here);
``server.py`` no longer has the ``_post_study_run_*_for_test`` functions.

None of these functions import ``server``. They reuse the already-extracted lib
engine pieces — ``composite_subprocess`` (E1), ``study_run_state`` (E2),
``study_run_post`` (E3) — plus existing lib helpers (``study_spec``,
``lifecycle_mutations``, ``investigations``, ``study_crud_mutations``,
``composite_runs``, ``ensemble_config``, ``spec_migration``). The workspace root
is threaded explicitly as ``ws_root`` (replacing the server ``WORKSPACE`` global)
so the module stays importable standalone.

Functions
---------
run_study_baseline       → run a study's baseline composite + post-run stages
run_study_variant        → run a variant (single-run) or delegate an ensemble sweep
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import yaml

from vivarium_workbench.lib import composite_subprocess
from vivarium_workbench.lib import lifecycle_mutations
from vivarium_workbench.lib import run_core
from vivarium_workbench.lib import study_run_post
from vivarium_workbench.lib import study_run_state
from vivarium_workbench.lib import study_spec
from viva_core.errors import APIError
from vivarium_workbench.lib.study_crud_mutations import _study_name_from_body
from viva_core.workspace_paths import add_ws_to_sys_path


def _named_backend_runs_documents(ws_root) -> bool:
    """A study run goes to the selected backend as a document (step 1b: ``backends.select``): compose-api or
    viva-core today.

    Step P2 Routes Rt3: decided by facet, never by which backend it is. A backend that runs the workspace as its own
    build (``builds``: sms-legacy) is asked first and is not a document run (the baseline reaches it through
    ``builds.run_study`` in :func:`run_study_baseline`); any other selected backend runs documents; nothing selected
    is a local run. The coupling with ``run_study_baseline``'s ``chosen.builds is not None`` branch is deliberate:
    exactly one of the two applies to a selected backend."""
    from vivarium_workbench.lib import backends

    chosen = backends.select(ws_root)
    if chosen is None or chosen.builds is not None:
        return False
    return True


#: The run targets a launch may state (``backends.resolve_run_target``'s answers), and how a refusal names them.
_TARGET_WORDS = {"local": "this machine (Local)", "deployment": "the remote backend (Cloud)"}


def _refuse_another_target(ws_root, body) -> "tuple[dict, int] | None":
    """Refuse a study launch whose stated ``run_target`` is not where it would run; ``None`` lets it go.

    The page that launches a study shows where its runs go (the composite card's run-target chip, read from
    ``/api/remote-dispatch-preflight``, which answers ``backends.resolve_run_target``) and sends that as
    ``run_target``. The server resolves the target itself, as every run entrypoint does, and never trusts the page
    for it: a launch whose target changed since the page drew its chip (a backend named or pinned meanwhile, say)
    is refused, rather than run somewhere other than the place the person saw. Absent, the server's target stands,
    as before. A named backend that cannot be reached raises ``APIError`` (502, wb#1630), as it does on every route.
    """
    asked = body.get("run_target")
    if asked in (None, ""):
        return None
    if asked not in _TARGET_WORDS:
        return {"error": f"run_target must be one of {sorted(_TARGET_WORDS)}, got {asked!r}",
                "reason": "invalid-run-target"}, 400
    from vivarium_workbench.lib import backends

    actual = backends.resolve_run_target(ws_root)
    if asked == actual:
        return None
    # Cloud stated where no backend runs this workspace's studies: the chip's Cloud scope picked a build for the
    # cards' runs (an SMS build), which a study launch does not run; reloading would not change that.
    fix = ("no remote backend runs this workspace's studies, so a build picked with the Cloud chip applies to "
           "composite runs only: switch the Runs chip to Local, then launch again" if actual == "local" else
           "reload the page (its Runs chip then shows where study runs go), then launch again")
    return {"error": f"this study's runs go to {_TARGET_WORDS[actual]}, not {_TARGET_WORDS[asked]} as the page "
                     f"showed: {fix}",
            "reason": "run-target-changed", "run_target": actual}, 409


def _arm_settings(spec, **arm) -> "tuple[dict, tuple[dict, int] | None]":
    """``(settings, None)``: the arm's checked run settings (``study_spec.arm_run_settings``), or ``({}, (body,
    400))`` for a declaration compose-api's runner would refuse (``invalid-environment``, the card's reason)."""
    from viva_core import run_environment

    try:
        return study_spec.arm_run_settings(spec, **arm), None
    except run_environment.InvalidEnvironment as e:
        return {}, ({"error": str(e), "reason": "invalid-environment"}, 400)


def _settings_unsupported(settings, chosen) -> "tuple[dict, int] | None":
    """A remote run of an arm with run settings goes only to compose-api, which applies them (as the document's
    ``environment``); any other backend would drop them, so the run is refused (409 ``environment-unsupported``, the
    card's answer), never sent without them. ``None`` when there are none, or the backend is compose-api."""
    from vivarium_workbench.lib import backends

    if not settings or chosen is backends.COMPOSE:
        return None
    name = getattr(chosen, "name", None) or "the selected backend"
    return {"error": f"this arm declares run settings, which are sent only to compose-api runs, and this run goes "
                     f"to {name}", "reason": "environment-unsupported"}, 409


def _noting_canonical_skipped(answer, skipped, spec_id):
    """A remote baseline's ``(body, status)``, saying so when it stands in for the study's default canonical script
    (``skipped``, its name), which runs only on this machine; unchanged otherwise, or when the dispatch failed."""
    out, code = answer
    if not skipped or not isinstance(out, dict) or code >= 400:
        return answer
    return {**out, "canonical_skipped": skipped,
            "note": f"the canonical script {skipped!r} runs only on this machine, so the baseline composite "
                    f"{spec_id!r} was sent to the remote backend instead"}, code


def _settings_kw(settings) -> dict:
    """``{"environment": settings}`` for a call that takes an arm's run settings, ``{}`` when there are none: a run
    without settings makes exactly the calls it made before run settings existed."""
    return {"environment": dict(settings)} if settings else {}


def _with_settings(body: dict, settings: dict, chosen) -> dict:
    """A study launch's remote submit body for the backend ``chosen``: on compose-api, ``require_head_build`` (a HEAD
    with no ready build where Commit and build makes them is refused, ``remote_run_compose.unbuilt_head``, never run
    as the registry's pin or the default); and the arm's run settings as ``environment`` when it has any (the key the
    composite card's launch uses; ``_settings_unsupported`` has refused them for any other backend). Another backend
    is sent exactly what it was sent before."""
    from vivarium_workbench.lib import backends

    extra = {"require_head_build": True} if chosen is backends.COMPOSE else {}
    return {**body, **extra, **({"environment": settings} if settings else {})}


def _study_runtime_emitter(runtime_cfg):
    """Resolve a study's own emitter override from its ``runtime:`` block.

    Fable A #1b: the study scaffold documents ``runtime.default_emitter``
    (``lib/scaffold_yaml.py:112-115,443-447`` — matching the workspace-level
    key read by ``emitters.default_emitter``), but this reader historically
    only checked ``runtime.emitter``, so a scaffolded study's setting was
    silently ignored and the run fell through to the workspace default.
    Accept both; the more specific/explicit ``emitter`` wins when both are
    set, else fall back to ``default_emitter``. Returns ``None`` (unchanged
    behavior) when neither key is set, letting the caller continue to the
    investigation/workspace-default fallback.
    """
    runtime_cfg = runtime_cfg or {}
    return runtime_cfg.get("emitter") or runtime_cfg.get("default_emitter")


def _migrated_study_spec(spec_file) -> dict:
    """``study.yaml`` as a run reads it: the raw file, legacy v2 shapes (``baseline: <str>``, ``variants: [...]``)
    migrated to the v3 lists. In memory only; the file is not rewritten."""
    from viva_core.spec_migration import migrate_v2_to_v3

    return migrate_v2_to_v3(yaml.safe_load(Path(spec_file).read_text(encoding="utf-8")) or {})


def _projected_study_spec(spec: dict) -> dict:
    """The v4-redesign projection: legacy fields (baseline list, variants list, behavior_tests, simulation_set)
    synthesised from a v4 ``conditions`` block. Idempotent on v3 (no-op when ``conditions`` is absent)."""
    if spec.get("schema_version") == 4 and isinstance(spec.get("conditions"), dict):
        from vivarium_workbench.lib.investigations import _project_v4_redesign_to_legacy_view
        return _project_v4_redesign_to_legacy_view(spec)
    return spec


def _study_emit_paths(study_dir, spec: dict) -> list:
    """What a run of the study records: the paths its observables name (v2ecoli friction #14), else the baseline
    composite's own ``emitters:`` declaration, so a composite that says what it emits is honored without the
    study restating it. ``spec`` is :func:`_projected_study_spec`'s."""
    from vivarium_workbench.lib import composite_runs as cr

    return cr.collect_emit_paths_from_spec(spec) or _composite_declared_emit_paths(study_dir, spec)


def study_emit_paths(study_dir) -> list:
    """:func:`_study_emit_paths` for the study in ``study_dir``, read from its ``study.yaml`` the way a run reads
    it (a remote dispatch records what a local run of the study records)."""
    spec_file = study_spec.study_spec_file(Path(study_dir))
    return _study_emit_paths(study_dir, _projected_study_spec(_migrated_study_spec(spec_file)))


def _composite_declared_emit_paths(study_dir, spec) -> list:
    """Union of the ``emitters: [{paths: [...]}]`` declarations across the
    study's composite documents. The fallback emit set when a study declares no
    observables — honors a composite that states what it emits. Scans the
    study's ``composites/`` dir directly (the v2->v3 projection drops the per-
    entry ``document`` path), falling back to any entry ``document`` paths."""
    from pathlib import Path
    from process_bigraph.composite_generator import emitter_defaults
    from vivarium_workbench.lib.composite_resolve import declared_emit_paths
    out: list = []
    docs: list = []
    comp_dir = Path(study_dir) / "composites"
    if comp_dir.is_dir():
        docs.extend(sorted(comp_dir.glob("*.yaml")))
    for c in list(spec.get("composites") or []) + list(spec.get("baseline") or []):
        docrel = c.get("document") if isinstance(c, dict) else None
        if docrel:
            docs.append(Path(study_dir) / docrel)
    seen: set = set()
    for docp in docs:
        if docp in seen or not docp.is_file():
            continue
        seen.add(docp)
        try:
            doc = yaml.safe_load(docp.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        for p in declared_emit_paths(emitter_defaults(doc)):
            if p not in out:
                out.append(p)
    return out


def _resolve_study_dir(ws_root, name):
    """Resolve a study's directory honoring the workspace ``layout:`` map.

    Delegates to :func:`study_spec.study_dir` — :class:`WorkspacePaths` (nested
    investigations/<inv>/studies/<s> and relocated layouts), falling back to the
    layout-mapped ``studies`` / ``investigations`` roots for legacy studies whose
    dir lacks a ``study.yaml`` (so WorkspacePaths' study.yaml gate skips them),
    e.g. the ``spec.yaml`` study ``POST /api/study-create-from-composite`` writes.
    """
    return study_spec.study_dir(ws_root, name)


def _materialize_federated_study(ws_root, name):
    """Make a read-only FEDERATED study runnable by copying its ``study.yaml``
    into the host ``studies/<name>/``.

    A study shipped inside an installed module (or under ``external/<repo>/``)
    resolves for browsing/detail (federation, #1177/#1189) but its own dir is
    read-only, so a run can't write ``runs.db``/outputs there. When the host has
    no spec for ``name`` but a federated one exists, copy just the spec into the
    host workspace: the run then reads the spec and writes its outputs into the
    host ``studies/<name>/``. The run's composite is resolved from the workspace
    ``build_core`` (which, with catalog-imports chaining, sees the installed
    module's composite), so only the spec needs materializing. No-op for a native
    study or when nothing federated matches; best-effort — any failure just leaves
    the caller to 404 as before.
    """
    from pathlib import Path
    from viva_core.workspace_paths import WorkspacePaths
    if study_spec.study_spec_file(_resolve_study_dir(ws_root, name)).is_file():
        return  # already a host study
    try:
        from viva_core import federation as _fed
        found = _fed.find_federated_study(ws_root, name)
    except Exception:  # noqa: BLE001
        found = None
    if not found:
        return
    _fed_dir, _lw, fed_spec = found
    try:
        host_dir = WorkspacePaths.load(ws_root).studies / name
        host_dir.mkdir(parents=True, exist_ok=True)
        dest = host_dir / "study.yaml"
        if not dest.exists():
            dest.write_text(Path(fed_spec).read_text(encoding="utf-8"), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _load_study_spec_for_flush(study_dir):
    """Best-effort reload + migrate of a study's spec for the post-run flush
    stages (viz / post-run-scripts / analyses operate against the study's
    CURRENT declared spec — a rerun should pick up e.g. a newly-added
    analysis, not a frozen copy of the original run's spec). Missing or
    unparsable degrades to ``{}`` so the flush's own per-stage try/excepts
    no-op gracefully rather than blocking a completed run's response.
    """
    try:
        sf = study_spec.study_spec_file(study_dir)
        if not sf.is_file():
            return {}
        spec = yaml.safe_load(sf.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    from viva_core.spec_migration import migrate_v2_to_v3
    spec = migrate_v2_to_v3(spec)
    if spec.get("schema_version") == 4 and isinstance(spec.get("conditions"), dict):
        from vivarium_workbench.lib.investigations import _project_v4_redesign_to_legacy_view
        spec = _project_v4_redesign_to_legacy_view(spec)
    return spec


def _run_post_run_flush(ws_root, study_dir, spec, spec_id, run_id, full_params,
                        generator_overrides, response, skip_analyses=False):
    """The full post-run flush, shared by the study-baseline launch
    (via ``launch_into_study``/``_launch_run_and_flush``) and the study-variant
    launch paths (both single-run and delegated-ensemble). Extracted VERBATIM
    from the former inline tail (study_runs.py ~L199-253 baseline /
    ~L459-502 variant) — mutates + returns ``response`` with each stage's
    outputs. ALL stages must remain, in order:
      1. render_study_visualizations   5. conclusion_card.write_conclusion_card
      2. run_post_run_scripts          6. capture_run_params / write_run_params
      3. run_study_analyses            7. auto_evaluate.evaluate_on_run_completion
      4. study_outcomes.sync           8. _sync_parent_investigation
    Stage 5 (the Decide tab's default "conclusion" report card) runs right
    after stage 4 so outcomes/gate/findings are fresh when it's computed.

    ``skip_analyses`` (store data-flow refactor, Task 1): when True, stage 3
    (``run_study_analyses``) is skipped entirely. Set by ``env_worker._run_study``,
    which invokes the study's ``analyses:`` directly (with real ``study_dir``/
    ``runs_db`` context) and folds their verdicts into its own reply — running
    them again here would double-run them (and, for scale=single analyses like
    ``comparison_cards``, fail — no parquet/run-store context in this path).
    Every other caller leaves this False (unchanged behavior).
    """
    # Render canonical viz: composite defaults from
    # @composite_generator(visualizations=...) merged with Study-declared
    # ones (Study wins on name collision). Writes HTML under
    # <study_dir>/viz/. Per-viz errors absorbed; others still render.
    viz_files, viz_errors = study_run_post.render_study_visualizations(
        ws_root, study_dir, spec, spec_id,
    )
    if viz_files:
        response.setdefault("viz_files", []).extend(viz_files)
    if viz_errors:
        response.setdefault("viz_errors", []).extend(viz_errors)
    # Mirror the study's visualizations into the run's own artifact
    # (.pbg/runs/<run_id>/viz.json = {name: html}) so the Runs-tab per-run
    # "download viz" button resolves. The study-baseline flow never wrote the
    # run-dir viz.json — only the composite/env-worker run paths did — so the
    # button 404'd for every study-launched run.
    #
    # Prefer STATIC image visualizations (address `image:<rel>`): read the
    # referenced file (e.g. a pre-rendered bigraph-loom SVG) directly and embed
    # it. render_study_visualizations can't render these — it looks the address
    # up as a Visualization class and writes a "Failed to render" stub — so we
    # bypass it for image entries and fall back to any real rendered HTML for
    # the rest. Best-effort; never fail a run.
    if run_id:
        try:
            from pathlib import Path
            from vivarium_workbench.lib.run_viz import write_run_viz
            viz_html: dict[str, str] = {}
            # 1. Static image visualizations, resolved from the study spec.
            for v in (spec.get("visualizations") or []):
                if not isinstance(v, dict):
                    continue
                addr = str(v.get("address") or "")
                if not addr.startswith("image:"):
                    continue
                img = Path(study_dir) / addr[len("image:"):]
                if not img.is_file():
                    continue
                try:
                    content = img.read_text(encoding="utf-8")
                except OSError:
                    continue
                name = v.get("name") or img.name
                # Store the RAW SVG so the Runs-tab "Viz" action can serve it as
                # a direct file download (build_run_artifact detects image-only
                # viz.json and attaches the file(s) / a .zip instead of an inline
                # HTML page).
                if img.suffix.lower() == ".svg" or content.lstrip().startswith("<"):
                    viz_html[name] = content
                    # Emit the sibling PNG too (rendered alongside the SVG), as a
                    # data-URI, so the download bundles both formats of every image.
                    png = img.with_suffix(".png")
                    if png.is_file():
                        import base64
                        b64 = base64.b64encode(png.read_bytes()).decode("ascii")
                        png_key = (name[:-4] if name.lower().endswith(".svg") else name) + ".png"
                        viz_html[png_key] = f"data:image/png;base64,{b64}"
            # 2. Any successfully-rendered (non-stub) HTML from the viz render.
            for rel in (viz_files or []):
                p = Path(study_dir) / rel
                if not p.is_file():
                    continue
                key = p.name[:-5] if p.name.endswith(".html") else p.name
                if key in viz_html:
                    continue
                try:
                    html = p.read_text(encoding="utf-8")
                except OSError:
                    continue
                if "Failed to render" not in html:
                    viz_html[key] = html
            # 3. Inline Visualization-STEP HTML the run itself captured
            #    (render_results in the child subprocess) — e.g. a composite's
            #    embedded spatial-snapshot viz (viva-munk MultibodyVizStep, a
            #    tyssue/CPM snapshot step). These aren't declared visualizations[],
            #    so the loops above miss them; merge them so they reach viz.json →
            #    the study's native gallery. render_results yields a {'html': ...}
            #    payload, so pull the HTML string out.
            for key, payload in (response.get("viz_html") or {}).items():
                html = payload.get("html") if isinstance(payload, dict) else payload
                if (isinstance(html, str) and html.strip()
                        and "Failed to render" not in html and key not in viz_html):
                    viz_html[key] = html
            # Single framework-aligned write path (shared with the canonical
            # sims/run.py runners) — see lib/run_viz.write_run_viz.
            write_run_viz(ws_root, run_id, viz_html)
        except Exception:  # noqa: BLE001 — artifact mirror is best-effort
            pass
    # post_run_scripts: study-yaml-declared scripts to invoke after the
    # auto-render dispatch. Pattern for hand-rolled render scripts that
    # don't fit the @Visualization class registry (e.g. chromosome-state
    # snapshotters that run their own sim and write HTML directly).
    # Schema:
    #   post_run_scripts:
    #   - path: scripts/render_chromosome_timeline.py
    #     args: ["--study", "dnaa-02", "--spec", "...", "--steps", "600"]
    #     timeout_s: 1800
    script_files, script_errors = study_run_post.run_post_run_scripts(spec, ws_root)
    if script_files:
        response.setdefault("post_run_script_files", []).extend(script_files)
    if script_errors:
        response.setdefault("post_run_script_errors", []).extend(script_errors)
    # Post-run analysis hook: run spec.analyses[] steps over the parquet emitter
    # output.  Synchronous (runs before this HTTP response returns) so the
    # analysis outputs are on disk by the time the client refreshes.
    # Skipped when the caller (env_worker._run_study) is handling analyses
    # itself, directly — see the ``skip_analyses`` docstring above.
    # Same primitive as the composite path's run_declared_results
    # (declared_results.py) -- see tests/test_results_no_drift.py.
    if not skip_analyses:
        analysis_files, analysis_errors = study_run_post.run_study_analyses(
            study_dir, spec, run_id, ws_root)
        if analysis_files:
            response.setdefault("analysis_files", []).extend(analysis_files)
        if analysis_errors:
            response.setdefault("analysis_errors", []).extend(analysis_errors)
    try:
        from discovery_engine.study import outcomes as study_outcomes
        study_outcomes.sync(study_dir)  # record runs + compute outcomes
    except Exception as exc:  # never fail a successful run on a record error
        print(f"[study_outcomes] sync failed: {exc}", file=sys.stderr)
    # Default "conclusion" report card: the Decide tab's three-track verdict,
    # computed + persisted as a workflow artifact (mirrors write_gate_evaluator).
    # Runs AFTER study_outcomes.sync so outcomes/gate/findings are fresh.
    try:
        from vivarium_workbench.lib import conclusion_card
        conclusion_card.write_conclusion_card(study_dir)
    except Exception as exc:  # never fail a successful run on a report-card error
        print(f"[conclusion_card] write failed: {exc}", file=sys.stderr)
    # Feedback-friction: capture this run's effective parameters onto
    # runs[].provenance.params (guarded; no-op on older viva_superpowers).
    # Runs AFTER study_outcomes.sync so the runs[] entry exists to attach to.
    try:
        from viva_superpowers import run_params
        captured = run_params.capture_run_params(
            full_params, overrides=generator_overrides)
        run_params.write_run_params(
            study_dir, run_id, captured, source="dashboard-runner")
    except Exception as exc:
        print(f"[run_params] capture failed: {exc}", file=sys.stderr)
    # Feedback-friction: auto-evaluate the study's behavior tests against the
    # just-completed run so per-study test pills stop showing pending
    # (guarded; SAFE DEFAULT — never stamps canonical).
    try:
        from vivarium_workbench.lib import auto_evaluate
        auto_evaluate.evaluate_on_run_completion(study_dir, run_id, ws_root=ws_root)
    except Exception as exc:  # never fail a successful run on an eval error
        print(f"[auto_evaluate] failed: {exc}", file=sys.stderr)
    # Default "behavior-tests" report card: every study's behavior tests ARE a
    # report card. Written AFTER auto_evaluate so runs[].outcomes are fresh
    # (mirrors write_conclusion_card; never fails a run).
    try:
        from vivarium_workbench.lib import behavior_test_card
        behavior_test_card.write_behavior_test_card(study_dir)
    except Exception as exc:  # never fail a successful run on a report-card error
        print(f"[behavior_test_card] write failed: {exc}", file=sys.stderr)
    lifecycle_mutations._sync_parent_investigation(ws_root, study_dir)  # SP1: roll up to investigation
    return response


def _composite_default_n_steps(ws_root, spec_id) -> "int | None":
    """The composite's own declared ``default_n_steps`` (a positive int) or ``None``.

    Best-effort: any lookup failure returns ``None`` and never blocks a run. Lets a
    study that declares no ``n_steps`` of its own run its composite's intended length
    instead of the legacy 5-tick smoke."""
    if not spec_id:
        return None
    try:
        from viva_core import composite_lookup as _cl
        return _cl.composite_steps_index(ws_root).get(str(spec_id))
    except Exception:  # noqa: BLE001 — a steps-hint lookup must never block a run
        return None


def _launch_run_and_flush(ws_root, study_dir, spec_id, params, n_steps, *,
                          plan, pkg, ws_data, manifest, emitter, emit_paths,
                          runtime, label, db_file, dry_run=False, reran_from=None,
                          skip_analyses=False, environment=None):
    """Run-launch + full 7-stage flush tail of ``launch_into_study``, split
    out so manifest-building (which must happen even when this seam is
    stubbed in tests) stays outside it. ``plan`` is the already-resolved
    ``run_core.invoke_run`` result (remote-build guard already applied by
    the caller); this only extracts ``run_id`` from it.

    ``reran_from`` (reproducible-rerun-spine Task 4) is the ORIGINAL run_id
    this run reproduces, when it was launched via ``rerun.run_rerun``.
    Forwarded to ``composite_subprocess.run_composite_subprocess`` so its
    completion tail can call ``rerun.verify_reproduction`` once this run's
    own ``result_fingerprint`` is stored — mirroring ``run_runner.execute``'s
    own ``reran_from`` handling (Task 3) for the composite-origin path.

    ``skip_analyses`` (store data-flow refactor, Task 1) is forwarded verbatim
    to ``_run_post_run_flush`` — see its docstring.
    """
    run_id = plan.run_id
    runtime = runtime or {}

    # XArrayEmitter buffers ~hundreds of ticks before flushing, so the legacy
    # 5-tick default produces empty zarr stores. Workspaces declare a sensible
    # baseline run length via runtime.default_n_steps; failing that we use the
    # composite's OWN default_n_steps (its author's intended length), and fall back
    # to 5 only if none of the caller, the workspace, or the composite specifies one
    # (preserves the legacy quick-smoke behaviour for SQLite workspaces, and the
    # workspace default still wins so the XArray fix above is never regressed).
    ws_runtime = (ws_data.get("runtime") or {}) if isinstance(ws_data, dict) else {}
    ws_default_n_steps = ws_runtime.get("default_n_steps")
    steps = int(n_steps or ws_default_n_steps or _composite_default_n_steps(ws_root, spec_id) or 5)

    if dry_run:
        return {
            "dry_run": True,
            "request": {
                "spec_id": spec_id,
                "overrides": params,
                "steps": steps,
                "run_id": run_id,
                "db_file": db_file,
                **({"environment": dict(environment)} if environment else {}),
            },
        }, 200

    # baseline.step: give the Step a per-run analysis output dir
    # (`<study>/analyses/<run_id>/`) via its config, so a Step can drop a
    # downloadable artifact (e.g. a JSON) that the Analysis/Runs tab lists under
    # this run. Injected only for Step baselines (composite generators would
    # reject an unknown build parameter); a Step that doesn't use it ignores it.
    from vivarium_workbench.lib import step_baseline as _step_baseline
    if _step_baseline.is_step_spec(spec_id):
        from pathlib import Path as _P
        params = dict(params or {})
        params.setdefault("analysis_out_dir", str(_P(study_dir) / "analyses" / run_id))

    state, err = study_run_state.resolve_study_baseline_state(ws_root, pkg, spec_id, params)
    if err is not None:
        return err, 400
    # v2ecoli friction #6: subprocess timeout from study yaml so a 3600-step
    # baseline isn't killed by the 120s default. Per-study override.
    timeout_s = int(runtime.get("subprocess_timeout_s") or 1800)
    study_max_generations = runtime.get("max_generations")
    study_single_daughters = runtime.get("single_daughters")
    response, code = composite_subprocess.run_composite_subprocess(
        ws_root,
        pkg=pkg, state=state, steps=steps, db_file=db_file,
        run_id=run_id, spec_id=spec_id, label=label, sim_name=label,
        overrides=params, timeout=timeout_s,
        emit_paths=emit_paths, study_emitter=emitter,
        study_max_generations=study_max_generations,
        study_single_daughters=study_single_daughters,
        manifest=manifest, reran_from=reran_from, **_settings_kw(environment),
    )
    if code == 200:
        # F2: do NOT append to study.yaml.runs[] — the runs_meta row
        # written by _run_composite_subprocess (via composite_runs.save_metadata)
        # IS the canonical record. The Runs tab reads runs.db directly via
        # _read_runs_db_for_study + _enrich_runs_with_meta; appending here
        # would duplicate the same fact in two places and let them drift.
        spec = _load_study_spec_for_flush(study_dir)
        full_params = dict(params or {})
        if n_steps is not None:
            full_params["n_steps"] = n_steps
        response = _run_post_run_flush(
            ws_root, study_dir, spec, spec_id, run_id, full_params, params, response,
            skip_analyses=skip_analyses)
    return response, code


#: Largest number of simulations a LOCAL study run may declare, read via
#: ``env_compat.get_env`` (so the full variable is
#: ``VIVARIUM_WORKBENCH_LOCAL_RUN_MAX_SIMULATIONS``). Config-overridable in the
#: spirit of ENV_WORKER_CALL_TIMEOUT — a stated policy, not a prediction.
#: 0 or negative disables the check.
_SCALE_BUDGET_SUFFIX = "LOCAL_RUN_MAX_SIMULATIONS"
_SCALE_BUDGET_ENV = "VIVARIUM_WORKBENCH_" + _SCALE_BUDGET_SUFFIX
_SCALE_BUDGET_DEFAULT = 50


def _declared_scale_exceeds_budget(params) -> "tuple[int, int] | None":
    """``(declared, budget)`` when a study declares more simulations than a local
    run may take, else ``None``.

    Declared scale is ``n_seeds x n_generations`` — the two knobs the deployment
    path already forwards to viva-api (`study_runs`' dispatch reads exactly these
    from the same dict). Absent knobs mean 1, so an undeclared study is never
    blocked: silence is not a claim of scale.

    Deliberately arithmetic on DECLARED values, never inference. The cost of a
    composite cannot be predicted from its reference, which is why this covers
    studies and nothing else.
    """
    from vivarium_workbench.lib.env_compat import get_env

    raw = (get_env(_SCALE_BUDGET_SUFFIX, "") or "").strip()
    try:
        budget = int(raw) if raw else _SCALE_BUDGET_DEFAULT
    except ValueError:
        budget = _SCALE_BUDGET_DEFAULT
    if budget <= 0:                      # explicitly disabled
        return None

    def _count(key: str) -> int:
        try:
            v = int((params or {}).get(key) or 1)
        except (TypeError, ValueError):
            return 1
        return v if v > 0 else 1

    declared = _count("n_seeds") * _count("n_generations")
    return (declared, budget) if declared > budget else None


def launch_into_study(ws_root, study, spec_id, params, n_steps, *, seed=None,
                      emitter=None, emit_paths=None, runtime=None, label=None,
                      dry_run=False, reran_from=None, skip_analyses=False,
                      declared_environment=None, environment_ref=None, environment=None):
    """Launch a run into a Study's ``runs.db`` from EXPLICIT replay inputs.

    Factored out of ``run_study_baseline`` (spec Part C) so a rerun can
    replay a run exactly: ``spec_id``/``params``/``n_steps``/``emitter``/
    ``emit_paths``/``runtime``/``seed`` are taken as-given (not re-derived
    from the study's current ``study.yaml``/``workspace.yaml``). Resolves the
    study's ``runs.db``, builds + stamps the run's full replay manifest
    (Part A — ``composite_runs.build_run_manifest``, threaded to
    ``save_metadata`` via ``composite_subprocess.run_composite_subprocess``'s
    ``manifest=`` param), then drives the launch + the full 7-stage post-run
    flush (``_launch_run_and_flush``). Returns ``(response_dict, status_code)``.

    ``seed`` (reproducible-rerun-spine Task 4) is the run's first-class
    replay seed. When omitted, it falls back to ``params["seed"]`` — the
    pre-Task-4 convention every existing caller (``run_study_baseline``)
    already relies on, since a study's baseline params commonly carry a
    ``seed`` key as a plain generator override. This keeps the fallback in
    one place rather than requiring every call site to pop it out of
    ``params`` explicitly; ``rerun.run_rerun`` overrides it explicitly with
    the ORIGINAL run's recorded manifest seed so a rerun's seed can never
    drift even if the current params shape changes.

    ``reran_from`` (Task 4) is the original run_id this launch reproduces,
    when set by ``rerun.run_rerun`` — threaded to ``_launch_run_and_flush``
    so the completion tail can call ``rerun.verify_reproduction``.

    ``skip_analyses`` (store data-flow refactor, Task 1) is threaded to
    ``_launch_run_and_flush`` → ``_run_post_run_flush``; ``run_study_baseline``
    passes it through from the request body (``env_worker._run_study`` sets it
    True so the parquet post-flush doesn't double-run the analyses it already
    invoked directly). Default False — every other caller unaffected.

    ``environment`` is the arm's run settings (``study_spec.arm_run_settings``):
    part of the run id (as a card run's are), recorded in the manifest's
    ``environment`` so a reproduction is launched with them, and set in the
    run's process (``composite_subprocess.local_run_env``).

    ``run_study_baseline`` resolves ``spec_id``/``params``/``n_steps``/
    ``emitter``/``emit_paths``/``runtime`` from ``study.yaml`` then delegates
    here; ``rerun.run_rerun`` (Part C) calls this directly with a stored
    manifest's inputs (including ``seed``/``reran_from``).
    """
    from vivarium_workbench.lib import composite_runs as cr

    study_dir = _resolve_study_dir(ws_root, study)
    db_file = str(study_dir / "runs.db")
    full_params = dict(params or {})
    if n_steps is not None:
        full_params["n_steps"] = n_steps
    label = label or "baseline"
    effective_seed = seed if seed is not None else full_params.get("seed")

    from vivarium_workbench.lib import backends

    try:
        target = backends.resolve_run_target(ws_root)
    except APIError:
        # The backend named for this workbench cannot be reached. A dry run starts nothing (a preview "stays
        # local-only", see run_study_baseline), so it still answers; any other run is refused.
        if not dry_run:
            raise
        target = "local"
    try:
        plan = run_core.invoke_run(ws_root, spec_id=spec_id, config=full_params,
                                   db_path=db_file, label=label, n_steps=n_steps,
                                   seed=effective_seed, target=target,
                                   **_settings_kw(environment))
    except run_core.RunTargetUnavailable as e:
        return {"error": str(e)}, 409
    # Remote-build guard (item 18: unified with composite_test_run's target
    # resolution via backends.resolve_run_target — a materialized session
    # build (.viv-build.json) OR a deployment-wide pin (VIVARIUM_WORKBENCH_
    # REMOTE_PINNED) now BOTH resolve to "deployment" here, matching the
    # Composites tab; previously only the .viv-build.json case was caught, so
    # a pinned deployment with no session build silently fell through to a
    # local subprocess — the confirmed item-18 bug). This 409 was previously
    # produced by invoke_run raising RunTargetUnavailable; SP-D2 made the
    # deployment target BUILT for the composite path, so invoke_run no longer
    # raises and callers reject explicitly. The legacy study-baseline path is
    # not yet converged onto remote_run (G1, Phase 4), so a deployment target
    # still refuses here rather than falling through to a local subprocess.
    # ``getattr`` guards a stubbed ``plan`` in tests that don't model
    # ``.target``.
    if getattr(plan, "target", None) == "deployment":
        return {"error": "Study baseline runs on a remote build are not available "
                         "on this path yet (SP-D/G1)."}, 409

    # §2A.8 workstream 8 step 2b — the declared-scale precheck.
    #
    # Reached only on a LOCAL target (a deployment one returned above), which is
    # exactly the gap: the deployment path is sized for scale, this one is a
    # subprocess on whichever host is serving. Until step 1 removed the
    # per-method transport pin, that pin was accidentally acting as a cost
    # policy; nothing has separated a 1x1 run from a 1000x10 one since.
    #
    # Uses the scale the study DECLARES rather than inferring cost: exact, free,
    # and it refuses up front instead of after forty minutes. Bare composites are
    # deliberately not covered — a @composite_generator is arbitrary Python and
    # `steps` bounds the loop, not the per-step cost (env-worker-routing.md §4).
    if not dry_run:
        too_big = _declared_scale_exceeds_budget(params)
        if too_big is not None:
            declared, budget = too_big
            return {
                "error": "declared run scale exceeds the local budget",
                "declared_simulations": declared,
                "budget": budget,
                "hint": "This is a local run — a subprocess on the machine serving "
                        "the workbench. Dispatch it instead: switch this session to "
                        "a materialized build (or set VIVARIUM_WORKBENCH_REMOTE_PINNED) "
                        "so the run resolves to the 'deployment' target and goes to "
                        f"Batch. Raise {_SCALE_BUDGET_ENV} to override.",
            }, 409

    # Workspace package name + defaults (best-effort — a workspace.yaml-less
    # caller, e.g. a hermetic test or an early rerun-replay context, must
    # never block the launch; pkg degrades to None).
    pkg = None
    ws_data: dict = {}
    try:
        ws_data = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8")) or {}
        pkg = ws_data.get("package_path") or ("pbg_" + ws_data.get("name", "").replace("-", "_"))
    except (OSError, yaml.YAMLError):
        pass

    manifest = cr.build_run_manifest(
        origin="study", study=study, spec_id=spec_id, params=full_params,
        n_steps=n_steps, emitter=emitter, emit_paths=emit_paths,
        runtime=runtime, pkg=pkg, ws_root=ws_root, seed=effective_seed,
        declared_environment=declared_environment,
        environment_ref=environment_ref,
    )
    if environment:
        # As the card's launch records them (composite_test_run_views): rerun.resolve_rerun_target replays them.
        manifest["environment"] = dict(environment)

    return _launch_run_and_flush(
        ws_root, study_dir, spec_id, params, n_steps,
        plan=plan, pkg=pkg, ws_data=ws_data, manifest=manifest,
        emitter=emitter, emit_paths=emit_paths, runtime=runtime,
        label=label, db_file=db_file, dry_run=dry_run,
        reran_from=reran_from, skip_analyses=skip_analyses,
        **_settings_kw(environment),
    )


def _canonical_runs(spec: dict) -> list:
    """The study's declared ``canonical_runs`` entries (dict entries only)."""
    cruns = spec.get("canonical_runs")
    if not isinstance(cruns, list):
        return []
    return [c for c in cruns if isinstance(c, dict) and c.get("script")]


def _default_canonical_entry(spec: dict):
    """The study's DEFAULT canonical-run entry, or ``None``.

    "Default" means an entry explicitly flagged ``default: true`` (an author's
    declaration that *this* is how the study is meant to run). A study that
    declares ``canonical_runs`` but flags none is NOT auto-routed — the caller
    must name one — so a workspace can stage bespoke runners without changing
    the behavior of "Run current spec".
    """
    for c in _canonical_runs(spec):
        if c.get("default") is True:
            return c
    return None


def _select_canonical_entry(spec: dict, body: dict):
    """Resolve which ``canonical_runs`` entry a request targets.

    Precedence: an explicit ``canonical_run`` name in the body, else the
    ``default: true`` entry, else — only when exactly one entry is declared —
    that sole entry. Returns ``(entry_or_None, error_or_None)`` where ``error``
    is a ``(dict, status)`` tuple ready to return.
    """
    entries = _canonical_runs(spec)
    if not entries:
        return None, ({"error": "study declares no canonical_runs script"}, 400)
    requested = (body.get("canonical_run") or "").strip() if body else ""
    if requested:
        entry = next((c for c in entries if c.get("name") == requested), None)
        if entry is None:
            return None, ({"error": f"canonical_run {requested!r} not found"}, 404)
        return entry, None
    entry = _default_canonical_entry(spec)
    if entry is not None:
        return entry, None
    if len(entries) == 1:
        return entries[0], None
    return None, ({"error": "study declares multiple canonical_runs but none is "
                   "default: true; pass canonical_run=<name> to choose one"}, 400)


def run_study_canonical(ws_root, body):
    """Run a Study's declared ``canonical_runs`` script. Returns (dict, status).

    Some studies are reproduced not by building their baseline composite through
    the generic composite-subprocess path, but by a bespoke runner the workspace
    ships (``canonical_runs: [{name, script, args, label, default}]``). The
    script builds the baseline, writes its own structure artifacts / charts, and
    persists the run store (e.g. spatio-flux's ``spatio_flux/runners/run_study.py``
    writes ``studies/<slug>/charts/*`` and ``studies/<slug>/runs.<id>.zarr`` — and
    NO ``runs.db``). The study's ``behavior_tests`` (``kind: artifacts_present``)
    grade those produced files, so the generic path — which can't reproduce them,
    and on an older framework can't even resolve the composite — is the wrong run.

    Body:
      study:         <name>  (or ``name`` / ``investigation``)
      canonical_run: <entry name>  (optional; default = the ``default: true``
                     entry, or the sole entry)
      dry_run:       <bool>  (optional; preview the command, run nothing)
      run_target:    ``"local"`` | ``"deployment"`` (optional; the target the
                     launching page showed, see ``_refuse_another_target``)

    A canonical script is a local program, so it runs only where the study's
    runs are local (``backends.resolve_run_target``): on a workbench whose runs
    go to a remote backend it is refused (409 ``canonical-runs-local``), never
    run on this machine in their place. ``run_study_baseline`` dispatches the
    baseline composite there instead. The baseline arm's run settings
    (``study_spec.arm_run_settings``) are set in the script's process.

    Security: the ``script`` is confined to the workspace with
    ``path_safety.resolve_inside`` (traversal / absolute paths / the control
    dirs are refused), run with no shell, and its ``args`` are passed as a list
    of plain scalars. It runs with ``cwd = ws_root`` on the workspace's OWN venv
    interpreter (``env_resolver.resolve_interpreter`` — the script imports the
    workspace's packages, not the workbench), so the workspace's provisioned
    dependencies are what execute it.
    """
    import subprocess

    from viva_core import path_safety, run_log, run_store
    from vivarium_workbench.lib import env_resolver as _env_resolver
    from viva_core.errors import APIError

    add_ws_to_sys_path(Path(ws_root))
    name = _study_name_from_body(body)
    if not name:
        return {"error": "missing study"}, 400
    if not body.get("dry_run"):
        # Before anything is written (a federated study's copy, below): a launch whose runs no longer go where its
        # page showed is refused, never run elsewhere.
        refused = _refuse_another_target(ws_root, body)
        if refused is not None:
            return refused
    _materialize_federated_study(ws_root, name)
    study_dir = _resolve_study_dir(ws_root, name)
    sf = study_spec.study_spec_file(study_dir)
    if not sf.is_file():
        return {"error": "study not found"}, 404

    spec = _projected_study_spec(_migrated_study_spec(sf))
    entry, err = _select_canonical_entry(spec, body)
    if err is not None:
        return err
    settings, err = _arm_settings(spec)
    if err is not None:
        return err
    if not body.get("dry_run"):
        from vivarium_workbench.lib import backends

        if backends.resolve_run_target(ws_root) == "deployment":
            return {"error": "a canonical run is a script that runs on this machine, and this study's runs go to "
                             "the remote backend: run the study's baseline instead, which is sent there as a "
                             "document", "reason": "canonical-runs-local", "run_target": "deployment"}, 409

    # Confine the script path to the workspace: reject ``..`` traversal, an
    # absolute path that escapes, or a path through .git/.pbg. The returned path
    # is the normalised one — the one we actually run.
    try:
        script_path = path_safety.resolve_inside(
            ws_root, entry.get("script"), what="canonical_runs script",
            suffixes=[".py"],
        )
    except APIError as e:
        return e.to_body(), e.status_code
    if not script_path.is_file():
        return {"error": f"canonical_runs script not found: {entry.get('script')!r}"}, 400

    args = [str(a) for a in (entry.get("args") or [])]
    entry_name = entry.get("name") or "canonical"
    label = entry.get("label") or entry_name
    slug = spec.get("name") or name
    run_id = f"{slug}-{entry_name}"

    runtime_cfg = (spec.get("runtime") or {}) if isinstance(spec.get("runtime"), dict) else {}
    timeout_s = int(runtime_cfg.get("subprocess_timeout_s") or 1800)

    py = _env_resolver.resolve_interpreter(ws_root)
    cmd = [py, str(script_path), *args]

    if body.get("dry_run"):
        return {
            "dry_run": True,
            "request": {
                "study": name, "canonical_run": entry_name, "run_id": run_id,
                "script": str(script_path.relative_to(Path(ws_root).resolve())
                              if str(script_path).startswith(str(Path(ws_root).resolve()))
                              else script_path),
                "args": args, "label": label, "interpreter": py,
                **({"environment": settings} if settings else {}),
            },
        }, 200

    started_at = time.time()
    # Record the launch in the append-only run registry (the JSONL index —
    # NOT a per-study runs.db, which would shadow the zarr store #1926 relies on
    # to surface a canonical run's series in tool_study_results).
    _study_slug, _inv_slug = _run_index_slugs_for_study(ws_root, study_dir)
    try:
        run_log.append_run_event(ws_root, {
            "run_id": run_id, "event": "started", "spec_id": entry.get("script"),
            "label": label, "started_at": started_at, "status": "running",
            "origin": "canonical", "study_slug": _study_slug,
            "investigation_slug": _inv_slug, "params": {"args": args},
        })
    except Exception as exc:  # noqa: BLE001 — a registry write must never block the run
        print(f"[run_log] canonical start-record failed: {exc}", file=sys.stderr)

    try:
        result = subprocess.run(
            cmd, cwd=str(ws_root), env=composite_subprocess.local_run_env(settings),
            capture_output=True, text=True, timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        _record_canonical_completion(ws_root, run_id, status="failed", store_path=None)
        return {"simulation_id": run_id, "error": "canonical run timed out"}, 504
    except (OSError, FileNotFoundError) as e:
        _record_canonical_completion(ws_root, run_id, status="failed", store_path=None)
        return {"simulation_id": run_id, "error": f"could not launch canonical runner: {e}"}, 502

    # Where the run emitted, if it followed the canonical ``runs.<id>.zarr``
    # convention (spatio-flux does). Best-effort; None when the script persists
    # elsewhere or not at all.
    store_candidate = run_store.zarr_store_path(study_dir, run_id)
    store_path = str(store_candidate) if store_candidate.exists() else None

    if result.returncode != 0:
        _record_canonical_completion(ws_root, run_id, status="failed", store_path=store_path)
        return {
            "simulation_id": run_id, "error": "canonical run failed",
            "returncode": result.returncode,
            "stdout_tail": (result.stdout or "")[-2000:],
            "stderr_tail": (result.stderr or "")[-2000:],
        }, 502

    _record_canonical_completion(ws_root, run_id, status="completed", store_path=store_path)

    response = {
        "simulation_id": run_id, "canonical": True, "label": label,
        "script": entry.get("script"), "args": args,
        "store_path": store_path,
    }
    # Post-run flush, scoped to the grading-relevant stages. The canonical script
    # already renders its own figures and runs its own analysis flush, so we do
    # NOT re-render viz or re-run spec.analyses[] here — we only (best-effort)
    # record outcomes + report cards so the study's behavior tests grade against
    # the just-produced artifacts, exactly as a baseline run would. Each stage is
    # independently guarded so a grading hiccup never fails a successful run.
    _canonical_post_run_flush(ws_root, study_dir, run_id, response)
    return response, 200


def _run_index_slugs_for_study(ws_root, study_dir) -> "tuple[str | None, str | None]":
    """``(study_slug, investigation_slug)`` for a study dir, for tagging the run
    registry event (mirrors ``composite_subprocess.run_index_slugs_from_db_path``,
    which keys off a ``runs.db`` path a canonical run doesn't have)."""
    from vivarium_workbench.lib import composite_subprocess
    return composite_subprocess.run_index_slugs_from_db_path(str(Path(study_dir) / "runs.db"))


def _record_canonical_completion(ws_root, run_id, *, status, store_path):
    """Append the terminal run-registry event for a canonical run (best-effort)."""
    from viva_core import run_log
    ev = {"run_id": run_id, "event": "completed" if status == "completed" else "failed",
          "completed_at": time.time(), "status": status}
    if store_path:
        ev["store_path"] = store_path
    try:
        run_log.append_run_event(ws_root, ev)
    except Exception as exc:  # noqa: BLE001
        print(f"[run_log] canonical completion-record failed: {exc}", file=sys.stderr)


def _canonical_post_run_flush(ws_root, study_dir, run_id, response):
    """Grading-relevant post-run stages for a canonical run (each best-effort).

    Deliberately a SUBSET of ``_run_post_run_flush``: a canonical script owns its
    own viz + analysis flush, so this only records outcomes + report cards (and
    rolls up to the parent investigation) so the study's ``behavior_tests`` grade
    against the produced artifacts."""
    try:
        from discovery_engine.study import outcomes as study_outcomes
        study_outcomes.sync(study_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"[study_outcomes] canonical sync failed: {exc}", file=sys.stderr)
    try:
        from vivarium_workbench.lib import auto_evaluate
        summary = auto_evaluate.evaluate_on_run_completion(study_dir, run_id, ws_root=ws_root)
        response["evaluation"] = summary
    except Exception as exc:  # noqa: BLE001
        print(f"[auto_evaluate] canonical eval failed: {exc}", file=sys.stderr)
    try:
        from vivarium_workbench.lib import conclusion_card
        conclusion_card.write_conclusion_card(study_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"[conclusion_card] canonical write failed: {exc}", file=sys.stderr)
    try:
        from vivarium_workbench.lib import behavior_test_card
        behavior_test_card.write_behavior_test_card(study_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"[behavior_test_card] canonical write failed: {exc}", file=sys.stderr)
    try:
        lifecycle_mutations._sync_parent_investigation(ws_root, study_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"[investigation] canonical rollup failed: {exc}", file=sys.stderr)


def run_study_baseline(ws_root, body):
    """Run a Study's baseline composite. Returns (response_dict, status_code).

    Body:
      study:     <name>  (or `name`/`investigation`)
      composite: <baseline-entry name>  (optional; default = baseline[0].name)
      steps:     <int>   (optional; overrides params.n_steps; default 5)
      skip_analyses: <bool>  (optional, default False; store data-flow
                 refactor Task 1) — popped off ``body`` before the launch
                 params are built (so it never leaks into ``generator_overrides``
                 or the run manifest). Set True by ``env_worker._run_study``,
                 which invokes the study's ``analyses:`` directly with real
                 run context and folds their output into its own reply — so
                 the post-run parquet flush must not double-run them.
                 Forwarded to ``launch_into_study``. Every other caller (HTTP
                 routes, CLI, rerun) omits it and gets the unchanged behavior.

    Resolves the baseline entry's spec_id/params/emitter/emit_paths/runtime
    from ``study.yaml`` (+ request-body overrides), then delegates the actual
    launch + full post-run flush to ``launch_into_study`` (spec Part C),
    which takes those as explicit replay inputs and stamps them into the
    run's manifest.
    """

    # Make the workspace's own package (e.g. pbg_<project>) importable when this
    # runs from the CLI (`vwb run study`), which — unlike `serve` and the viva-local
    # connector — does not prepend the workspace root to sys.path. Without it a
    # local-init starter fails with "No module named pbg_smoke". Idempotent.
    add_ws_to_sys_path(Path(ws_root))
    skip_analyses = bool(body.get("skip_analyses"))
    name = _study_name_from_body(body)
    if not name:
        return {"error": "missing study"}, 400
    # A read-only federated study (from an installed module / external/<repo>/) is
    # copied into the host workspace so the run can write its outputs there.
    if not body.get("dry_run"):
        # Before anything is written (a federated study's copy, below): a launch whose runs no longer go where its
        # page showed is refused, never run elsewhere.
        refused = _refuse_another_target(ws_root, body)
        if refused is not None:
            return refused
    _materialize_federated_study(ws_root, name)
    # Resolve study dir from ws_root so _for_test callers don't need WORKSPACE patched.
    study_dir = _resolve_study_dir(ws_root, name)
    sf = study_spec.study_spec_file(study_dir)
    if not sf.is_file():
        return {"error": "study not found"}, 404

    spec = _migrated_study_spec(sf)
    # A declared per-condition environment pin (dual-engine W1) must be read
    # from the RAW v4 spec BEFORE the legacy projection below — the projection
    # synthesises legacy fields and is not guaranteed to carry `conditions`
    # extras. A malformed declaration is a loud 400, never silently dropped
    # (the user believes their run is pinned to it).
    try:
        declared_env = study_spec.condition_environment(spec, "baseline")
    except ValueError as e:
        return {"error": str(e)}, 400
    # The NAMED environment this condition declares (environments.yaml), read
    # from the RAW v4 spec for the same reason as the dual-engine pin above.
    # A malformed declaration is a loud 400, never silently dropped.
    try:
        env_ref = study_spec.condition_environment_ref(spec, "baseline")
    except ValueError as e:
        return {"error": str(e)}, 400
    spec = _projected_study_spec(spec)

    # Canonical-runs routing: a study can declare a bespoke runner as its DEFAULT
    # run (``canonical_runs: [{..., default: true}]``). That script is the author's
    # intended reproduction — it builds the baseline, writes its own artifacts /
    # charts / run store, and is what the study's ``artifacts_present`` behavior
    # tests grade. Prefer it over the generic composite-subprocess path, which
    # can't reproduce those files (and, on an older framework, can't even resolve
    # the composite — the confirmed spatio-flux 400). Opt out to the generic path
    # with ``prefer_baseline`` or an explicit ``composite=`` selection. Placed
    # before the baseline-empty / emit-path resolution so a canonical study never
    # touches the generic path's registry/emit-path machinery.
    #
    # A canonical script runs on this machine, so it is the default only where
    # the study's runs are local. Where they go to a remote backend, the baseline
    # composite is dispatched there as a document instead (never the script run
    # locally in its place), and a study with no baseline composite is refused.
    dry_run = bool(body.get("dry_run"))
    canonical_skipped = None
    if (not body.get("prefer_baseline")
            and not (body.get("composite") or "").strip()
            and _default_canonical_entry(spec) is not None):
        from vivarium_workbench.lib import backends

        if dry_run or backends.resolve_run_target(ws_root) == "local":
            return run_study_canonical(ws_root, body)
        canonical_skipped = _default_canonical_entry(spec).get("name") or "canonical"
        if not (spec.get("baseline") or []):
            return {"error": f"this study's default run is the canonical script {canonical_skipped!r}, which runs "
                             "on this machine, and its runs go to the remote backend; it declares no baseline "
                             "composite to send there instead",
                    "reason": "canonical-runs-local", "run_target": "deployment"}, 409

    baseline = spec.get("baseline") or []
    if not isinstance(baseline, list) or not baseline:
        return {"error": "study has no baseline composites"}, 400

    requested = (body.get("composite") or "").strip()
    if requested:
        entry = next((b for b in baseline if isinstance(b, dict) and b.get("name") == requested),
                     None)
        if entry is None:
            return {"error": f"baseline composite {requested!r} not found"}, 404
    else:
        entry = baseline[0]
    spec_id = entry.get("composite")
    if not spec_id and entry.get("step"):
        # baseline.step: run a bare registered Step as the baseline (no wrapper
        # composite). Encoded as `step:<address>`; resolve_study_baseline_state
        # wraps it into an equivalent state on the fly.
        from vivarium_workbench.lib.step_baseline import STEP_PREFIX
        spec_id = STEP_PREFIX + str(entry["step"])
    if not spec_id:
        return {"error": f"baseline entry {entry.get('name')!r} has no composite or step"}, 400

    settings, err = _arm_settings(spec, baseline=entry.get("name"))
    if err is not None:
        return err
    params = dict(entry.get("params") or {})
    params_n_steps = params.pop("n_steps", None)
    generator_overrides = params

    # I1: overlay request-body overrides on top of baseline params so the
    # form config (Configure & Run widget) is honored end-to-end.
    generator_overrides.update(body.get("overrides") or {})
    # Also honor body steps for the run_id and full_params.
    if body.get("steps"):
        params_n_steps = int(body["steps"])

    # v2ecoli friction #6: subprocess timeout from study yaml so a 3600-step
    # baseline isn't killed by the 120s default. Per-study override.
    runtime_cfg = (spec.get("runtime") or {}) if isinstance(spec.get("runtime"), dict) else {}
    timeout_s = int(runtime_cfg.get("subprocess_timeout_s") or 1800)
    # v2ecoli friction #14: derive emit_paths from spec observables so the
    # injected emitter captures real biology, not just ticks. When the study
    # declares no observable-driven paths, fall back to the baseline composite's
    # own ``emitters:`` declaration — so a composite that says what it emits
    # (positions, counts, …) is honored without the study restating it.
    emit_paths = _study_emit_paths(study_dir, spec)
    # Per-study overrides — all win over workspace defaults. Emitter precedence:
    # study runtime.emitter/default_emitter > investigation runtime.default_emitter > workspace.
    study_emitter = _study_runtime_emitter(runtime_cfg) or study_run_state.investigation_emitter_for_study(ws_root, spec.get("name"))
    study_max_generations = runtime_cfg.get("max_generations")
    study_single_daughters = runtime_cfg.get("single_daughters")
    runtime_block = {
        "subprocess_timeout_s": timeout_s,
        "max_generations": study_max_generations,
        "single_daughters": study_single_daughters,
        "emitter": study_emitter,
    }

    # A backend the operator NAMED (serve --backend-base-url) that runs documents (POST
    # /viva/v1/composites, or compose-api's POST /simulation/run): ANY baseline composite runs there, keyed by the workspace's
    # composite (no simulator id exists to pin, and none is needed).
    if not dry_run and _named_backend_runs_documents(ws_root):
        from vivarium_workbench.lib import backends
        from vivarium_workbench.lib.remote_run_views import remote_run_submit

        chosen = backends.select(ws_root)
        refused = _settings_unsupported(settings, chosen)
        if refused is not None:
            return refused
        return _noting_canonical_skipped(remote_run_submit(ws_root, _with_settings({
            "study": name, "composite": spec_id,
            "params": generator_overrides, "n_steps": params_n_steps,
        }, settings, chosen)), canonical_skipped, spec_id)

    # item 83: on a backend that runs this workspace as one of its own builds (a session build or the deployment's
    # pin), delegate to that backend's study run (``builds.run_study``: SMS's real POST /api/v1/simulations, the same
    # path "Run current spec" already uses when a session is pinned) instead of the unconditional 409
    # launch_into_study raises below. Scoped narrowly to the case that mechanism actually supports: the study's
    # DEFAULT baseline entry (entry is baseline[0], no explicit ?composite= override) and a real (non-dry-run)
    # dispatch. A build has no way to select a specific composite -- it runs whatever the build contains -- so a
    # non-default `requested` composite still falls through to launch_into_study's existing, accurate 409 rather
    # than risk silently running the wrong composite. dry_run also falls through unchanged (preview stays
    # local-only; no real dispatch to preview against).
    if not dry_run and entry is baseline[0] and not requested:
        from vivarium_workbench.lib import backends

        chosen = backends.active(ws_root)
        if chosen is not None and chosen.builds is not None:
            refused = _settings_unsupported(settings, chosen)
            if refused is not None:
                return refused
            return _noting_canonical_skipped(
                chosen.builds.run_study(ws_root, study=name, params=generator_overrides, request=body),
                canonical_skipped, spec_id)

    return launch_into_study(
        ws_root, name, spec_id, generator_overrides, params_n_steps,
        emitter=study_emitter, emit_paths=emit_paths, runtime=runtime_block,
        label=entry.get("name") or "baseline",
        dry_run=dry_run,
        skip_analyses=skip_analyses,
        declared_environment=declared_env,
        environment_ref=env_ref,
        **_settings_kw(settings),
    )


def run_study_variant(ws_root, body):
    """Run a Study variant (baseline + param overrides). Returns (response_dict, status_code).

    Body:
      study:   <name>
      variant: <variant name>
      skip_analyses: <bool>  (optional, default False; see run_study_baseline)
    Resolves the variant's `base_composite` against the study's `baseline[]`,
    layers `parameter_overrides` on top of that entry's `params`, and runs.

    SP2a: a variant declaring `kind: sweep` / `kind: seeds` is an ENSEMBLE — it
    is DELEGATED to v2ecoli-workflow (which packs every grid point into ONE
    parquet hive store), not executed as N independent dashboard subprocesses.
    """
    from vivarium_workbench.lib import composite_runs as cr
    from viva_core.ensemble_config import (
        build_workflow_config, delegation_available, is_delegatable_sweep,
    )

    add_ws_to_sys_path(Path(ws_root))  # CLI path needs the workspace package importable (see run_study_baseline)
    name = _study_name_from_body(body)
    variant_name = (body.get("variant") or "").strip()
    skip_analyses = bool(body.get("skip_analyses"))
    if not name or not variant_name:
        return {"error": "missing study or variant"}, 400
    # A read-only federated study is copied into the host workspace so the run
    # can write its outputs there (see run_study_baseline).
    if not body.get("dry_run"):
        # Before anything is written (a federated study's copy, below): a launch whose runs no longer go where its
        # page showed is refused, never run elsewhere.
        refused = _refuse_another_target(ws_root, body)
        if refused is not None:
            return refused
    _materialize_federated_study(ws_root, name)
    # Resolve study dir from ws_root (honors layout:; supports standalone tests
    # without monkeypatching WORKSPACE).
    study_dir = _resolve_study_dir(ws_root, name)
    sf = study_spec.study_spec_file(study_dir)
    if not sf.is_file():
        return {"error": "study not found"}, 404

    spec = yaml.safe_load(sf.read_text(encoding="utf-8")) or {}
    # Auto-migrate legacy v2-shape specs to v3 list shape (see run-baseline).
    from viva_core.spec_migration import migrate_v2_to_v3
    spec = migrate_v2_to_v3(spec)
    # v4-redesign projection: synthesises legacy fields (baseline list,
    # variants list, behavior_tests, simulation_set) from a v4 conditions
    # block. Idempotent on v3 (no-op when conditions is absent).
    if spec.get("schema_version") == 4 and isinstance(spec.get("conditions"), dict):
        from vivarium_workbench.lib.investigations import _project_v4_redesign_to_legacy_view
        spec = _project_v4_redesign_to_legacy_view(spec)
    baseline = spec.get("baseline") or []
    if not isinstance(baseline, list) or not baseline:
        return {"error": "study has no baseline composites"}, 400

    variant = next((v for v in (spec.get("variants") or [])
                    if isinstance(v, dict) and v.get("name") == variant_name), None)
    if variant is None:
        return {"error": f"variant {variant_name!r} not found"}, 404

    # Variant resolution: a variant may either
    #   (a) point at its own ``composite`` directly (v4 redesign — a
    #       variant can use a different generator than the baseline), or
    #   (b) reference a baseline entry by name via ``base_composite``,
    #       inheriting its composite + params (legacy v3 shape).
    # Direct composite wins when present.
    # Run settings (study_spec.arm_run_settings) follow the params: a variant on
    # a baseline entry inherits that entry's settings under its own, a variant
    # with its own composite has only its own.
    direct_composite = (variant.get("composite") or "").strip()
    inherited: dict = {}
    if direct_composite:
        spec_id = direct_composite
        params: dict = {}  # no baseline params inheritance — variant is standalone
    else:
        base_name = (variant.get("base_composite") or "").strip()
        if base_name:
            entry = next((b for b in baseline
                          if isinstance(b, dict) and b.get("name") == base_name), None)
            if entry is None:
                return {"error": f"variant base_composite {base_name!r} not in baseline"}, 404
        else:
            entry = baseline[0]
        spec_id = entry.get("composite")
        if not spec_id and entry.get("step"):
            from vivarium_workbench.lib.step_baseline import STEP_PREFIX
            spec_id = STEP_PREFIX + str(entry["step"])
        if not spec_id:
            return {"error": f"baseline entry {entry.get('name')!r} has no composite or step"}, 400
        params = dict(entry.get("params") or {})
        inherited, err = _arm_settings(spec, baseline=entry.get("name"))
        if err is not None:
            return err
    own, err = _arm_settings(spec, variant=variant_name)
    if err is not None:
        return err
    settings = {**inherited, **own}

    overrides = variant.get("parameter_overrides") or variant.get("params") or {}
    params.update(overrides)

    params_n_steps = params.pop("n_steps", None)
    generator_overrides = params

    ws_data = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8"))
    pkg = ws_data.get("package_path") or ("pbg_" + ws_data.get("name", "").replace("-", "_"))
    # Same workspace-level default as the baseline path — see comment there.
    _runtime = (ws_data.get("runtime") or {}) if isinstance(ws_data, dict) else {}
    ws_default_n_steps = _runtime.get("default_n_steps")
    steps = int(body.get("steps") or params_n_steps or ws_default_n_steps
                or _composite_default_n_steps(ws_root, spec_id) or 5)

    # Hoisted dry-run guard: fires before the if/else branch split and before any
    # invoke_run / workflow call so there are zero side effects (no DB write, no
    # subprocess, no out/ directory).  generate_run_id is a pure function — it
    # only hashes (spec_id, params); it does NOT touch runs.db.
    if body.get("dry_run"):
        full_params = dict(generator_overrides)
        if params_n_steps is not None:
            full_params["n_steps"] = params_n_steps
        run_id = cr.generate_run_id(spec_id, full_params)
        return {
            "dry_run": True,
            "request": {
                "spec_id": spec_id,
                "overrides": generator_overrides,
                "steps": steps,
                "run_id": run_id,
                "db_file": str(study_dir / "runs.db"),
                **({"environment": settings} if settings else {}),
            },
        }, 200

    kind = variant.get("kind")
    if kind in ("sweep", "seeds"):
        # Review FIX 1: branch on the variant being an ENSEMBLE first. A
        # `kind: sweep`/`kind: seeds` variant is NEVER silently single-run as a
        # baseline — if it is not delegatable (bare-key sweep, missing/zero
        # n_seeds) it must error CLEARLY rather than ignore the declared sweep.
        if not is_delegatable_sweep(variant):
            if kind == "seeds":
                return ({"error": "kind: seeds requires n_seeds >= 1"}, 422)
            # kind == "sweep" — empty or bare-key (non-"<proc>.<key>") targets.
            sweep_over = variant.get("sweep_over") or {}
            if not sweep_over:
                return ({"error": "kind: sweep requires a non-empty sweep_over "
                         "of '<process>.<key>' targets"}, 422)
            bad = [k for k in sweep_over if "." not in str(k)]
            return ({"error": "sweep targets must be '<process>.<key>' "
                     f"(got bare keys: {bad})"}, 422)
        # SP2a delegation: hand the whole ensemble to v2ecoli-workflow once. It
        # packs all sweep/seed points into ONE parquet hive store under
        # out/<run_id>/, which the post-run sync records as a single run. We do
        # NOT resolve/build the composite here (no _resolve_study_baseline_state)
        # — the workflow engine builds every branch itself.
        if not delegation_available(ws_root):
            return ({"error": "ensemble sweep/seeds runs require a v2ecoli "
                     "workspace (v2ecoli-workflow) with `<proc>.<key>` sweep "
                     "targets; this workspace cannot delegate"}, 422)
        full_params = dict(generator_overrides)
        if params_n_steps is not None:
            full_params["n_steps"] = params_n_steps
        from vivarium_workbench.lib import backends

        try:
            plan = run_core.invoke_run(ws_root, spec_id=spec_id, config=full_params,
                                       db_path=study_dir / "runs.db", label=variant_name,
                                       n_steps=params_n_steps,
                                       target=backends.resolve_run_target(ws_root),
                                       **_settings_kw(settings))
        except run_core.RunTargetUnavailable as e:
            return {"error": str(e)}, 409
        # Remote-build guard — same as the baseline path above (SP-D2/G1, item
        # 18): a remote-build workspace OR a deployment-wide pin must not fall
        # through to a local subprocess.
        if plan.target == "deployment":
            return {"error": "Study variant runs on a remote build are not available "
                             "on this path yet (SP-D/G1)."}, 409
        run_id = plan.run_id
        runtime_cfg = (spec.get("runtime") or {}) if isinstance(spec.get("runtime"), dict) else {}
        timeout_s = int(runtime_cfg.get("subprocess_timeout_s") or 1800)
        out_dir = study_dir / "out" / run_id
        out_dir.mkdir(parents=True, exist_ok=True)
        # experiment_id == run_id so the packed store + the recorded run align.
        cfg = build_workflow_config(variant, run_id, str(out_dir))
        cfg_path = out_dir / "config.json"
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        # An ensemble run had NO runs.db row, and nothing anywhere wrote one.
        # The single-run path below gets its row from run_composite_subprocess;
        # this path hands the whole sweep to v2ecoli-workflow, which knows
        # nothing about runs.db. So study_outcomes.sync in the tail — which
        # merges runs.db INTO study.yaml runs[] — had nothing to merge, and a
        # completed `kind: seeds`/`kind: sweep` variant returned 200 while
        # leaving no record of itself anywhere a user looks: absent from runs[],
        # invisible in the Runs tab, and run_params.write_run_params failing
        # with "no run named <id> in runs[] (found: [])".
        #
        # Recorded through cr, the workbench's own runs_meta seam, rather than
        # viva_superpowers.backfill_runs.backfill_study_runs — which
        # test_ensemble_records_one_run's docstring names as the intended step,
        # but which is dead code (referenced nowhere in this repo) and would
        # widen the declared plugin-import surface that
        # test_plugin_import_allowlist locks down. cr is also strictly better
        # here: save_metadata carries the source provenance (manifest ->
        # code_version) that backfill's bare INSERT does not, and records at
        # the real start/finish rather than inferring both from file mtimes.
        try:
            conn = cr.connect(study_dir / "runs.db")
            try:
                cr.save_metadata(conn, spec_id=spec_id, run_id=run_id,
                                 params=full_params, label=variant_name,
                                 started_at=time.time(), n_steps=params_n_steps or 0,
                                 workspace=ws_root, study_slug=spec.get("name"),
                                 environment=settings or None)
            finally:
                conn.close()
        except Exception as exc:  # never block a real run on a bookkeeping row
            print(f"[runs_meta] ensemble pre-record failed: {exc}", file=sys.stderr)
        response, code = composite_subprocess.invoke_v2ecoli_workflow(
            str(cfg_path), out_dir, ws_root, timeout_s, **_settings_kw(settings))
        # emitter_path is the packed store v2ecoli-workflow just wrote; recording
        # it is what makes study_outcomes fold this into ONE ensemble runs[]
        # entry whose emitter.store points at out/<run_id>.
        try:
            conn = cr.connect(study_dir / "runs.db")
            try:
                cr.complete_metadata(
                    conn, run_id=run_id, n_steps=params_n_steps or 0,
                    status="completed" if code == 200 else "failed",
                    workspace=ws_root, emitter_path=f"out/{run_id}")
            finally:
                conn.close()
        except Exception as exc:  # never fail a successful run on a record error
            print(f"[runs_meta] ensemble completion record failed: {exc}", file=sys.stderr)
    else:
        full_params = dict(generator_overrides)
        if params_n_steps is not None:
            full_params["n_steps"] = params_n_steps

        db_file = str(study_dir / "runs.db")
        from vivarium_workbench.lib import backends

        try:
            plan = run_core.invoke_run(ws_root, spec_id=spec_id, config=full_params,
                                       db_path=db_file, label=variant_name, n_steps=params_n_steps,
                                       target=backends.resolve_run_target(ws_root),
                                       **_settings_kw(settings))
        except run_core.RunTargetUnavailable as e:
            return {"error": str(e)}, 409
        # Remote-build guard — same as the baseline path above (SP-D2/G1, item 18).
        if plan.target == "deployment":
            if _named_backend_runs_documents(ws_root):
                from vivarium_workbench.lib.remote_run_views import remote_run_submit

                chosen = backends.select(ws_root)
                refused = _settings_unsupported(settings, chosen)
                if refused is not None:
                    return refused
                return remote_run_submit(ws_root, _with_settings({
                    "study": name, "composite": spec_id,
                    "params": generator_overrides, "n_steps": params_n_steps,
                }, settings, chosen))
            return {"error": "Study variant runs on a remote build are not available "
                             "on this path yet (SP-D/G1)."}, 409
        run_id = plan.run_id

        state, err = study_run_state.resolve_study_baseline_state(ws_root, pkg, spec_id, generator_overrides)
        if err is not None:
            return err, 400
        # v2ecoli friction #6: per-study subprocess timeout.
        runtime_cfg = (spec.get("runtime") or {}) if isinstance(spec.get("runtime"), dict) else {}
        timeout_s = int(runtime_cfg.get("subprocess_timeout_s") or 1800)
        # v2ecoli friction #14: thread observables to the subprocess (same as
        # baseline path) so variant runs also capture biology in history.state.
        emit_paths = cr.collect_emit_paths_from_spec(spec)
        # Per-study overrides — see baseline path for rationale. Emitter precedence:
        # study runtime.emitter/default_emitter > investigation runtime.default_emitter > workspace.
        study_emitter = _study_runtime_emitter(runtime_cfg) or study_run_state.investigation_emitter_for_study(ws_root, spec.get("name"))
        study_max_generations = runtime_cfg.get("max_generations")
        study_single_daughters = runtime_cfg.get("single_daughters")
        response, code = composite_subprocess.run_composite_subprocess(
            ws_root,
            pkg=pkg, state=state, steps=steps, db_file=db_file,
            run_id=run_id, spec_id=spec_id, label=variant_name,
            sim_name=variant_name, overrides=generator_overrides,
            timeout=timeout_s, emit_paths=emit_paths,
            study_emitter=study_emitter,
            study_max_generations=study_max_generations,
            study_single_daughters=study_single_daughters,
            **_settings_kw(settings),
        )
    # F2: no _append_study_run — the runs_meta row is the canonical record;
    # see the matching note in run-baseline above.
    if code == 200:
        # Same canonical-viz + post-run-scripts dispatch as the baseline path
        # so variants also refresh chromosome viz etc. Kept inline (not
        # delegated to _run_post_run_flush) — test_sp1_investigation_hook's
        # structural grep counts _sync_parent_investigation( call sites, and
        # run_study_variant's launch mechanics (ensemble vs single-run branch)
        # don't map onto launch_into_study's shape, so this tail stays its own
        # verbatim copy rather than forcing a shared-helper consolidation.
        viz_files, viz_errors = study_run_post.render_study_visualizations(
            ws_root, study_dir, spec, spec_id,
        )
        if viz_files:
            response.setdefault("viz_files", []).extend(viz_files)
        if viz_errors:
            response.setdefault("viz_errors", []).extend(viz_errors)
        script_files, script_errors = study_run_post.run_post_run_scripts(spec, ws_root)
        if script_files:
            response.setdefault("post_run_script_files", []).extend(script_files)
        if script_errors:
            response.setdefault("post_run_script_errors", []).extend(script_errors)
        # Post-run analysis hook: mirrors baseline path — run spec.analyses[] steps.
        # Skipped when the caller (env_worker._run_study) is handling analyses
        # itself, directly — see _run_post_run_flush's skip_analyses docstring.
        if not skip_analyses:
            analysis_files, analysis_errors = study_run_post.run_study_analyses(
                study_dir, spec, run_id, ws_root)
            if analysis_files:
                response.setdefault("analysis_files", []).extend(analysis_files)
            if analysis_errors:
                response.setdefault("analysis_errors", []).extend(analysis_errors)
        try:
            from discovery_engine.study import outcomes as study_outcomes
            study_outcomes.sync(study_dir)  # record runs + compute outcomes
        except Exception as exc:  # never fail a successful run on a record error
            print(f"[study_outcomes] sync failed: {exc}", file=sys.stderr)
        # Default "conclusion" report card — mirrors the baseline-path wiring
        # above (see _run_post_run_flush). Runs AFTER study_outcomes.sync.
        try:
            from vivarium_workbench.lib import conclusion_card
            conclusion_card.write_conclusion_card(study_dir)
        except Exception as exc:  # never fail a successful run on a report-card error
            print(f"[conclusion_card] write failed: {exc}", file=sys.stderr)
        # Feedback-friction: capture this run's effective parameters onto
        # runs[].provenance.params (guarded; no-op on older viva_superpowers).
        # Runs AFTER study_outcomes.sync so the runs[] entry exists to attach to.
        try:
            from viva_superpowers import run_params
            captured = run_params.capture_run_params(
                full_params, overrides=generator_overrides)
            run_params.write_run_params(
                study_dir, run_id, captured, source="dashboard-runner")
        except Exception as exc:
            print(f"[run_params] capture failed: {exc}", file=sys.stderr)
        # Feedback-friction: auto-evaluate the study's behavior tests against the
        # just-completed run so per-study test pills stop showing pending
        # (guarded; SAFE DEFAULT — never stamps canonical).
        try:
            from vivarium_workbench.lib import auto_evaluate
            auto_evaluate.evaluate_on_run_completion(study_dir, run_id, ws_root=ws_root)
        except Exception as exc:  # never fail a successful run on an eval error
            print(f"[auto_evaluate] failed: {exc}", file=sys.stderr)
        lifecycle_mutations._sync_parent_investigation(ws_root, study_dir)  # SP1: roll up to investigation
    return response, code
