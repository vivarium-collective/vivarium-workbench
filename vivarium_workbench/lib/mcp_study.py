"""Study / investigation / discovery tool bodies for the local ``viva-local`` MCP.

Same shape as :mod:`vivarium_workbench.lib.mcp_server`: plain ``tool_*(ws_root, …)``
functions over the workspace **files**, no HTTP server — the FastAPI dashboard is
not involved. Kept in its own module so the run-loop tools and these science tools
stay separately testable; ``mcp_server`` imports and wires them onto FastMCP.

**Display contract.** These return *structured data* — verdicts, key_metrics,
graded tests, numeric run series, closure/frontier readouts — so the MCP host
(Claude Science) composes its own visualization and summary. They deliberately do
not render report HTML.

**Discovery seam.** The discovery engine's one non-deterministic step is a
generation callout. Rather than shell to ``$VIVA_FILLER_CMD``, this exposes it
turn-by-turn: :func:`tool_discovery_next` emits typed ``GenerationRequest``s, the
host (Claude) fills one, and :func:`tool_discovery_apply` applies it through the
engine's honesty gates (which reject fabricated numbers and protect measured
fields). The engine state is plain files in the workspace, so it is "tracked"
across calls with no server.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


# --------------------------------------------------------------------------- #
# workspace-path helpers (layout-aware, best-effort, never raise)
# --------------------------------------------------------------------------- #
def _ws_name(ws_root: Path) -> str:
    try:
        import yaml

        data = yaml.safe_load((Path(ws_root) / "workspace.yaml").read_text(encoding="utf-8")) or {}
        return str(data.get("name") or Path(ws_root).name)
    except Exception:  # noqa: BLE001
        return Path(ws_root).name


def _layout_dir(ws_root: Path, key: str, default: str) -> Path:
    """Resolve a workspace subdir (``studies``/``investigations``) honoring an
    optional ``layout:`` remap in workspace.yaml; falls back to ``default``."""
    try:
        from viva_core.workspace_paths import WorkspacePaths

        wp = WorkspacePaths.load(ws_root)
        for attr in (key, f"{key}_dir", default):
            d = getattr(wp, attr, None)
            if d:
                return Path(d)
    except Exception:  # noqa: BLE001
        pass
    return Path(ws_root) / default


def _studies_dir(ws_root: Path) -> Path:
    return _layout_dir(ws_root, "studies", "studies")


def _resolve_study_dir(ws_root: Path, slug: str) -> "Path | None":
    """The study's directory, **nested-aware**: resolves ``studies/<slug>`` AND
    ``investigations/*/studies/<slug>`` via ``WorkspacePaths.study_dir`` (the same
    resolver the dashboard + pipeline use). Falls back to the top-level path when
    viva_core is unavailable. ``None`` when the slug resolves to nothing — so a
    workspace that nests all its studies under investigations (every member study
    only reachable through its investigation) is no longer invisible to the study
    tools, which previously looked only at the top-level ``studies/`` dir."""
    try:
        from viva_core.workspace_paths import WorkspacePaths

        return WorkspacePaths.load(ws_root).study_dir(slug, must_exist=True)
    except Exception:  # noqa: BLE001 — unknown slug / older viva_core: fall back
        d = _studies_dir(ws_root) / slug
        return d if d.is_dir() else None


def _study_runs_db(ws_root: Path, slug: str) -> Path:
    d = _resolve_study_dir(ws_root, slug)
    return (d / "runs.db") if d is not None else (_studies_dir(ws_root) / slug / "runs.db")


def _study_run_store(ws_root: Path, slug: str) -> "Path | None":
    """The study's run store, or ``None`` when it has no recorded run.

    Prefers the SQLite ``runs.db`` (the dashboard's canonical artifact); when
    that is absent, falls back to the newest XArray/zarr store (e.g. spatio-flux
    writes ``runs.<id>.zarr`` and NO ``runs.db``). ``explorer_data`` already
    reads both kinds — the only gap was discovery, so a zarr-only study reported
    ``has_runs: false`` and returned no series.
    """
    study_dir = _resolve_study_dir(ws_root, slug)
    if study_dir is None:
        return None
    db = study_dir / "runs.db"
    if db.is_file():
        return db
    try:
        zarrs = [z for z in study_dir.glob("*.zarr") if z.exists()]
    except OSError:
        zarrs = []
    if zarrs:
        return max(zarrs, key=lambda p: p.stat().st_mtime)
    return None


def _observable_pairs(obs: "dict | None", limit: int) -> list[tuple[str, "int | None"]]:
    """Flatten ``explorer_data.list_observables`` into ordered ``(path, index)``
    pairs, de-duplicated and capped at ``limit``.

    ``list_observables`` returns ``{"categories": {<cat>: [{path, index, ...}]}}``
    for every backend (sqlite / zarr / parquet). The older/legacy flat shapes
    (``paths`` / ``observables`` / ``series``) are still accepted so a caller
    that hands this function one of those keeps working.
    """
    out: list[tuple[str, int | None]] = []
    seen: set[tuple[str, int | None]] = set()

    def _add(path: object, index: object) -> None:
        if not isinstance(path, str) or not path:
            return
        key = (path, index if isinstance(index, int) else None)
        if key not in seen:
            seen.add(key)
            out.append(key)

    cats = obs.get("categories") if isinstance(obs, dict) else None
    if isinstance(cats, dict):
        for leaves in cats.values():
            for leaf in leaves or []:
                if isinstance(leaf, dict):
                    _add(leaf.get("path"), leaf.get("index"))
    elif isinstance(obs, dict):
        legacy = obs.get("paths") or obs.get("observables") or obs.get("series") or []
        if isinstance(legacy, dict):
            legacy = list(legacy)
        for item in legacy:
            if isinstance(item, str):
                _add(item, None)
            elif isinstance(item, (list, tuple)) and item:
                _add(item[0], item[1] if len(item) > 1 else None)
            elif isinstance(item, dict):
                _add(item.get("path"), item.get("index"))
    return out[:limit]


def _load_study_yaml(ws_root: Path, slug: str) -> "dict | None":
    d = _resolve_study_dir(ws_root, slug)
    p = (d / "study.yaml") if d is not None else (_studies_dir(ws_root) / slug / "study.yaml")
    if not p.is_file():
        return None
    try:
        import yaml

        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return {}


def _safe(fn, *args, **kwargs):
    """Call a pure derivation defensively — a minimal/partial spec must not raise
    out of a tool. Returns ``None`` on any failure."""
    try:
        return fn(*args, **kwargs)
    except Exception:  # noqa: BLE001
        return None


def _study_slugs(ws_root: Path) -> list[str]:
    """Every study slug in the workspace — **top-level AND investigation-nested**.
    A workspace may keep all its studies under ``investigations/<inv>/studies/<slug>``
    (so a member study is only reachable through its investigation); those used to be
    invisible to ``list_studies`` and unresolvable by ``study_detail``. On a bare-slug
    collision the top-level study wins (it is listed first and dedup keeps the first),
    matching ``WorkspacePaths`` resolution."""
    slugs: list[str] = []
    seen: set[str] = set()

    def _add(name: str) -> None:
        if name not in seen:
            seen.add(name)
            slugs.append(name)

    top = _studies_dir(ws_root)
    if top.is_dir():
        for p in sorted(top.iterdir()):
            if (p / "study.yaml").is_file():
                _add(p.name)
    inv_root = _layout_dir(ws_root, "investigations", "investigations")
    if inv_root.is_dir():
        for inv in sorted(inv_root.iterdir()):
            studies_sub = inv / "studies"
            if studies_sub.is_dir():
                for p in sorted(studies_sub.iterdir()):
                    if (p / "study.yaml").is_file():
                        _add(p.name)
    return slugs


def _investigation_slugs(ws_root: Path) -> list[str]:
    d = _layout_dir(ws_root, "investigations", "investigations")
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if (p / "investigation.yaml").is_file())


def _load_investigation_yaml(ws_root: Path, slug: str) -> "dict | None":
    p = _layout_dir(ws_root, "investigations", "investigations") / slug / "investigation.yaml"
    if not p.is_file():
        return None
    try:
        import yaml

        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return {}


def _tests_summary(spec: dict) -> list[dict]:
    """Flatten a study's declared tests into ``{name, measure, pass_if, status,
    outcome}`` rows (both the ``behavior_tests`` and the v4 ``tests`` array)."""
    rows: list[dict] = []
    for key in ("behavior_tests", "tests"):
        block = spec.get(key)
        if isinstance(block, list):
            for t in block:
                if isinstance(t, dict):
                    rows.append({k: t.get(k) for k in ("name", "measure", "pass_if", "status", "outcome")})
    return rows


# --------------------------------------------------------------------------- #
# Browse
# --------------------------------------------------------------------------- #
def tool_list_studies(ws_root: Path) -> dict[str, Any]:
    """The studies in this workspace, each with its slug, title, question, phase,
    execution status, and derived verdict."""
    from viva_core import study_derivations as sd

    studies = []
    for slug in _study_slugs(ws_root):
        spec = _load_study_yaml(ws_root, slug) or {}
        # The surfaced verdict prefers the latest graded RUN (so a stale authored
        # "passing" can't mask a run whose tests now fail); verdict_source /
        # verdict_run_age_seconds say whether it came from a run or the file.
        dv = _safe(sd.run_derived_verdict, spec) or {}
        studies.append({
            "slug": slug,
            "title": spec.get("title") or spec.get("name"),
            "question": spec.get("question") or (spec.get("purpose") or {}).get("question"),
            "phase": spec.get("phase"),
            "execution_status": spec.get("execution_status") or spec.get("status"),
            "verdict": dv.get("verdict") or _safe(sd.verdict, spec) or spec.get("verdict"),
            "verdict_source": dv.get("source"),
            "verdict_run_age_seconds": dv.get("run_age_seconds"),
        })
    return {"workspace": _ws_name(ws_root), "studies": studies}


def _model_summary(spec: "dict") -> dict:
    """A cheap model pointer for a study — the baseline composite id + declared
    parameters + the variants' composite ids, read straight from the spec with NO
    composite build. The fully resolved structure (ports/processes/bigraph) is left
    to the composite tools, so this stays fast for a read."""
    from vivarium_workbench.lib import study_spec

    iface = _safe(study_spec.study_interface, spec) or {}
    return {
        "composite": iface.get("composite"),
        "config": iface.get("config") or {},
        "parameters": spec.get("parameters") or {},
        "variants": [
            {"name": v.get("name"), "composite": v.get("composite")}
            for v in (spec.get("variants") or [])
            if isinstance(v, dict)
        ],
    }


def _latest_run_provenance(ws_root: Path, slug: str) -> "dict | None":
    """The simulator-environment fingerprint of the study's most recent run — git
    commit + curated package versions + python/platform + the env_id digest — read
    from the study's runs.db. ``None`` when there is no run, or the newest runs
    predate environment capture (older manifests carry no ``env`` block)."""
    db = _study_runs_db(ws_root, slug)
    if not db.exists():
        return None
    from vivarium_workbench.lib import composite_runs, run_index

    conn = _safe(composite_runs.connect, db)
    if conn is None:
        return None
    try:
        for row in _safe(composite_runs.query_all_runs, conn) or []:  # newest first
            env = (run_index._parse_manifest(row) or {}).get("env")
            if env:
                return {
                    "run_id": row.get("run_id"),
                    "started_at": row.get("started_at"),
                    "env_id": row.get("env_id") or env.get("env_id"),
                    "workspace_commit": env.get("workspace_commit"),
                    "dirty": env.get("dirty"),
                    "branch": env.get("branch"),
                    "python": env.get("python"),
                    "platform": env.get("platform"),
                    "lockfile_hash": env.get("lockfile_hash"),
                    "sim_packages": env.get("sim_packages"),
                }
        return None
    finally:
        _safe(conn.close)


def tool_study_detail(ws_root: Path, slug: str) -> dict[str, Any]:
    """One study's full structured state: narrative + model pointer (baseline
    composite id + params) + DERIVED verdict/key_metrics/outcomes (computed from
    runs + graded tests, not authored) + findings, graded tests, decisions still
    needed, the authored conclusions prose, and the latest run's environment
    fingerprint. For the assurance layer (rigor/reproducibility/test-sufficiency)
    call ``study_audit``; for the figures call ``study_figures``."""
    spec = _load_study_yaml(ws_root, slug)
    if spec is None:
        return {"error": f"study not found: {slug!r}", "available": _study_slugs(ws_root)}
    if spec.get("recorded_snapshot"):
        from vivarium_workbench.lib.recorded_investigation import read_recorded_evidence
        from vivarium_workbench.lib.cli_runs import list_study_runs
        evidence = read_recorded_evidence(ws_root, spec["investigation"])
        cycle = next((c for c in evidence["cycles"] if c["id"] == spec.get("recorded_evidence_cycle")), None)
        return {"slug": slug, "title": spec.get("title"), "question": spec.get("question"),
                "has_runs": True, "read_only": True, "recorded_cycle": cycle,
                "execution_status": spec.get("execution_status"), "verdict": None,
                "key_metrics": [], "tests": [], "observables": [], "series": {},
                "runs": [{"run_id": row["run_id"], "label": row.get("label"), "status": row["status"]}
                         for row in list_study_runs(ws_root, slug)],
                "note": "Campaign-level recorded evaluation; fetch_results(run_id) for one trajectory."}
    from viva_core import study_derivations as sd

    dv = _safe(sd.run_derived_verdict, spec) or {}
    return {
        "slug": slug,
        "title": spec.get("title") or spec.get("name"),
        "question": spec.get("question") or (spec.get("purpose") or {}).get("question"),
        "hypothesis": spec.get("hypothesis"),
        "phase": spec.get("phase"),
        "execution_status": spec.get("execution_status") or spec.get("status"),
        "evidence_tier": spec.get("evidence_tier"),
        "verdict": dv.get("verdict") or _safe(sd.verdict, spec) or spec.get("verdict"),
        "verdict_source": dv.get("source"),
        "verdict_run_age_seconds": dv.get("run_age_seconds"),
        "verdict_run_id": dv.get("run_id"),
        "key_metrics": _safe(sd.key_metrics, spec) or [],
        "conclusion_verdicts": _safe(sd.conclusion_verdicts, spec) or spec.get("conclusion_verdicts") or {},
        "latest_outcomes": _safe(sd.latest_outcomes, spec) or {},
        "tests": _tests_summary(spec),
        "findings": spec.get("findings") or [],
        "decisions_needed": spec.get("design_pivot_required") or [],
        "baseline": [b.get("name") for b in (spec.get("baseline") or []) if isinstance(b, dict)],
        "variants": [v.get("name") for v in (spec.get("variants") or []) if isinstance(v, dict)],
        # Surfaced for the Claude connector (previously UI-only): the model pointer
        # (composite id + declared params), the authored conclusions prose, and the
        # latest run's simulator-environment fingerprint.
        "model": _model_summary(spec),
        "conclusions": spec.get("conclusions"),
        "provenance": _latest_run_provenance(ws_root, slug),
    }


def tool_study_results(ws_root: Path, slug: str, *, max_series: int = 16, points: int = 100) -> dict[str, Any]:
    """A study's results as structured data to visualize: its derived verdict and
    key_metrics, its graded tests, and the recorded run's numeric observable series
    (bounded + downsampled) — the host draws the charts."""
    spec = _load_study_yaml(ws_root, slug)
    if spec is None:
        return {"error": f"study not found: {slug!r}", "available": _study_slugs(ws_root)}
    if spec.get("recorded_snapshot"):
        from vivarium_workbench.lib.recorded_investigation import read_recorded_evidence
        from vivarium_workbench.lib.cli_runs import list_study_runs
        evidence = read_recorded_evidence(ws_root, spec["investigation"])
        cycle = next((c for c in evidence["cycles"] if c["id"] == spec.get("recorded_evidence_cycle")), None)
        return {"slug": slug, "title": spec.get("title"), "question": spec.get("question"),
                "has_runs": True, "read_only": True, "recorded_cycle": cycle,
                "execution_status": spec.get("execution_status"), "verdict": None,
                "key_metrics": [], "tests": [], "observables": [], "series": {},
                "runs": [{"run_id": row["run_id"], "label": row.get("label"), "status": row["status"]}
                         for row in list_study_runs(ws_root, slug)],
                "note": "Campaign-level recorded evaluation; fetch_results(run_id) for one trajectory."}
    from viva_core import study_derivations as sd

    observables: list = []
    series: dict = {}
    store = _study_run_store(ws_root, slug)
    if store is not None:
        try:
            from vivarium_workbench.lib import explorer_data

            obs = explorer_data.list_observables(str(store), workspace=ws_root) or {}
            # list_observables returns {"categories": {...}} for every backend;
            # get_series wants (path, index) pairs — the old code read neither
            # shape, so every runs-backed study returned empty series.
            pairs = _observable_pairs(obs, max_series)
            observables = [p for p, _ in pairs]
            if pairs:
                series = explorer_data.get_series(
                    str(store), pairs, subsample=points, workspace=ws_root
                ) or {}
        except Exception:  # noqa: BLE001 — series are best-effort; verdict/tests always returned
            observables, series = observables, {}
    return {
        "slug": slug,
        "verdict": _safe(sd.verdict, spec) or spec.get("verdict"),
        "key_metrics": _safe(sd.key_metrics, spec) or [],
        "tests": _tests_summary(spec),
        "observables": observables,
        "series": series,
        "has_runs": store is not None,
    }


def tool_list_investigations(ws_root: Path) -> dict[str, Any]:
    """The investigations in this workspace, each with its question, status, and
    executive verdict."""
    rows = []
    for slug in _investigation_slugs(ws_root):
        spec = _load_investigation_yaml(ws_root, slug) or {}
        exec_block = spec.get("executive") or {}
        rows.append({
            "slug": slug,
            "name": spec.get("name") or slug,
            "title": spec.get("title"),
            "question": spec.get("question"),
            "status": spec.get("status"),
            "verdict": exec_block.get("verdict") or spec.get("verdict"),
        })
    return {"workspace": _ws_name(ws_root), "investigations": rows}


def tool_investigation_detail(ws_root: Path, slug: str) -> dict[str, Any]:
    """One investigation's structured state: question, member studies, the
    acceptance-criteria roll-up, the executive verdict + decisions needed, and the
    machine-checked closure (is the investigation scientifically closed?)."""
    from vivarium_workbench.lib.recorded_investigation import read_recorded_evidence
    recorded = read_recorded_evidence(ws_root, slug)
    if recorded is not None:
        spec = _load_investigation_yaml(ws_root, slug) or {}
        return {"slug": slug, "title": spec.get("title"), "question": spec.get("question"),
                "members": spec.get("members", []), "status": spec.get("status"),
                "recorded_evidence": recorded, "read_only": True,
                "closure": None, "note": "Recorded cycle evidence, not a live closure projection."}

    from discovery_engine.discover.cycle import load_cycle_inputs

    try:
        _inv_path, inv_spec, studies = load_cycle_inputs(ws_root, slug)
    except Exception as e:  # noqa: BLE001
        return {"error": f"investigation not found or unreadable: {slug!r}: {e}"}

    from discovery_engine.investigation import status as inv_status

    acceptance = _safe(inv_status.roll_up_acceptance, inv_spec, studies) or {}
    closure = {}
    try:
        from discovery_engine.discover.cycle import _cycle_with_evidence
        from discovery_engine.projection import engine as eng

        cyc = _cycle_with_evidence(ws_root, slug, inv_spec, studies)
        closure = eng.closure(cyc, inv_spec)
    except Exception:  # noqa: BLE001 — closure is best-effort on a minimal investigation
        closure = {}
    exec_block = inv_spec.get("executive") or {}
    return {
        "slug": slug,
        "title": inv_spec.get("title") or inv_spec.get("name"),
        "question": inv_spec.get("question"),
        "status": inv_spec.get("status"),
        "members": sorted(studies),
        "acceptance": acceptance,
        "executive": {k: exec_block.get(k) for k in ("verdict", "verdict_status", "decisions_needed")},
        "closure": closure,
    }


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #
def tool_run_study(
    ws_root: Path,
    study: str,
    *,
    variant: "str | None" = None,
    steps: "int | None" = None,
    params: "dict | None" = None,
    wait: bool = False,
) -> dict[str, Any]:
    """Run a study's baseline (or a named ``variant``), with optional ``steps`` and
    ``params`` overrides. Results land in ``studies/<slug>/runs.db`` (the durable
    record). ``wait=True`` runs inline and returns the terminal status; otherwise it
    detaches and returns the run id to poll with ``simulation_status``."""
    if (_load_study_yaml(ws_root, study) or {}).get("recorded_snapshot"):
        return {"error": "Recorded snapshot cannot be executed; install a native replay adapter."}
    from vivarium_workbench.lib import cli_runs

    body, code = cli_runs.run_study(
        ws_root, study, variant=variant, steps=steps, params=params, detach=not wait
    )
    if not isinstance(body, dict):
        return {"error": str(body), "code": code}
    if code not in (200, 202):
        out = {"error": body.get("error", "run failed"), "code": code}
        if "available" in body:
            out["available"] = body["available"]
        return out
    # Inline (wait) returns {simulation_id, results, ...}; detached returns a run id
    # + status. Normalize both, and summarize an inline run's trajectory length.
    run_id = body.get("run_id") or body.get("simulation_id") or body.get("experiment_id")
    status = body.get("status")
    if status is None:
        status = "completed" if ("results" in body or (wait and run_id)) else "started"
    out: dict[str, Any] = {"study": study, "variant": variant, "run_id": run_id, "status": status}
    results = body.get("results")
    if isinstance(results, dict) and isinstance(results.get("emitter"), list):
        out["n_points"] = len(results["emitter"])
    return out


def tool_create_investigation(
    ws_root: Path, name: str, overview: str = "", question: str = "",
    parent_studies: "list | None" = None
) -> dict[str, Any]:
    """Create a new investigation — scaffold ``investigations/<name>/investigation.yaml``
    (a v2-shape spec with the narrative spine seeded as TODOs). ``name`` is a kebab-case
    slug (``^[a-z0-9][a-z0-9-]*$``); ``overview`` becomes the description; ``question`` becomes a live ``question:``; ``parent_studies``
    optionally seeds member study slugs.

    This is the connector's first AUTHORING tool — Claude can START an investigation from
    chat, not only read or run existing ones. After creating it, add member studies and
    drive it with the study / discovery tools. Errors: a non-kebab ``name`` (400) or an
    investigation that already exists (409)."""
    from vivarium_workbench.lib import scaffold_mutations

    body, status = scaffold_mutations.investigation_create(
        ws_root,
        {"name": name, "overview": overview, "question": question,
         "parent_studies": list(parent_studies or [])},
    )
    if status != 200:
        return {"error": (body or {}).get("error", "create failed"), "status": status}
    return {
        "created": True,
        "slug": body.get("slug") or name,
        "title": body.get("title") or name,
        "status": body.get("status"),
        "members": body.get("members") or [],
        "next": "add member studies, then drive it with discovery_status / discovery_next / run_investigation",
    }


def tool_create_study(
    ws_root: Path, name: str, *, question: str = "", source: str = "",
    investigation: "str | None" = None,
) -> dict[str, Any]:
    """Create a new study directly — write a schema-valid ``studies/<name>/study.yaml``
    via the canonical v4 scaffold (the same writer the workbench's own "+ Study" dialog
    uses, so the shape matches what the engine's propose_study path applies). The direct
    "make this study now" authoring tool, paired with ``create_investigation``.

    ``name`` is a slug (``^[a-zA-Z0-9_-]+$``). ``question`` records the research question.
    ``source`` optionally seeds a baseline composite — a ``pkg.composites.foo`` ref or a
    ``@composite_generator`` ref; omitted, the study is created without a baseline (fill it
    in later). ``investigation`` (slug) adds the study as a member of an existing
    investigation. Errors: a bad ``name`` (400), an unknown ``investigation`` (404), or a
    name that already exists (409)."""
    from vivarium_workbench.lib import study_create_views

    body: dict[str, Any] = {"name": name}
    if question:
        body["question"] = question
    if source:
        body["source"] = source
    if investigation:
        body["investigation"] = investigation
    resp, status = study_create_views.study_create(ws_root, dict(body))
    if status != 200:
        return {"error": (resp or {}).get("error", "create failed"), "status": status}
    return {
        "created": True,
        "slug": name,
        "investigation": investigation or None,
        "next": ("add a baseline composite / variants and pre-registered tests, "
                 "then run it with run_study."),
    }


def tool_run_investigation(
    ws_root: Path, investigation: str, *, steps: "int | None" = None
) -> dict[str, Any]:
    """Run an investigation's member studies. For a v3 investigation (investigation.yaml
    with members) this is **async and non-blocking**: it submits a background run job and
    returns immediately with a ``job_id`` + the per-study ``items`` — so a long
    multi-study run is never a 24-minute blocking black box. Poll it with
    ``job_status(job_id)`` and watch per-study progress + events with
    ``discovery_progress``. (A legacy v2 ``spec.yaml`` investigation still runs
    synchronously.) ``steps`` overrides each run's length.

    The job's worker lives in this connector session; the composite runs it launches are
    detached and finish regardless, and ``discovery_progress`` reads their durable
    ``runs.db`` even across sessions."""
    if (_load_investigation_yaml(ws_root, investigation) or {}).get("recorded_snapshot"):
        return {"error": "Recorded snapshot cannot be executed; install a native replay adapter."}
    from vivarium_workbench.lib import cli_runs

    body, code = cli_runs.run_investigation(ws_root, investigation, steps=steps)
    if not isinstance(body, dict):
        return {"error": str(body), "code": code}
    if code not in (200, 202):
        return {"error": body.get("error", "run failed"), "code": code}
    return {"investigation": investigation, "async": code == 202, **body}


def tool_job_status(ws_root: Path, job_id: str = "") -> dict[str, Any]:
    """Poll an async run job — the ``job_id`` that a non-blocking ``run_investigation``
    returns — for its per-study ``items`` and their statuses. With no ``job_id``, returns
    the recent jobs. This is the missing half of "no black box": launch the run
    (``run_investigation`` returns a ``job_id`` at once), then poll ``job_status`` +
    ``discovery_progress`` as it proceeds, instead of blocking.

    Reads the in-process run-job manager, so poll from the SAME connector session that
    launched the run (an unknown id → ``{error: 'job not found'}``). The composite runs
    the job launches are detached and complete regardless; for progress that survives
    across sessions, read ``discovery_progress`` (it polls the durable ``runs.db``)."""
    from vivarium_workbench.lib import job_status_views, run_jobs

    body, status = job_status_views.job_status(run_jobs.manager, job_id or "")
    if status == 404:
        return {"error": (body or {}).get("error", "job not found"), "job_id": job_id, "status": 404}
    return body


# --------------------------------------------------------------------------- #
# Discover — the discovery-engine cycle, host-filled generation seam
# --------------------------------------------------------------------------- #
def _cycle(ws_root: Path, investigation: str):
    """Load an investigation and run one (impure, workspace-aware) cycle projection.
    Returns ``(inv_spec, studies, cycle_result)`` or raises."""
    from discovery_engine.discover.cycle import _cycle_with_evidence, load_cycle_inputs

    _inv_path, inv_spec, studies = load_cycle_inputs(ws_root, investigation)
    cyc = _cycle_with_evidence(ws_root, investigation, inv_spec, studies)
    return inv_spec, studies, cyc


def tool_discovery_status(ws_root: Path, investigation: str) -> dict[str, Any]:
    """A read-only discovery readout for an investigation: the machine-checked
    closure, the recommended next action, the open frontier, and suggestions — the
    engine's "what should happen next", computed from the workspace files."""
    from vivarium_workbench.lib.recorded_investigation import read_recorded_evidence
    recorded = read_recorded_evidence(ws_root, investigation)
    if recorded is not None:
        return {"investigation": investigation, "read_only": True,
                "recorded_evidence": recorded, "closure": None,
                "next_action": None, "note": "Archived evidence; not resumable engine state."}
    try:
        inv_spec, _studies, cyc = _cycle(ws_root, investigation)
    except Exception as e:  # noqa: BLE001
        return {"error": f"investigation not found or cycle failed: {investigation!r}: {e}"}
    from discovery_engine.projection import engine as eng

    report = _safe(eng.crank, cyc, inv_spec) or {}
    return {
        "investigation": investigation,
        "summary": _safe(eng.summarize, report),
        "closure": report.get("closure"),
        "next_action": report.get("next_action"),
        "frontier": report.get("frontier"),
        "suggestions": report.get("suggestions"),
    }


# Fallback kind -> 6-stage spine map. Mirrors discovery-cycle.js KIND_STAGE so
# frontier_by_stage groups identically to the ring when the engine (pre-0.9.9)
# doesn't tag items with a `stage`. From v0.9.9 each item carries its own stage;
# this is only the fallback (same precedence as the ring: it.stage || KIND_STAGE[kind]).
_KIND_STAGE: dict[str, str] = {
    "hypotheses_without_predictions": "Hypothesize", "question_only": "Hypothesize",
    "anomaly": "Model", "capability_gap": "Model", "model_acquisition": "Model",
    "model_disagreement": "Model", "revision_proposed": "Model",
    "arms_need_author": "Experiment", "coverage_gap": "Experiment",
    "discriminable_without_study": "Experiment", "narrative_gap": "Experiment",
    "open_question": "Experiment", "pending_gate": "Experiment", "proposed_study": "Experiment",
    "readiness_missing_declarations": "Experiment", "unaddressed_criterion": "Experiment",
    "divergence": "Evaluate", "graded_run_without_finding": "Evaluate", "open_challenge": "Evaluate",
    "reproducibility_gap": "Evaluate", "stale_validation": "Evaluate", "validation_finding": "Evaluate",
    "verdict_overreach": "Evaluate",
    "open_decision": "Synthesize", "pending_feedback": "Synthesize", "study_edge_proposed": "Synthesize",
    "viz_broken": "Synthesize", "viz_duplicated": "Synthesize", "viz_misplaced": "Synthesize",
    "viz_missing": "Synthesize", "viz_proposed": "Synthesize", "viz_stale": "Synthesize",
    "viz_untied": "Synthesize",
}
_CYCLE_STAGES = ("Question", "Hypothesize", "Model", "Experiment", "Evaluate", "Synthesize")

# Frontier kind -> plain phrase, so a status line reads "19 figures to draw; 3 unmet
# criteria" instead of "viz_missing 19, unaddressed_criterion 3". Unknown kinds fall
# back to the raw kind (never hidden).
_KIND_PLAIN: dict[str, str] = {
    "question_only": "claims to frame", "hypotheses_without_predictions": "hypotheses needing predictions",
    "anomaly": "anomalies to explain", "capability_gap": "capabilities to add",
    "model_acquisition": "models to acquire", "model_disagreement": "model disagreements",
    "revision_proposed": "revisions proposed", "arms_need_author": "study arms to author",
    "coverage_gap": "coverage gaps", "discriminable_without_study": "claims testable now",
    "narrative_gap": "narrative gaps", "open_question": "claims to test", "pending_gate": "gates pending",
    "proposed_study": "studies to design", "readiness_missing_declarations": "readiness declarations missing",
    "unaddressed_criterion": "unmet criteria", "divergence": "divergences to resolve",
    "graded_run_without_finding": "graded runs needing a finding", "open_challenge": "open challenges",
    "reproducibility_gap": "reproducibility gaps", "stale_validation": "stale validations",
    "validation_finding": "findings to address", "verdict_overreach": "verdicts to rein in",
    "open_decision": "decisions for you", "pending_feedback": "feedback pending",
    "study_edge_proposed": "study links proposed", "viz_broken": "broken figures",
    "viz_duplicated": "duplicate figures", "viz_misplaced": "misplaced figures",
    "viz_missing": "figures to draw", "viz_proposed": "figures proposed", "viz_stale": "stale figures",
    "viz_untied": "untied figures",
}
# Engine op -> plain verb, for a one-line "what's next".
_OP_PLAIN: dict[str, str] = {
    "test": "test the claim", "revise": "revise", "render": "draw the figure",
    "propose_study": "design a study", "resolve": "resolve", "evaluate": "evaluate",
    "hypothesize": "form a hypothesis", "synthesize": "synthesize", "acquire": "acquire a model",
    "build": "build the capability", "decide": "make a decision",
}


def _verdict_bucket(v: "str | None") -> str:
    """Map a canonical verdict string into one of pass | fail | mixed | unassessed for
    the headline counts. Unknown/empty reads as unassessed (never silently a pass)."""
    s = str(v or "").lower()
    if s in ("", "unassessed", "none", "planning", "ungraded"):
        return "unassessed"
    if any(k in s for k in ("mixed", "contested", "partial")):
        return "mixed"
    if any(k in s for k in ("support", "pass", "within_tol", "confirm", "resolved")):
        return "pass"
    if any(k in s for k in ("refut", "fail", "mismatch", "drift", "overreach")):
        return "fail"
    return "unassessed"


def _headline_metric(kms: list) -> "dict | None":
    """The one number to show per study. Prefers the FAILING metric (what the person
    needs to see), else the first. (A fuller rule — the hypothesis-tagged or
    acceptance-criterion test first — lands once tests carry that tag in the contract.)"""
    if not kms:
        return None
    for m in kms:
        if isinstance(m, dict) and str(m.get("status", "")).lower() == "fail":
            return m
    return kms[0]


def _has_testable_claim(spec: "dict | None") -> bool:
    """True if a study/investigation spec carries a pre-registered testable claim — a
    hypothesis OR an acceptance criterion. Closure now requires at least one
    (discovery-engine #333): a graded study with neither stays OPEN, and surfacing
    this is how a user sees *why*."""
    if not isinstance(spec, dict):
        return False
    if spec.get("hypotheses"):
        return True
    if spec.get("acceptance_criteria") or (spec.get("plan") or {}).get("acceptance_criteria"):
        return True
    pre = spec.get("preregistered") or {}
    return bool(pre.get("hypotheses") or pre.get("acceptance_criteria"))


def _study_runs_count(ws_root: Path, slug: str) -> int:
    """A cheap read-only count of a study's recorded runs (runs_meta rows). 0 on any
    error or missing DB — this is a status readout, never a hard dependency."""
    import sqlite3

    db = _study_runs_db(ws_root, slug)
    if not db.exists():
        return 0
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT COUNT(*) FROM runs_meta").fetchone()
        finally:
            con.close()
        return int((row or [0])[0] or 0)
    except Exception:  # noqa: BLE001
        return 0


def _run_activity(ws_root: Path, members: list, since: float = 0.0) -> "tuple[float, list[dict]]":
    """Scan each member study's ``runs_meta`` for the latest activity timestamp (the
    progress *cursor*) and the run events after ``since`` — ``run_started`` (started_at)
    and ``run_graded`` / ``run_failed`` (completed_at + status). Best-effort + read-only;
    a missing or locked DB contributes nothing. Powers the cheap since-cursor polling."""
    import sqlite3

    since_f = float(since or 0.0)
    cursor = since_f
    events: list[dict] = []
    for slug in members:
        db = _study_runs_db(ws_root, slug)
        if not db.exists():
            continue
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                rows = con.execute(
                    "SELECT run_id, label, started_at, completed_at, status FROM runs_meta"
                ).fetchall()
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            continue
        for run_id, label, started_at, completed_at, status in rows:
            s = float(started_at or 0.0)
            c = float(completed_at or 0.0)
            cursor = max(cursor, s, c)
            if s and s > since_f:
                events.append({"t": s, "type": "run_started", "study": slug,
                               "run_id": run_id, "label": label})
            if c and c > since_f:
                typ = ("run_graded" if str(status) == "completed"
                       else "run_failed" if str(status) == "failed" else "run_ended")
                events.append({"t": c, "type": typ, "study": slug, "run_id": run_id,
                               "label": label, "status": status})
    events.sort(key=lambda e: e["t"])
    return cursor, events[-50:]


def _study_arms(ws_root: Path, slug: str, spec: dict) -> list[dict]:
    """The study's arms (baseline + variants), each with its declared changed params and
    its latest run's id + status — so a per-study row shows what varied and how each arm
    ran, without hand-diffing run params against the baseline. Arm name == runs_meta.label."""
    import sqlite3

    latest: dict = {}  # label -> (run_id, status, t)
    db = _study_runs_db(ws_root, slug)
    if db.exists():
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                for run_id, label, started_at, completed_at, status in con.execute(
                        "SELECT run_id, label, started_at, completed_at, status FROM runs_meta"):
                    t = float(completed_at or started_at or 0.0)
                    prev = latest.get(label)
                    if prev is None or t >= prev[2]:
                        latest[label] = (run_id, status, t)
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            pass
    arms: list[dict] = []
    for entry in (spec.get("baseline") or []):
        if isinstance(entry, dict):
            nm = entry.get("name") or "baseline"
            r = latest.get(nm)
            arms.append({"name": nm, "changed_params": {},
                         "run_id": r[0] if r else None, "status": r[1] if r else None})
    for v in (spec.get("variants") or []):
        if isinstance(v, dict):
            nm = v.get("name") or ""
            r = latest.get(nm)
            arms.append({"name": nm,
                         "changed_params": v.get("parameter_overrides") or v.get("params") or {},
                         "run_id": r[0] if r else None, "status": r[1] if r else None})
    return arms


def tool_discovery_progress(ws_root: Path, investigation: str, *,
                            since: "float | None" = None, wait_ms: int = 0) -> dict[str, Any]:
    """A render-ready progress readout for an investigation, in ONE call — for a chat
    checkpoint between bounded discovery steps and for a live panel to poll, so neither
    has to hand-assemble the status from list_studies + study_detail + study_figures
    per study.

    Cheap polling: pass back the ``cursor`` from the previous call as ``since`` to learn
    whether anything ran since (``changed_since_cursor``) and get just the new ``events``
    (run_started / run_graded). With ``wait_ms`` the call long-polls — it blocks up to
    that many milliseconds (capped) until run activity advances past ``since``, so a
    watcher can check in every few seconds without recomputing the whole readout.

    Returns: the engine's ``closure`` + ``next_action`` + ``frontier`` (each item tagged
    with its 6-stage ``stage``, with a kind fallback) + ``frontier_by_stage`` + the
    ready-to-fill vs needs-human-sanction split; a per-study row of {status, verdict,
    has_testable_claim, top key_metric, latest figure}; and planned/running/done + runs
    counts. Mirrors the ``/api/discovery-cycle`` panel contract so a cycle panel renders
    it with no re-assembly. Call it after each bounded ``discovery_drive`` step."""
    from viva_core import study_derivations as sd

    since_f = float(since or 0.0)
    # Cheap long-poll: block (up to a cap) until run activity advances past `since`,
    # polling only the lightweight runs_meta scan — not the full readout — each tick.
    if wait_ms and since_f:
        import time as _time
        from discovery_engine.discover.cycle import load_cycle_inputs
        try:
            _members = sorted(load_cycle_inputs(ws_root, investigation)[2] or [])
        except Exception:  # noqa: BLE001
            _members = []
        _deadline = _time.monotonic() + min(int(wait_ms), 25000) / 1000.0
        while _time.monotonic() < _deadline:
            if _run_activity(ws_root, _members, since_f)[0] > since_f:
                break
            _time.sleep(0.5)

    try:
        inv_spec, studies, cyc = _cycle(ws_root, investigation)
    except Exception as e:  # noqa: BLE001
        return {"error": f"investigation not found or cycle failed: {investigation!r}: {e}"}
    from discovery_engine.projection import engine as eng

    closure = _safe(eng.closure, cyc, inv_spec) or {}
    na = _safe(eng.next_action, cyc, inv_spec) or None
    try:
        items = eng.frontier(cyc, inv_spec) if hasattr(eng, "frontier") else []
    except Exception:  # noqa: BLE001
        items = []

    front_rows: list[dict] = []
    by_stage: dict[str, int] = {}
    for it in items:
        stage = it.get("stage") or _KIND_STAGE.get(it.get("kind"))
        front_rows.append({
            "kind": it.get("kind"),
            "stage": stage,
            "op": it.get("op"),
            "target": str(it.get("target") or "")[:200],
            "priority": it.get("priority"),
            "rationale": str(it.get("rationale") or "")[:320],
        })
        if stage:
            by_stage[stage] = by_stage.get(stage, 0) + 1
    frontier_by_stage = {s: by_stage.get(s, 0) for s in _CYCLE_STAGES}

    # Ready-to-fill vs needs-human-sanction — the engine's own gate classification
    # (gate=auto vs gate=review), not re-derived here.
    ready = review = 0
    try:
        from discovery_engine.phases import generation_emit

        opps = _safe(eng.opportunities, cyc, inv_spec) or []
        for r in generation_emit.generation_requests(opps, inv_spec=inv_spec):
            g = r.to_dict().get("gate")
            if g == "review":
                review += 1
            elif g == "auto":
                ready += 1
    except Exception:  # noqa: BLE001 — the ready/review split is best-effort
        pass

    # The per-study verdict is the ENGINE's canonical value (knowledge.verdicts[slug] —
    # keyed by study slug; the authored study.yaml verdict when present, else derived),
    # i.e. exactly what closure/#333 gate on. The workbench's run-derived verdict is a
    # separate axis and can diverge, so for a "progress vs what closure sees" table we
    # read the engine's.
    engine_verdicts = (cyc.get("knowledge") or {}).get("verdicts") or {}
    members = sorted(studies) if studies else []
    rows: list[dict] = []
    planned = running = done = total_runs = 0
    verdict_counts = {"pass": 0, "fail": 0, "mixed": 0, "unassessed": 0}
    for slug in members:
        spec = _load_study_yaml(ws_root, slug) or {}
        ev = engine_verdicts.get(slug) or {}
        verdict = ev.get("verdict")
        verdict_counts[_verdict_bucket(verdict)] += 1
        status = spec.get("execution_status") or spec.get("status") or "planned"
        kms = _safe(sd.key_metrics, spec) or []
        n_runs = _study_runs_count(ws_root, slug)
        total_runs += n_runs
        figs = _safe(tool_study_figures, ws_root, slug) or {}
        fig_list = figs.get("figures") or []
        assessed = bool(verdict) and str(verdict).lower() not in ("unassessed", "planning", "none", "")
        if str(status).lower() in ("running", "in_progress", "in-progress"):
            running += 1
        elif assessed:
            done += 1
        else:
            planned += 1
        rows.append({
            "slug": slug,
            "title": spec.get("title") or spec.get("name") or slug,
            "status": status,
            "verdict": verdict,
            "verdict_source": ev.get("verdict_source"),
            "has_testable_claim": _has_testable_claim(spec) or _has_testable_claim(inv_spec),
            "key_metric": _headline_metric(kms),
            "runs": n_runs,
            "figures": figs.get("count") or len(fig_list),
            "latest_figure": ({"key": fig_list[-1].get("key"), "title": fig_list[-1].get("title"),
                               "has_image": fig_list[-1].get("has_image")} if fig_list else None),
            "arms": _study_arms(ws_root, slug, spec),
        })

    # Plain-language layer — so a step report reads in a few seconds, no engine jargon.
    closed = bool(closure.get("closed"))
    missing = closure.get("missing_content") or []  # engine's "why still open" list (incl. #333)
    if closed:
        reason_plain = "Resolved — the investigation is closed."
    elif missing:
        reason_plain = "Not done: " + "; ".join(str(m) for m in missing) + "."
    else:
        reason_plain = f"Open — {closure.get('open_items') or 0} item(s) on the frontier."
    by_kind_plain: dict[str, int] = {}
    for r in front_rows:
        phrase = _KIND_PLAIN.get(r.get("kind"), str(r.get("kind") or "other"))
        by_kind_plain[phrase] = by_kind_plain.get(phrase, 0) + 1
    if na:
        _verb = _OP_PLAIN.get(na.get("op"), str(na.get("op") or "act"))
        _tgt = str(na.get("target") or "").strip()
        next_action_plain = "Next: " + _verb + (f" — {_tgt}" if _tgt else "") + "."
    else:
        next_action_plain = "Nothing queued."
    _ran = f"{done} of {len(members)} studies graded ({total_runs} runs)."
    _parts = []
    for _b, _w in (("pass", "passing"), ("fail", "failing"), ("mixed", "mixed"),
                   ("unassessed", "not yet graded")):
        if verdict_counts[_b]:
            _parts.append(f"{verdict_counts[_b]} {_w}")
    _stands = (", ".join(_parts) + ".") if _parts else "No verdicts yet."
    if review or ready:
        _needs = f"{review} decision(s) need you; {ready} ready to fill automatically."
    else:
        _needs = "Nothing needs you — it's resolved." if closed else reason_plain
    summary_lines = [_ran, _stands, _needs]

    # Since-cursor + the run events after it (cheap-polling / live-board signal).
    cursor, events = _run_activity(ws_root, members, since_f)

    return {
        "investigation": investigation,
        "closure": {
            "closed": closure.get("closed"),
            "frontier_size": closure.get("open_items"),
            "open_gaps": closure.get("open_gaps"),
            "open_challenges": closure.get("open_challenges"),
            "unaddressed_criteria": closure.get("unaddressed_criteria") or [],
            "missing_content": missing,
            "reason_plain": reason_plain,
            "has_testable_claim": _has_testable_claim(inv_spec),
        },
        "next_action": ({"kind": na.get("kind"), "op": na.get("op"), "target": na.get("target"),
                         "stage": na.get("stage") or _KIND_STAGE.get(na.get("kind")),
                         "plain": next_action_plain} if na else None),
        "next_action_plain": next_action_plain,
        "summary_lines": summary_lines,
        "counts": {"planned": planned, "running": running, "done": done, "runs": total_runs,
                   "verdicts": verdict_counts},
        "studies": rows,
        "frontier": front_rows,
        "frontier_by_stage": frontier_by_stage,
        "frontier_by_kind_plain": by_kind_plain,
        "frontier_ready_to_fill": ready,
        "frontier_needs_human_sanction": review,
        "engine_verdicts": engine_verdicts,
        "cursor": cursor,
        "changed_since_cursor": bool(events) or cursor > since_f,
        "events": events,
        "how_to": (
            "Call after each bounded discovery_drive step. For a quick human report, post "
            "`summary_lines` (3 plain sentences: what ran · where verdicts stand · what needs you) "
            "and `closure.reason_plain`; use `frontier_by_kind_plain` and `next_action_plain` instead "
            "of raw kinds/ops. Then render the `studies` table (status · verdict · key_metric — the "
            "failing metric is surfaced first), surface any new `latest_figure`, and show "
            "`frontier_by_stage` with the ready_to_fill / needs_human_sanction split. A live panel "
            "polls it on an interval. A graded study with has_testable_claim=false is why closure "
            "stays open (discovery-engine #333). To watch a run live, poll with "
            "since=<the previous cursor> (optionally wait_ms to long-poll) and render the "
            "`events` (run_started / run_graded) as they arrive; changed_since_cursor is "
            "false when nothing ran since."
        ),
    }


def tool_discovery_next(
    ws_root: Path, investigation: str, *, goal: "str | None" = None, include_review: bool = True, limit: int = 10
) -> dict[str, Any]:
    """Emit the next typed generation requests for an investigation — the generative
    frontier the engine wants filled. The host (Claude) fills ONE honestly (produce
    its ``produces`` artifact; no fabricated numbers; provided mechanisms only) and
    calls :func:`tool_discovery_apply`. ``goal`` is threaded into each request's
    context to steer generation. ``auto``-gated requests are safe to apply;
    ``review``-gated ones are branch points a human should sanction."""
    from vivarium_workbench.lib.recorded_investigation import read_recorded_evidence
    if read_recorded_evidence(ws_root, investigation) is not None:
        return {"error": "Recorded investigation is read-only; import is not a resumable engine state."}
    try:
        inv_spec, _studies, cyc = _cycle(ws_root, investigation)
    except Exception as e:  # noqa: BLE001
        return {"error": f"investigation not found or cycle failed: {investigation!r}: {e}"}
    from discovery_engine.phases import generation_emit
    from discovery_engine.projection import engine as eng

    opps = _safe(eng.opportunities, cyc, inv_spec) or []
    try:
        reqs = generation_emit.generation_requests(opps, inv_spec=inv_spec)
    except Exception as e:  # noqa: BLE001
        return {"error": f"could not emit generation requests: {e}", "investigation": investigation}

    requests = []
    for r in reqs:
        d = r.to_dict()
        if d.get("gate") == "review" and not include_review:
            continue
        if goal is not None:
            d.setdefault("context", {})["goal"] = goal
        requests.append(d)
    return {
        "investigation": investigation,
        "requests": requests[:limit],
        "result_contract": {
            "request_id": "<the request's id>",
            "artifact": "<the object the request's `produces` contract asks for>",
            "filler": {"kind": "ai"},
            "rationale": "<why>",
            "confidence": "<0..1>",
        },
        "how_to": (
            "Fill ONE request: generate the artifact its `produces` field names, honestly "
            "(no fabricated numbers; only mechanisms provided in the request context; "
            "interpretation is not evidence). Then call discovery_apply(investigation, "
            "request=<the request>, result=<the object above>). The engine applies it and "
            "enforces the honesty gates; a review-gated request should be sanctioned by a human first."
        ),
    }


def tool_discovery_apply(
    ws_root: Path, investigation: str, request: dict, result: dict
) -> dict[str, Any]:
    """Apply a host-filled generation result for an investigation. ``request`` is a
    request object from :func:`tool_discovery_next`; ``result`` is the artifact the
    host generated for it. The engine validates the result against its schema and
    applies it through the honesty gates (measured/derived fields are protected; an
    attempt to overwrite one is refused), then writes the investigation/study files."""
    from vivarium_workbench.lib.recorded_investigation import read_recorded_evidence
    if read_recorded_evidence(ws_root, investigation) is not None:
        return {"error": "Recorded investigation is read-only; import is not a resumable engine state."}
    import dataclasses as dc

    from discovery_engine.phases.generation import (
        GenerationRequest,
        GenerationResult,
        validate_result,
    )

    if not isinstance(request, dict) or not isinstance(result, dict):
        return {"ok": False, "error": "request and result must both be objects"}
    try:
        validate_result(result)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"invalid generation result (schema): {e}"}

    rq_fields = {f.name for f in dc.fields(GenerationRequest)}
    rs_fields = {f.name for f in dc.fields(GenerationResult)}
    try:
        req = GenerationRequest(**{k: v for k, v in request.items() if k in rq_fields})
        res = GenerationResult(**{k: v for k, v in result.items() if k in rs_fields})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"could not reconstruct request/result: {e}"}

    if res.request_id and req.id and res.request_id != req.id:
        return {
            "ok": False,
            "error": f"result.request_id {res.request_id!r} does not match request id {req.id!r}",
        }

    from discovery_engine.phases.generation_apply import apply_result

    try:
        outcome = apply_result(req, res, ws_root=ws_root, inv_slug=investigation)
    except Exception as e:  # noqa: BLE001 — an honesty-gate rejection surfaces here, not silently
        return {"ok": False, "error": f"apply refused or failed: {e}", "kind": req.kind}
    return {"ok": True, "kind": req.kind, "applied": outcome}


def tool_study_audit(ws_root: Path, slug: str) -> dict[str, Any]:
    """A study's assurance layer — the three computed reports behind the workbench
    Audit tab that the connector did not expose:

    - ``rigor``: the rigor scorecard. Dimensions (replication, negative_control,
      threshold_provenance, held_out_generalization, conservation_ledger, …) each
      graded GAP / WARN / OK / NA, with an overall score.
    - ``reproducibility``: the L0–L5 reproducibility contract (each check pass /
      warn / fail, hard / soft tier) + the worst status.
    - ``test_sufficiency``: whether the study's OWN tests are rigorous — is a band
      discriminating, does a null/scrambled model also pass, is the mechanism
      covered — plus the sufficiency gate.

    Each is best-effort: an ``{"unavailable": ...}`` block means that report could
    not be computed for this study (e.g. a descriptive study with no tests)."""
    if _load_study_yaml(ws_root, slug) is None:
        return {"error": f"study not found: {slug!r}", "available": _study_slugs(ws_root)}

    from vivarium_workbench.lib import audit_panel_views, audit_views, rigor_views

    rigor = _safe(rigor_views.build_study_rigor, ws_root, slug)
    repro = _safe(audit_views.build_study_audit, ws_root, slug)
    ta = _safe(audit_panel_views.build_study_test_audit, ws_root, slug)
    # build_study_test_audit returns (payload, status); keep the payload only on 200.
    test_sufficiency: "dict | None" = None
    if isinstance(ta, tuple) and ta:
        payload = ta[0]
        status = ta[1] if len(ta) > 1 else 200
        test_sufficiency = payload if status == 200 and isinstance(payload, dict) else None

    return {
        "slug": slug,
        "rigor": rigor if isinstance(rigor, dict) else {"unavailable": True, "reason": "rigor report could not be computed"},
        "reproducibility": repro if isinstance(repro, dict) else {"unavailable": True, "reason": "reproducibility audit could not be computed"},
        "test_sufficiency": test_sufficiency or {"unavailable": True, "reason": "test-sufficiency audit could not be computed"},
    }


def tool_study_figures(ws_root: Path, slug: str) -> dict[str, Any]:
    """A study's figures as structured metadata — the charts behind the workbench
    Visualizations tab (title, caption, interpretation, source, and whether an
    image/vector is attached), so Claude can reason about what the study SHOWS
    without re-plotting. The heavy inline image/SVG bytes are omitted to keep the
    response small; view the images in the dashboard or published bundle, or use
    ``render_movie`` for a spatial run's field frames."""
    if _load_study_yaml(ws_root, slug) is None:
        return {"error": f"study not found: {slug!r}", "available": _study_slugs(ws_root)}

    from vivarium_workbench.lib import study_charts

    payload = _safe(study_charts.build_study_charts_payload, ws_root, slug) or {}
    figures = [
        {
            "key": c.get("key"),
            "title": c.get("title"),
            "caption": c.get("caption"),
            "interpretation": c.get("interpretation"),
            "source": c.get("source"),
            "run_id": c.get("run_id"),
            "has_image": bool(c.get("svg") or c.get("img")),
        }
        for c in (payload.get("charts") or [])
        if isinstance(c, dict)
    ]
    return {
        "slug": slug,
        "figures": figures,
        "count": len(figures),
        "static_count": payload.get("static_count"),
        "live_count": payload.get("live_count"),
        "db_exists": payload.get("db_exists"),
    }


def tool_fetch_figure(ws_root: Path, study: str, key: str) -> dict[str, Any]:
    """Return a study's figure by its ``key`` — the full image bytes (inline SVG text, or
    an ``img`` for a raster chart) — for display. Pair it with discovery_progress's
    ``latest_figure.key`` / ``study_figures``: when a figure lands, fetch it here to show
    it full-resolution (study_figures omits the heavy bytes to stay small). An unknown key
    returns the available keys."""
    if _load_study_yaml(ws_root, study) is None:
        return {"error": f"study not found: {study!r}", "available": _study_slugs(ws_root)}
    from vivarium_workbench.lib import study_charts

    payload = _safe(study_charts.build_study_charts_payload, ws_root, study) or {}
    charts = [c for c in (payload.get("charts") or []) if isinstance(c, dict)]
    for c in charts:
        if c.get("key") == key:
            out: dict[str, Any] = {
                "study": study, "key": key, "title": c.get("title"),
                "media": c.get("media") or ("svg" if c.get("svg") else "img"),
                "run_id": c.get("run_id"),
            }
            if c.get("svg"):
                out["svg"] = c["svg"]
            if c.get("img"):
                out["img"] = c["img"]
            return out
    return {"error": f"figure {key!r} not found in study {study!r}",
            "available": [c.get("key") for c in charts]}


def tool_study_sections(ws_root: Path) -> dict[str, Any]:
    """The Study-view SECTION registry — the single source of truth for the sections a
    study is shown in, each mapping its canonical label to the data it holds and the MCP
    tool that serves it (study_detail / study_audit / study_figures / study_results).
    The workbench tabs, the published bundle, and this connector all derive from this one
    list, so the taxonomies can't drift (the SPA still labels two sections "Audit" /
    "Visualizations"; the canonical labels here are "Tests" / "Figures"). The workspace is
    not read — this is the static taxonomy."""
    del ws_root  # static taxonomy; no workspace read
    from viva_core.study_sections import study_sections

    return {
        "sections": study_sections(),
        "note": "canonical section taxonomy shared by the workbench tabs, the published bundle, and the MCP study_* tools",
    }


def tool_discovery_drive(
    ws_root: Path, investigation: str, *, goal: "str | None" = None,
    budget: "dict | None" = None, limit: int = 10,
) -> dict[str, Any]:
    """Drive the discovery loop for an investigation FROM CHAT in one call: read the
    current closure, emit the next batch of typed generation requests, partition them
    into what's ready to fill now vs what a human must sanction first, and summarize
    progress + how to continue.

    The loop (chat-native): the connected session fills each ``ready_to_fill`` request's
    artifact honestly — produce its ``produces`` object; no fabricated numbers; only
    mechanisms the request provides; interpretation is not evidence — and applies it with
    ``discovery_apply``; then it calls ``discovery_drive`` again. Repeat until ``done`` is
    true (the investigation is closed). ``goal`` steers generation; ``budget``
    (``{generation_calls?, simulation_runs?, wall_s?}``) bounds the batch.

    (Route-based internal dispatch — running *tool-routed* requests without a session
    fill, and dispatching *subagent-routed* ones — arrives with the engine's route
    envelope; today the ``gate`` field partitions auto-fillable vs human-review requests.)"""
    status = tool_discovery_status(ws_root, investigation)
    if status.get("error"):
        return status

    cap = limit
    if isinstance(budget, dict) and isinstance(budget.get("generation_calls"), int):
        cap = max(1, min(limit, budget["generation_calls"]))

    nxt = tool_discovery_next(ws_root, investigation, goal=goal, limit=cap)
    if nxt.get("error"):
        return {"investigation": investigation, "closure": status.get("closure"), "error": nxt["error"]}

    requests = nxt.get("requests") or []
    ready = [r for r in requests if isinstance(r, dict) and r.get("gate") != "review"]
    needs_human = [r for r in requests if isinstance(r, dict) and r.get("gate") == "review"]
    return {
        "investigation": investigation,
        "closure": status.get("closure"),
        "next_action": status.get("next_action"),
        "frontier": status.get("frontier"),
        "ready_to_fill": ready,
        "needs_human_sanction": needs_human,
        "result_contract": nxt.get("result_contract"),
        "done": not requests,
        "budget": budget,
        "how_to": (
            "For each request in ready_to_fill: produce its `produces` artifact honestly "
            "(no fabricated numbers; only mechanisms in the request context; interpretation "
            "is not evidence), then call discovery_apply(investigation, request=<it>, "
            "result=<the filled result_contract object>). Leave needs_human_sanction for a "
            "human to approve. Once ready_to_fill is applied, call discovery_drive again to "
            "continue — repeat until done=true."
        ),
    }
