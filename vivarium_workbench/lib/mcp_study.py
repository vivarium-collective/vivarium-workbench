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
        from vivarium_workbench.lib.workspace_paths import WorkspacePaths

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


def _study_runs_db(ws_root: Path, slug: str) -> Path:
    return _studies_dir(ws_root) / slug / "runs.db"


def _study_run_store(ws_root: Path, slug: str) -> "Path | None":
    """The study's run store, or ``None`` when it has no recorded run.

    Prefers the SQLite ``runs.db`` (the dashboard's canonical artifact); when
    that is absent, falls back to the newest XArray/zarr store (e.g. spatio-flux
    writes ``runs.<id>.zarr`` and NO ``runs.db``). ``explorer_data`` already
    reads both kinds — the only gap was discovery, so a zarr-only study reported
    ``has_runs: false`` and returned no series.
    """
    study_dir = _studies_dir(ws_root) / slug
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
    p = _studies_dir(ws_root) / slug / "study.yaml"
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
    d = _studies_dir(ws_root)
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if (p / "study.yaml").is_file())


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
    from vivarium_workbench.lib import study_derivations as sd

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


def tool_study_detail(ws_root: Path, slug: str) -> dict[str, Any]:
    """One study's full structured state: narrative + model summary + DERIVED
    verdict/key_metrics/outcomes (computed from runs + graded tests, not authored)
    + findings, graded tests, and decisions still needed."""
    spec = _load_study_yaml(ws_root, slug)
    if spec is None:
        return {"error": f"study not found: {slug!r}", "available": _study_slugs(ws_root)}
    from vivarium_workbench.lib import study_derivations as sd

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
    }


def tool_study_results(ws_root: Path, slug: str, *, max_series: int = 16, points: int = 100) -> dict[str, Any]:
    """A study's results as structured data to visualize: its derived verdict and
    key_metrics, its graded tests, and the recorded run's numeric observable series
    (bounded + downsampled) — the host draws the charts."""
    spec = _load_study_yaml(ws_root, slug)
    if spec is None:
        return {"error": f"study not found: {slug!r}", "available": _study_slugs(ws_root)}
    from vivarium_workbench.lib import study_derivations as sd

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


def tool_run_investigation(
    ws_root: Path, investigation: str, *, steps: "int | None" = None
) -> dict[str, Any]:
    """Run every member study of an investigation (synchronous — this can take a
    while). Returns the per-study run summary."""
    from vivarium_workbench.lib import cli_runs

    body, code = cli_runs.run_investigation(ws_root, investigation, steps=steps)
    if not isinstance(body, dict):
        return {"error": str(body), "code": code}
    if code not in (200, 202):
        return {"error": body.get("error", "run failed"), "code": code}
    return {"investigation": investigation, **body}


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


def tool_discovery_next(
    ws_root: Path, investigation: str, *, goal: "str | None" = None, include_review: bool = True, limit: int = 10
) -> dict[str, Any]:
    """Emit the next typed generation requests for an investigation — the generative
    frontier the engine wants filled. The host (Claude) fills ONE honestly (produce
    its ``produces`` artifact; no fabricated numbers; provided mechanisms only) and
    calls :func:`tool_discovery_apply`. ``goal`` is threaded into each request's
    context to steer generation. ``auto``-gated requests are safe to apply;
    ``review``-gated ones are branch points a human should sanction."""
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
