"""``vwb mcp`` — a local MCP server over a workbench workspace.

The offline/local counterpart to the hosted **viva-mcp** connector (which fronts
compose-api). This one needs no compose-api and no internet: it exposes the local
workspace's catalog and composite-run loop as MCP tools, backed directly by the
in-process lib seams (``catalog`` + ``cli_runs`` + ``composite_run_views``). Use it
as a **backup** when the hosted service is unreachable, or for genuinely offline
and dev work against editable checkouts.

Tool names overlap viva-mcp where the semantics match (``whoami``, ``catalog``,
``list_simulators``, ``run_simulation``/``simulation_status``/``list_simulations``/
``fetch_results``), so a skill or client needs little or no change to fail over.
``list_composites``, ``rerun``, ``export_composite`` and ``install_module`` are local extras: the hosted
service submits a document (so it has no fixed catalog of named composites to
enumerate), and it installs nothing — locally, ``install_module`` adds a curated,
PyPI-only simulator package to the workspace environment mid-session. Two honest
differences from compose-api: runs here are of a **named composite from the local
workspace catalog** (not an arbitrary submitted document — that is the workbench's
model, and what ``/viva:run`` already does, though ``run_simulation`` accepts
``params`` overrides), and there is no remote auth (every run is local and
anonymous). ``list_simulators`` is the local reading of a viva-mcp concept: hosted
it lists remote engines; here it lists the installed process classes.

Beyond the run loop, this also exposes the workbench's **study / investigation /
discovery** surface WITHOUT the FastAPI server — the tool bodies live in
:mod:`vivarium_workbench.lib.mcp_study` and read/write the workspace files
directly (studies, investigations, runs.db, the discovery-engine cycle). They
return structured data (verdicts, graded tests, numeric series, closure/frontier)
for the host to visualize, and expose the discovery engine's generation seam
turn-by-turn (``discovery_next`` emits typed requests, the host fills one,
``discovery_apply`` applies it through the engine's honesty gates).

The tool bodies are plain functions (``tool_*``) so they are unit-tested without
fastmcp; :func:`build_mcp` only wires them onto a FastMCP instance (lazy import,
so the ``mcp`` extra is optional).
"""
from __future__ import annotations

import time
import os
from pathlib import Path
from typing import Any

from vivarium_workbench.lib import mcp_process, mcp_study

_TERMINAL = {"completed", "failed", "cancelled", "orphaned"}


def _workspace_name(ws_root: Path) -> str:
    try:
        import yaml
        data = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8")) or {}
        return str(data.get("name") or ws_root.name)
    except Exception:  # noqa: BLE001 — best effort; never raise from a tool
        return ws_root.name


def _suggested_next(ws_root: Path) -> list[dict[str, Any]]:
    """Concrete next tool calls derived from what the workspace currently holds —
    orientation as *data*, not just the prose playbook. Cheap signals only (study /
    investigation slug globs); never builds the registry or a discovery cycle, so the
    callers (``whoami`` / ``catalog``) stay fast. Each entry names a real tool, and
    carries ``args`` when the useful call needs them. Best-effort: ``[]`` on failure,
    never raises from a tool."""
    try:
        studies = mcp_study._study_slugs(ws_root)
        investigations = mcp_study._investigation_slugs(ws_root)
    except Exception:  # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    if not studies and not investigations:
        # Fresh workspace: the composite-run loop is the way in.
        out.append({"tool": "list_composites", "why": "see what this workspace can run"})
        out.append({"tool": "run_simulation", "why": "run a composite for a few steps, then fetch_results"})
    if studies:
        out.append({
            "tool": "list_studies",
            "why": f"{len(studies)} stud{'y' if len(studies) == 1 else 'ies'} here — review phase and derived verdict",
        })
        out.append({
            "tool": "study_results",
            "args": {"slug": studies[0]},
            "why": "a study's verdict, key metrics and run series to visualize",
        })
    if investigations:
        out.append({
            "tool": "list_investigations",
            "why": f"{len(investigations)} investigation{'' if len(investigations) == 1 else 's'} grouping studies under a question",
        })
        out.append({
            "tool": "discovery_status",
            "args": {"investigation": investigations[0]},
            "why": "read-only discovery readout: closure, next action, open frontier",
        })
    # The playbook is always the fallback anchor.
    out.append({"tool": "orient", "why": "the full playbook and every tool's purpose"})
    return out


def tool_whoami(ws_root: Path) -> dict[str, Any]:
    """Who this server is and what it fronts (a local, anonymous backend), plus
    ``suggested_next`` — concrete tool calls derived from the workspace's current
    state, so a freshly connected client has a grounded starting point."""
    try:
        from vivarium_workbench import __version__ as ver
    except Exception:  # noqa: BLE001
        ver = None
    return {
        "backend": "local-workbench",
        "workspace": _workspace_name(ws_root),
        "workspace_path": str(ws_root),
        "anonymous": True,
        "workbench_version": ver,
        "suggested_next": _suggested_next(ws_root),
    }


def _registry_processes(ws_root: Path) -> list[dict[str, Any]]:
    """The process/step classes registered in this workspace (installed packages +
    the workspace's own), via the shared registry builder. ``[]`` on any failure —
    never raises from a tool."""
    try:
        from vivarium_workbench.lib.registry import build_registry

        reg = build_registry(ws_root)
    except Exception:  # noqa: BLE001 — best effort; a fresh/partial ws may not build
        return []
    procs = reg.get("processes") if isinstance(reg, dict) else None
    return [p for p in (procs or []) if isinstance(p, dict)]


def _classes_by_package(ws_root: Path) -> dict[str, list[str]]:
    """Map each package (``pbg_smoke``) to the process-class names it provides,
    derived from the registry's process addresses (``pbg_smoke.processes.Foo``)."""
    by_pkg: dict[str, list[str]] = {}
    for p in _registry_processes(ws_root):
        addr = str(p.get("address") or "")
        name = p.get("name") or (addr.rsplit(".", 1)[-1] if addr else None)
        pkg = addr.split(".", 1)[0] if addr else ""
        if pkg and name:
            by_pkg.setdefault(pkg, []).append(str(name))
    return {k: sorted(set(v)) for k, v in by_pkg.items()}


def tool_catalog(ws_root: Path) -> dict[str, Any]:
    """The workspace's catalog — the installed modules and the process classes
    they contribute (the viva-mcp ``catalog`` shape). For the *runnable composites*
    and their short names, use :func:`tool_list_composites`; for the process classes
    on their own (the local answer to viva-mcp ``list_simulators``), use
    :func:`tool_list_simulators`."""
    from vivarium_workbench.lib.catalog import build_catalog

    cat = build_catalog(ws_root)
    modules = cat.get("modules", []) or []
    # Registry entries carry no class list; fill each module's classes from the
    # workspace's registered process classes, matched by package (feedback item 7).
    by_pkg = _classes_by_package(ws_root)
    trimmed = []
    for m in modules:
        if not isinstance(m, dict):
            continue
        pkg = str(m.get("package") or m.get("name") or "").replace("-", "_")
        classes = (
            m.get("classes") or m.get("process_classes") or by_pkg.get(pkg) or None
        )
        trimmed.append(
            {
                "name": m.get("name"),
                "package": m.get("package"),
                "installed": m.get("installed"),
                "classes": classes,
            }
        )
    from viva_core import curated_modules

    out: dict[str, Any] = {
        "workspace": _workspace_name(ws_root),
        "modules": trimmed,
        # Curated simulator modules you can add to this workspace with install_module
        # (PyPI-only, so they work even in a sandboxed environment).
        "installable": curated_modules.as_dicts(),
        # Concrete next tool calls given the workspace's current state.
        "suggested_next": _suggested_next(ws_root),
    }
    if cat.get("error"):
        out["error"] = cat["error"]
    return out


def tool_list_simulators(ws_root: Path) -> dict[str, Any]:
    """The local answer to viva-mcp's ``list_simulators``: the process/step classes
    installed in this workspace (the workspace's own package plus declared imports),
    each with its address and its config parameters. Hosted viva-mcp lists remote
    simulation *engines*; locally a "simulator" is an installed process class you can
    compose and run."""
    sims = [
        {
            "name": p.get("name"),
            "address": p.get("address"),
            "kind": p.get("kind"),
            "description": p.get("description"),
            "config_schema": p.get("config_schema"),
            "inputs": p.get("inputs"),
            "outputs": p.get("outputs"),
            "source": p.get("source"),
        }
        for p in _registry_processes(ws_root)
        if not _is_illustration_process(p)
    ]
    return {"workspace": _workspace_name(ws_root), "simulators": sims}


def _is_illustration_process(p: dict) -> bool:
    """A figure/illustration placeholder, not a runnable simulator — hidden from
    list_simulators so the real process classes aren't buried. Catches a
    ``*.paper_figures.*`` address (e.g. spatio_flux's ProcessSchematic / Tests /
    Emitter report figures) and any class a package marks ``kind: illustration``."""
    addr = str(p.get("address") or "").lower()
    kind = str(p.get("kind") or "").lower()
    return ".paper_figures." in addr or kind in {"illustration", "figure"}


def _short_name(composite_id: str) -> str:
    """The bare composite name from a ``<pkg>.composites.<name>`` spec id."""
    if ".composites." in composite_id:
        return composite_id.split(".composites.", 1)[1]
    return composite_id


# JSON-Schema type names a composite parameter's ``type`` field uses, mapped to
# JSON Schema. A @composite_generator declares parameters as ``{name: {type,
# default, choices?, description?}}``; projecting them gives ``run_simulation``'s
# ``params`` a real schema instead of an opaque dict.
_PARAM_JSON_TYPE = {
    "number": "number", "float": "number", "double": "number",
    "integer": "integer", "int": "integer",
    "string": "string", "str": "string",
    "boolean": "boolean", "bool": "boolean",
}


def _params_json_schema(parameters: "dict[str, Any] | None") -> dict[str, Any]:
    """Project a composite's declared parameters into a JSON Schema object, so
    ``run_simulation``'s ``params`` is self-describing (valid keys + types + defaults
    + choices) instead of an opaque dict. A projection of the generator's own
    declaration — no re-derivation."""
    props: dict[str, Any] = {}
    for name, decl in (parameters or {}).items():
        if not isinstance(decl, dict):
            continue
        prop: dict[str, Any] = {}
        json_type = _PARAM_JSON_TYPE.get(str(decl.get("type") or "").lower())
        if json_type:
            prop["type"] = json_type
        choices = decl.get("choices") or decl.get("enum")
        if isinstance(choices, (list, tuple)) and choices:
            prop["enum"] = list(choices)
        if decl.get("description"):
            prop["description"] = decl["description"]
        if decl.get("default") is not None:
            prop["default"] = decl["default"]
        props[name] = prop
    return {"type": "object", "properties": props}


def _list_composites(ws_root: Path) -> tuple[list[dict[str, Any]], str | None]:
    """Every runnable composite visible to the workspace. Each row projects the
    composite's own declaration: ``composite_id`` and ``steps`` are named exactly as
    ``run_simulation`` consumes them (so copying a row into a run needs no renaming —
    the reason the param-alias table exists is this name drift), and ``params_schema``
    is the JSON Schema of its declared ``parameters``. ``id`` and ``default_n_steps``
    remain for back-compat. Returns ``(rows, error)``."""
    from viva_core.composite_lookup import composites_data

    data = composites_data(ws_root)
    rows = [
        {
            # Names projected to match run_simulation's inputs (no re-derivation):
            "composite_id": c.get("id"),
            "steps": c.get("default_n_steps"),
            "params_schema": _params_json_schema(c.get("parameters")),
            # Back-compat duplicates + context:
            "id": c.get("id"),
            "short": _short_name(c.get("id") or ""),
            "name": c.get("name"),
            "module": c.get("module"),
            "workspace_local": c.get("workspace_local"),
            "parameters": c.get("parameters") or {},
            "default_n_steps": c.get("default_n_steps"),
        }
        for c in data.get("composites", [])
        if isinstance(c, dict) and c.get("id")
    ]
    return rows, data.get("error")


def tool_list_composites(ws_root: Path) -> dict[str, Any]:
    """The runnable composites in this workspace. Each row gives ``composite_id``
    and ``steps`` named exactly as ``run_simulation`` consumes them (and ``id`` /
    ``short`` are also accepted), plus ``params_schema`` — the JSON Schema of the
    composite's ``parameters`` — so ``run_simulation(params=...)`` can be filled
    from the row with no re-derivation."""
    rows, error = _list_composites(ws_root)
    out: dict[str, Any] = {"workspace": _workspace_name(ws_root), "composites": rows}
    if error:
        out["error"] = error
    return out


def _resolve_composite_id(ws_root: Path, composite_id: str) -> tuple[str | None, dict | None]:
    """Resolve a bare short name (``lotka-volterra``) to its full dotted spec id
    (``pbg_smoke.composites.lotka-volterra``). A full id (one already containing
    ``.composites.``) passes through untouched. Returns ``(resolved_id, None)`` or
    ``(None, error_dict)`` — the error lists the available names or the clashing
    candidates so the caller can pick."""
    if ".composites." in composite_id:
        return composite_id, None
    rows, _error = _list_composites(ws_root)
    matches = [r for r in rows if r["short"] == composite_id or r["name"] == composite_id]
    # collapse alias rows that resolve to the same spec id
    by_id = {r["id"]: r for r in matches}
    if len(by_id) == 1:
        return next(iter(by_id)), None
    if not by_id:
        available = sorted({r["short"] for r in rows if r["short"]})
        return None, {
            "error": f"composite not found: {composite_id!r}",
            "available": available[:50],
        }
    return None, {
        "error": f"ambiguous composite name {composite_id!r} — use the full id",
        "candidates": sorted(by_id),
    }


EXPORT_COMPOSITE_SCHEMA = "export_composite/v1"


def _export_target(ws_root: Path, resolved: str, path: "str | None") -> Path:
    """Where ``export_composite`` writes: ``path`` or ``.pbg/exports/<name>.pbg``, a ``.pbg`` file inside the
    workspace and outside its ``.git``. Only files under the exports folder are replaced. Raises ``ValueError``."""
    from viva_core.workspace_paths import WorkspacePaths

    exports = (WorkspacePaths.load(ws_root).pbg / "exports").resolve()
    out = Path(path).expanduser() if path else exports / f"{resolved.rsplit('.', 1)[-1]}.pbg"
    out = (out if out.is_absolute() else ws_root / out).resolve()
    if (ws_root not in out.parents or out.suffix != ".pbg"
            or ".git" in (part.lower() for part in out.relative_to(ws_root).parts)):
        raise ValueError(f"path must be a .pbg file inside the workspace {ws_root}; got {out}")
    taken = [p for p in (out, out.with_suffix(".omex")) if p.exists() and exports not in p.parents]
    if taken:
        raise ValueError(f"{taken[0]} already exists; choose another path (only files under {exports} are replaced)")
    return out


def tool_export_composite(
    ws_root: Path, composite: str, path: "str | None" = None, overrides: "dict | None" = None,
) -> dict[str, Any]:
    """Write a composite as the document compose-api runs, without running it.

    ``composite`` is a full dotted id or a unique short name; ``overrides`` are its parameters. ``path`` is a
    ``.pbg`` file inside the workspace (default ``.pbg/exports/<name>.pbg``). Addresses come out as
    ``local:<module>.<Class>``, the only form compose-api accepts. When the composite names files in the
    workspace, they are packed with the document into an ``.omex`` beside it, as a remote run sends them.

    Returns ``{ok, id, path, addresses, files}`` (plus ``warning`` if the run would record nothing). Run ``path``
    with viva-mcp's ``run_simulation`` and the ``environment`` that provides those classes: as ``document_path``
    on a viva-mcp running on this computer; a hosted one takes a ``.pbg``'s text as ``document``."""
    from vivarium_workbench.lib import cli_runs
    from vivarium_workbench.lib.env_worker_pool import get_pool
    from vivarium_workbench.lib.remote_run_compose import ComposeDispatchError, workspace_files, write_upload

    def failed(error: Any, **extra: Any) -> dict[str, Any]:
        return {"schema": EXPORT_COMPOSITE_SCHEMA, "ok": False, "error": error, **extra}

    ws_root = Path(ws_root).resolve()
    get_pool().evict(ws_root)  # a warm worker keeps the composite as first imported; export what the source says now
    resolved, err = _resolve_composite_id(ws_root, composite)
    if err is not None:
        return failed(err.get("error", err), available=err.get("available") or err.get("candidates"))
    try:
        out = _export_target(ws_root, resolved, path)
        body, code = cli_runs.export_composite(ws_root, resolved, overrides=overrides)
        if code != 200:
            return failed(body.get("error", body), id=resolved)
        document, files = workspace_files(body["document"], ws_root)
        out.parent.mkdir(parents=True, exist_ok=True)
        written = write_upload(out, document, files)
    except ComposeDispatchError as e:  # two workspace files one archive cannot hold
        return failed(str(e), id=resolved)
    except (OSError, RuntimeError, ValueError) as e:  # an unusable path: the caller picks another
        return failed(str(e), id=resolved)
    result = {"schema": EXPORT_COMPOSITE_SCHEMA, "ok": True, "id": resolved, "path": str(written),
              "addresses": body["addresses"], "files": sorted(files)}
    if not body["emitters"]:
        result["warning"] = "this composite has no emitter, so a compose-api run of it would record no results"
    return result


def _await_terminal(
    ws_root: Path, run_id: str, started_status: str, *, timeout: float, poll: float
) -> dict[str, Any]:
    """Poll a submitted run to a terminal state (or ``timeout``), returning the
    final status. Shared by run and rerun."""
    deadline = time.monotonic() + float(timeout)
    last: dict[str, Any] = {"run_id": run_id, "status": started_status}
    while time.monotonic() < deadline:
        st = tool_run_status(ws_root, run_id)
        last = st
        if str(st.get("status")) in _TERMINAL:
            return st
        time.sleep(float(poll))
    last["timed_out"] = True
    return last


def tool_run_composite(
    ws_root: Path,
    composite_id: str,
    *,
    steps: int = 5,
    params: dict[str, Any] | None = None,
    wait: bool = False,
    timeout: float = 120.0,
    poll: float = 1.0,
) -> dict[str, Any]:
    """Run a named composite from the workspace catalog.

    ``params`` overrides the composite's declared parameters for this run (e.g.
    ``{"alpha": 1.5}``); see each composite's ``parameters`` in
    :func:`tool_list_composites`. Returns ``{run_id, status, ...}``. Submission is
    detached (``status: "running"``); pass ``wait=True`` to poll to a terminal
    state (up to ``timeout`` seconds) and return the final status.
    """
    from vivarium_workbench.lib import cli_runs

    if not composite_id:
        return {"error": "missing composite_id"}
    resolved, err = _resolve_composite_id(ws_root, composite_id)
    if err is not None:
        return err
    composite_id = resolved  # full dotted spec id
    body, code = cli_runs.run_composite(
        ws_root, composite_id, steps=int(steps), params=dict(params) if params else None
    )
    if code not in (200, 202) or "run_id" not in body:
        return {"error": body.get("error", body), "status_code": code}
    run_id = body["run_id"]
    started = body.get("status", "running")
    if not wait:
        return {"run_id": run_id, "status": started}
    return _await_terminal(ws_root, run_id, started, timeout=timeout, poll=poll)


def tool_run_ensemble(
    ws_root: Path,
    generator: str,
    sweep: dict[str, list] | None = None,
    observable: str = "",
    *,
    reduce: str = "final",
    steps: int = 100,
    interval: float = 1.0,
    executor: str = "serial",
    max_concurrency: int | None = None,
    study_slug: str | None = None,
) -> dict[str, Any]:
    """Sweep a composite over a parameter grid and gather the result.

    A thin wrapper over ``viva_basic_processes.ensemble.run_ensemble``: expand
    ``sweep`` (``{axis: [values]}``) into the cartesian grid of cells, run the
    registered ``@composite_generator`` ``generator`` once per cell with that
    cell's overrides, reduce each cell's ``observable`` series to one value
    (``reduce`` ∈ final/last/first/min/max/mean/sum), and return the grid plus
    its ``value_min``/``value_max``/``value_spread``. ``executor="serial"`` runs
    the cells in-process; ``executor="ray"`` fans them across Ray workers
    (``max_concurrency`` in flight). The primitive is a normal process-bigraph
    entity, so the same sweep also runs as a composite or distributes via Ray
    unchanged — this tool just drives it over MCP.

    ``generator`` is a registered composite-generator id — a full dotted id
    (``pkg.mod.name``) or a unique short name (``list_composites`` short names
    resolve). ``observable`` is a dotted emitter path (e.g. ``parameters.PB``).
    For a SINGLE run with no sweep, use :func:`tool_run_composite`. Returns the
    grid dict, or ``{"error": ...}`` for a missing package, a bad argument, or a
    missing Ray runtime.
    """
    if not generator:
        return {"error": "missing generator (a registered composite-generator id or short name)"}
    if not observable:
        return {"error": "missing observable (a dotted emitter path, e.g. 'parameters.PB')"}
    if not sweep:
        return {
            "error": 'missing or empty sweep; run_ensemble sweeps a composite over a grid '
                     '— pass e.g. {"severity": [0, 1, 3]}. For a single run use run_simulation.'
        }
    try:
        from viva_basic_processes.ensemble import run_ensemble
    except ImportError:
        return {"error": "run_ensemble needs the viva-basic-processes package "
                         "(pip install viva-basic-processes)"}
    # Record the sweep as ONE parent run so it stops vanishing from the runs DB
    # (Phase 0 / P0.2): study-scoped -> the study's runs.db (+ history ledger),
    # else the workspace scratch DB. The grid lives in params_json. Recording is
    # best-effort — a failure to record never blocks the sweep from running.
    run_id, conn = _begin_sweep_run(
        ws_root, generator, sweep, observable,
        reduce=reduce, steps=int(steps), interval=float(interval),
        executor=executor, study_slug=study_slug)
    try:
        result = run_ensemble(
            generator, dict(sweep), observable,
            reduce=reduce, steps=int(steps), interval=float(interval),
            executor=executor, max_concurrency=max_concurrency,
        )
    except (ValueError, RuntimeError) as e:  # bad executor/generator/override, or Ray missing
        _end_sweep_run(conn, run_id, ws_root, int(steps), "failed")
        return {"error": str(e)}
    except Exception:  # any other failure: finalize the row as failed + close the
        _end_sweep_run(conn, run_id, ws_root, int(steps), "failed")  # conn, never
        raise                                                        # leave it 'running'
    status = "failed" if isinstance(result, dict) and result.get("error") else "completed"
    _end_sweep_run(conn, run_id, ws_root, int(steps), status)
    if isinstance(result, dict) and run_id:
        result.setdefault("run_id", run_id)
    return result


def _begin_sweep_run(ws_root, generator, sweep, observable, *, reduce, steps,
                     interval, executor, study_slug):
    """Insert a running parent-run row for a sweep. Returns (run_id, conn) — or
    (None, None) if recording could not start (best-effort)."""
    import time
    import uuid
    from vivarium_workbench.lib import composite_runs as cr
    from viva_core.workspace_paths import WorkspacePaths
    params = {"sweep": dict(sweep or {}), "observable": observable,
              "reduce": reduce, "steps": steps, "interval": interval,
              "executor": executor}
    conn = None
    try:
        wp = WorkspacePaths.load(ws_root)
        db_file = (wp.study_dir(study_slug, must_exist=False) / "runs.db"
                   if study_slug else wp.pbg / "composite-runs.db")
        run_id = "sweep-" + uuid.uuid4().hex[:12]
        manifest = cr.build_run_manifest(
            spec_id=generator, params=params, n_steps=steps, emitter="ensemble",
            emit_paths=[], runtime={}, origin="local", ws_root=Path(ws_root),
            study=study_slug)
        conn = cr.connect(db_file)
        cr.save_metadata(conn, spec_id=generator, run_id=run_id, params=params,
                         label="sweep", started_at=time.time(), n_steps=steps,
                         workspace=Path(ws_root), study_slug=study_slug,
                         manifest=manifest)
        return run_id, conn
    except Exception:  # noqa: BLE001 — recording is best-effort, never blocks a sweep
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        return None, None


def _end_sweep_run(conn, run_id, ws_root, steps, status):
    """Finalize + close a sweep's parent-run row (best-effort)."""
    if conn is None or not run_id:
        return
    from vivarium_workbench.lib import composite_runs as cr
    try:
        cr.complete_metadata(conn, run_id=run_id, n_steps=steps, status=status,
                             workspace=Path(ws_root))
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def tool_rerun(
    ws_root: Path,
    run_id: str,
    *,
    steps: int | None = None,
    params: dict[str, Any] | None = None,
    wait: bool = False,
    timeout: float = 120.0,
    poll: float = 1.0,
) -> dict[str, Any]:
    """Rerun a previous run, optionally changing parameters.

    Replays the recorded composite + parameters of ``run_id``; ``params`` is merged
    over them (so ``{"alpha": 1.5}`` changes just that one), and ``steps`` overrides
    the recorded step count. Like :func:`tool_run_composite`, ``wait=True`` polls to
    a terminal state. Returns ``{run_id, status, ...}`` for the NEW run.
    """
    from vivarium_workbench.lib import cli_runs

    if not run_id:
        return {"error": "missing run_id"}
    body, code = cli_runs.rerun(
        ws_root, run_id, steps=steps, params=dict(params) if params else None
    )
    if code not in (200, 202) or "run_id" not in body:
        return {"error": body.get("error", body), "status_code": code, "source_run_id": run_id}
    new_run_id = body["run_id"]
    started = body.get("status", "running")
    if not wait:
        return {"run_id": new_run_id, "status": started, "source_run_id": run_id}
    out = _await_terminal(ws_root, new_run_id, started, timeout=timeout, poll=poll)
    out.setdefault("source_run_id", run_id)
    return out


def tool_run_status(ws_root: Path, run_id: str) -> dict[str, Any]:
    """Poll a composite run's status (and, when complete, its viz/downloadable flags).

    For a spatial run, also carries ``history_rows`` / ``latest_step`` /
    ``has_spatial`` / ``spatial_fields`` so a caller can poll how far a spatial
    render has progressed and which 2-D fields are available for ``fetch_frames``
    / ``render_movie`` (field-test rec #5).
    """
    from vivarium_workbench.lib.composite_run_views import build_composite_run_status

    if not run_id:
        return {"error": "missing run_id"}
    body, code = build_composite_run_status(ws_root, run_id)
    if code != 200:
        return {"error": body.get("error", body), "status_code": code, "run_id": run_id}
    try:
        from vivarium_workbench.lib import spatial_frames

        prog = spatial_frames.frame_progress(ws_root, run_id)
        if prog:
            body = {**body, **prog}
    except Exception:  # noqa: BLE001 — never raise from a tool
        pass
    # Turn the opaque schema conflict a common wiring mistake trips (a store wired as
    # both a maybe[...] input and an overwrite[...] output of one process — the
    # TelluriumProcess.species case) into an actionable hint, so a failed run points
    # at the fix instead of a bare "cannot resolve two different wrappings".
    err = str(body.get("error") or "").lower()
    if "two different wrappings" in err or ("maybe" in err and "overwrite" in err):
        body = {**body, "wiring_hint": (
            "a store looks wired as BOTH an input (a maybe[...] read-back) and an "
            "output (an overwrite[...] write) of the same process, which the schema "
            "cannot merge. Wire only the output to that store (drop the input wire), "
            "or make the two ports' types compatible."
        )}
    return body


def _extract_frames(ws_root, run_id, **kwargs):
    from viva_core.recorded_investigation import RecordedWorkspace, is_recorded_workspace
    from vivarium_workbench.lib import spatial_frames
    if is_recorded_workspace(ws_root):
        import numpy as np
        result = RecordedWorkspace(ws_root).field_frames(run_id, **kwargs)
        for item in result["fields"].values():
            item["grids"] = [np.asarray(grid) for grid in item["grids"]]
        return result
    return spatial_frames.extract_field_frames(ws_root, run_id, **kwargs)


def tool_fetch_frames(
    ws_root: Path,
    run_id: str,
    *,
    field: "str | None" = None,
    stride: int = 1,
    max_frames: int = 24,
) -> dict[str, Any]:
    """Fetch a spatial run's captured 2-D lattice/field frames.

    Reads the frames already persisted in the run store (the loom's per-tick
    SQLite history — no re-run, no capture process), groups them by field store
    path, and writes them to a compact ``.npz`` artifact
    (``.pbg/frames/<run_id>/frames.npz``). The payload lists the available fields
    with their shape, kept steps, and the artifact path; a *small* lattice's
    grids are also inlined as nested lists (bounded by ``INLINE_CELL_BUDGET``) —
    a large one is returned by artifact path only, never a giant blob here.

    ``field`` selects one field by full dotted path or leaf name (all when
    omitted); ``stride`` thins the raw ticks; ``max_frames`` caps how many
    evenly-spaced frames are returned (first + last kept).
    """
    from vivarium_workbench.lib import spatial_frames

    if not run_id:
        return {"error": "missing run_id"}
    ext = _extract_frames(
        ws_root, run_id, field=field, stride=stride, max_frames=max_frames
    )
    fields = ext.get("fields") or {}
    out: dict[str, Any] = {"run_id": run_id}
    if not fields:
        return {**out, "fields": [], "note": ext.get("note", "no field frames")}
    artifact = spatial_frames.write_npz(ws_root, run_id, fields)
    rows = []
    for fpath, info in fields.items():
        ny, nx = info["shape"]
        row: dict[str, Any] = {
            "path": fpath,
            "shape": info["shape"],
            "n_frames": len(info["grids"]),
            "steps": info["steps"],
        }
        if ny * nx <= spatial_frames.INLINE_CELL_BUDGET:
            row["grids"] = [g.tolist() for g in info["grids"]]
        else:
            row["note"] = "lattice too large to inline; read it from artifact_path"
        rows.append(row)
    return {**out, "fields": rows, "artifact_path": str(artifact)}


def tool_render_movie(
    ws_root: Path,
    run_id: str,
    *,
    field: "str | None" = None,
    fmt: str = "flipbook",
    fps: int = 4,
    max_frames: int = 24,
) -> dict[str, Any]:
    """Assemble a spatial run's field frames into an animation artifact.

    ``fmt="flipbook"`` (default) writes a self-contained HTML flipbook — frames
    embedded, drawn to a <canvas> with a viridis colormap and a play/scrub
    control, no network or dependency (the role viva-cpm/viva-mcp's flipbook
    plays). ``fmt="gif"`` writes an animated GIF via matplotlib + imageio and
    needs the ``[viz]`` extra; without it the tool returns an actionable note and
    the flipbook as a fallback. Returns the artifact path(s).
    """
    from vivarium_workbench.lib import spatial_frames

    if not run_id:
        return {"error": "missing run_id"}
    ext = _extract_frames(
        ws_root, run_id, field=field, max_frames=max_frames
    )
    fields = ext.get("fields") or {}
    if not fields:
        return {"run_id": run_id, "artifacts": [], "note": ext.get("note", "no field frames")}
    out_dir = spatial_frames._frames_dir(ws_root, run_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts: list[dict[str, Any]] = []
    note: "str | None" = None
    want_gif = str(fmt).lower() == "gif"
    for fpath, info in fields.items():
        leaf = fpath.split(".")[-1]
        if want_gif:
            gif_path = out_dir / f"{leaf}.gif"
            try:
                spatial_frames._write_gif(gif_path, info, field_path=fpath, fps=fps)
                artifacts.append({"path": fpath, "format": "gif", "artifact_path": str(gif_path)})
                continue
            except ImportError:
                note = (
                    "the 'gif' format needs the [viz] extra "
                    "(pip install 'vivarium-workbench[viz]'); wrote a flipbook instead"
                )
        html_path = out_dir / f"{leaf}.html"
        html_path.write_text(
            spatial_frames._flipbook_html(run_id, fpath, info), encoding="utf-8"
        )
        artifacts.append({"path": fpath, "format": "flipbook", "artifact_path": str(html_path)})
    result: dict[str, Any] = {"run_id": run_id, "artifacts": artifacts}
    if note:
        result["note"] = note
    return result


def tool_list_runs(ws_root: Path) -> dict[str, Any]:
    """Recent local runs in this workspace."""
    from viva_core.recorded_investigation import RecordedWorkspace, is_recorded_workspace
    if is_recorded_workspace(ws_root):
        return RecordedWorkspace(ws_root).list_runs()

    from vivarium_workbench.lib.explorer_data import list_runs

    try:
        runs = list_runs(ws_root)
    except Exception as e:  # noqa: BLE001 — a fresh workspace may have no runs db
        return {"runs": [], "note": f"{type(e).__name__}: {e}"}
    return {"runs": runs}


def tool_fetch_results(
    ws_root: Path,
    run_id: str,
    *,
    max_series: int = 16,
    points: int = 50,
    include_viz: bool = False,
) -> dict[str, Any]:
    """Fetch a run's emitted results: the observable catalog plus a bounded,
    downsampled trajectory for its scalar leaves.

    This is the local counterpart to viva-mcp's ``fetch_results`` — it completes
    the run loop (run → status → fetch). The payload is bounded on purpose (an MCP
    result, not a bulk export): ``observables`` is capped and each series is
    subsampled to ``points`` points. Full arrays stay in the run's downloadable
    artifact, never inlined here.
    """
    from viva_core.recorded_investigation import RecordedWorkspace, is_recorded_workspace
    if is_recorded_workspace(ws_root):
        return RecordedWorkspace(ws_root).fetch_results(run_id, max_series, points)

    from vivarium_workbench.lib import explorer_data
    from viva_core.workspace_paths import WorkspacePaths

    if not run_id:
        return {"error": "missing run_id"}
    status = tool_run_status(ws_root, run_id)
    out: dict[str, Any] = {"run_id": run_id, "status": status.get("status")}
    # Surface the run's figure(s) here too, so a DETACHED run (fetched later) gets
    # the chart that only wait=True used to return (feedback item 3).
    # F5 (Claude-Science field report): viz_html is a full Plotly HTML page (CDN script +
    # every point) that dominated a run's output and burns agent context. Off by default on
    # the connector/--json path; figures are drawn from the numeric series in a recorded
    # cell. Pass include_viz=true (or open the dashboard) to get the embedded chart.
    if include_viz and status.get("viz_html"):
        out["viz_html"] = status["viz_html"]
    if "error" in status:
        return {**out, **status}
    # Resolve the run's output store (a workspace may relocate .pbg). Try the sqlite
    # loom (composite-runs.db) FIRST, then the run's own directory. A run that went
    # through the XArray/parquet emitter writes its time series to
    # .pbg/runs/<run_id>/ (a store.zarr or *.pq), NOT into composite-runs.db — so
    # reading only the db returned an empty catalog for a completed run (its whole
    # series was on disk, just in a store fetch_results didn't look at).
    # explorer_data's _resolve_run_source auto-detects sqlite / zarr / parquet from
    # the path, so pointing it at the run dir reads whichever store the run wrote.
    paths = WorkspacePaths.load(ws_root)
    db = paths.pbg / "composite-runs.db"
    run_dir = paths.pbg / "runs" / run_id
    # Study histories live in the owning study's DB, not the scratch DB.
    from vivarium_workbench.lib.cli_runs import find_run
    owning_db, meta = find_run(ws_root, run_id)
    sources = list(dict.fromkeys(p for p in (Path(owning_db) if owning_db else db, run_dir) if p.exists()))
    if meta and meta.get("manifest_json"):
        import json
        try:
            manifest = json.loads(meta["manifest_json"]) or {}
        except (TypeError, ValueError):
            manifest = {}
        if isinstance(manifest, dict) and manifest.get("read_only"):
            out["recorded_provenance"] = manifest.get("provenance")
            out["read_only"] = True
    if not sources:
        return {**out, "observables": [], "note": "no run output on disk"}
    last_note = "no observables found in the run's store"
    for src in sources:
        try:
            cats = explorer_data.list_observables(
                str(src), run_id=run_id, workspace=ws_root
            ).get("categories", {})
        except Exception as e:  # noqa: BLE001 — never raise from a tool; try the next source
            last_note = f"{type(e).__name__}: {e}"
            continue
        leaves = [
            leaf
            for items in cats.values() if isinstance(items, list)
            for leaf in items if isinstance(leaf, dict) and leaf.get("path")
        ]
        if not leaves:
            continue  # empty here (e.g. a zarr run leaves composite-runs.db seriesless) — fall through
        out["observables"] = [{"path": leaf["path"], "kind": leaf.get("kind")} for leaf in leaves[:200]]
        scalar_paths = [leaf["path"] for leaf in leaves if leaf.get("kind") == "scalar"][: int(max_series)]
        if scalar_paths:
            try:
                got = explorer_data.get_series(
                    str(src), [(p, None) for p in scalar_paths],
                    subsample=int(points), run_id=run_id, workspace=ws_root,
                )
                out["time"] = got.get("time", [])
                out["series"] = got.get("series", {})
            except Exception as e:  # noqa: BLE001 — series are best-effort
                out["note"] = f"series unavailable: {type(e).__name__}: {e}"
        return out
    return {**out, "observables": [], "note": last_note}


#: The tool surface, as ``name -> (callable, description)``. One source of truth
#: for both :func:`build_mcp` and the tests.
def _invalidate_registry(ws_root: Path) -> None:
    """Best-effort: drop the cached registry/catalog so a freshly installed package's
    process classes are discovered by the next ``catalog`` / ``list_simulators``."""
    try:
        from vivarium_workbench.lib.registry import clear_registry_cache

        clear_registry_cache(ws_root)
    except Exception:  # noqa: BLE001 — best effort
        pass
    try:
        from vivarium_workbench.lib.catalog import clear_catalog_probe_cache

        clear_catalog_probe_cache(ws_root)
    except Exception:  # noqa: BLE001 — best effort
        pass


def _pypi_requires_python(dist: str, version: str) -> "str | None":
    """Best-effort: the ``Requires-Python`` of ``dist==version`` on PyPI, or None.

    Looked up only when an install already failed (no happy-path cost, and the
    connector could reach PyPI to attempt the install in the first place)."""
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{dist}/{version}/json", timeout=15) as r:
            return (json.load(r).get("info") or {}).get("requires_python") or None
    except Exception:  # noqa: BLE001 — best-effort; fall back to the raw install error
        return None


def tool_install_module(ws_root: Path, name: str, *, timeout: float = 600.0) -> dict[str, Any]:
    """Install a **curated** simulator module into the running workspace environment.

    Gated to the known PyPI-installable set (:mod:`curated_modules`): ``name`` is a
    key (``cpm``) or a dist (``viva-cpm``), or ``all`` for every curated module;
    anything else is refused with the available list. Each module installs at its
    reviewed version from PyPI through :func:`curated_modules.install`, which ignores
    uv config files and index environment variables, so neither the name nor the
    workspace can choose what is downloaded. These modules resolve from PyPI alone,
    so this works even in a sandbox where the git-based ``viva:catalog`` install
    cannot reach a repo. On success the package's processes and composites are
    importable in the environment (wrap/compose them with ``/viva:model``); they
    appear in ``list_simulators`` / ``catalog`` once a composite in this workspace
    imports the package."""
    import shutil
    import subprocess
    import sys

    from viva_core import curated_modules

    mods, _unknown = curated_modules.resolve([name])
    if not mods:
        return {
            "ok": False,
            "error": f"not a curated, installable module: {name!r}",
            "installable": curated_modules.as_dicts(),
        }
    dists = ", ".join(m.dist for m in mods)
    if shutil.which("uv") is None:
        return {
            "ok": False,
            "error": "uv is not on PATH — install manually: pip install "
            + " ".join(curated_modules.requirement(m) for m in mods),
            "module": dists,
        }
    try:
        proc = curated_modules.install(mods, sys.executable, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"install timed out after {timeout:.0f}s", "module": dists}
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout or "").strip().splitlines()[-8:])
        out: dict[str, Any] = {"ok": False, "error": "install failed", "module": dists, "detail": tail}
        # A Python-version incompatibility surfaces as an opaque "no matching
        # distribution found" from pip, or uv's "the current Python version ... does
        # not satisfy" (the spatio-flux-on-3.13 case). Name the real cause so Claude
        # can relay a next step instead of a dead-end error. Only a module the error
        # names is blamed (with `all`, the others may well fit this Python).
        low = tail.lower()
        if any(k in low for k in (
            "no matching distribution", "requires-python", "requires python", "current python version",
        )):
            pyv = ".".join(map(str, sys.version_info[:3]))
            for m in (m for m in mods if m.dist in tail):
                rp = _pypi_requires_python(m.dist, m.version)
                if rp:
                    out["error"] = f"{m.dist} needs Python {rp}, but this environment is Python {pyv}"
                    out["hint"] = (
                        f"recreate the workspace venv with a Python that satisfies {rp} "
                        f"(e.g. `uv venv --python <version>`), then install {m.dist} there"
                    )
                    break
        return out
    _invalidate_registry(ws_root)
    result = {
        "ok": True,
        "module": dists,
        "key": ", ".join(m.key for m in mods),
        "summary": "; ".join(m.summary for m in mods),
        "installed": [curated_modules.requirement(m) for m in mods],
        "env": sys.prefix,
        "message": (
            f"installed {dists} into {sys.prefix} — their processes and composites "
            "are now importable (wrap/compose them with /viva:model). They appear in "
            "list_simulators once a composite in this workspace imports them."
        ),
    }
    # A connector launched via the portable `uv run --with` .mcp.json runs in a
    # throwaway env, so the install lands there and is gone on the next restart.
    # Say so honestly rather than report a success the user cannot see persist.
    _prefix = sys.prefix.replace("\\", "/")
    if "/environments-v" in _prefix or "/.cache/uv/" in _prefix or "/uv/environments" in _prefix:
        result["warning"] = (
            "this connector is running in an ephemeral `uv run --with` environment, so "
            "this install will NOT persist across restarts. Point the workspace's "
            ".mcp.json at a persistent venv (as `vwb local init` does), or run "
            "`pip install " + " ".join(result["installed"]) + "` into that venv."
        )
    return result


INSTRUCTIONS = """\
viva-local fronts a local process-bigraph workspace. Recorded external investigations can be imported with the recorded_investigation CLI. Use investigation_detail and discovery_status to distinguish an archived cycle from live engine state; use list_simulations, fetch_results and fetch_frames to inspect its original runs. Recorded snapshots are not executable. Everything is tracked in the \
workspace's own files — no internet, no dashboard, no auth. Results come back as \
STRUCTURED DATA (numeric series, derived verdicts, graded tests); compose your own \
charts from them rather than expecting rendered HTML.

Three ways to work, smallest first:

1. Run a composite (quickest smoke of a model):
   list_composites -> run_simulation(composite_id, params={...}, steps=N, wait=true) \
-> fetch_results(run_id). fetch_results is downsampled to `points`; the full \
trajectory stays in the run's db.

2. Studies & investigations (a tracked campaign):
   list_studies / study_detail / study_results (derived verdict + key_metrics + \
graded tests + numeric series) · run_study(study, variant=, params=, steps=) · \
investigations: list_investigations / investigation_detail / run_investigation.

3. Discovery loop (engine-guided, honest):
   discovery_status -> discovery_next (emits typed requests) -> fill exactly ONE \
honestly (its `produces` artifact; no fabricated numbers; use only provided \
mechanisms; interpretation is not evidence) -> discovery_apply (the engine's \
honesty gates protect measured fields).

Add simulators with install_module(name) for curated PyPI packages; a package \
appears in list_simulators once a workspace composite imports it. Lost? call \
`orient` for this playbook, or `whoami` / `catalog` for current state."""


def tool_orient(ws_root: Path) -> dict[str, Any]:
    """The playbook for driving this workspace: the three workflows (run a composite;
    studies/investigations; the discovery loop), the discovery honesty rules, and
    every tool with its one-line purpose. Call first if unsure how to proceed — the
    same text is the server's MCP ``instructions``."""
    who = tool_whoami(ws_root)
    from viva_core.recorded_investigation import is_recorded_workspace
    from viva_core.connector_capabilities import capability_report
    recorded = is_recorded_workspace(ws_root)
    return {
        "workspace": who.get("workspace"),
        "recorded_snapshot": recorded,
        "capabilities": capability_report(backend="local", recorded_root=ws_root, live_workspace=True),
        "playbook": INSTRUCTIONS,
        "tools": {name: desc for name, (_fn, desc) in TOOLS.items()},
    }


def tool_component_card(ws_root: Path, component: str) -> dict[str, Any]:
    """One process/step's component card: what it models, its I/O ports + config
    schema, an example composite that uses it, and its version + git-sha — one
    structured shape (``component_card/v1``) from this workspace's registry.
    ``component`` is a process name or address (as ``list_simulators`` gives).
    The host renders the returned shape as a card."""
    from vivarium_workbench.lib import component_card as _cc
    return _cc.build_component_card(ws_root, component)


# Curated worked examples — one concrete, copyable call per param-taking tool. The
# parameter schema (and help's `parameters`) gives the shape; the example gives a
# realistic invocation, the detail a bare tool listing omits (§F8 of the UX report).
_TOOL_EXAMPLES: "dict[str, dict[str, Any]]" = {
    "component_card": {"component": "TelluriumProcess"},
    "describe_process": {"process": "TelluriumProcess"},
    "test_process": {"process": "TelluriumProcess"},
    "validate_config": {"process": "TelluriumProcess", "config": {"dt": 0.1}},
    "run_process": {"process": "LotkaVolterraProcess", "inputs": {"prey": 10.0, "predator": 5.0}},
    "check_wiring": {"process": "LotkaVolterraProcess", "provided": {"inputs": {"prey": "float", "predator": "float"}, "outputs": {"prey": "float", "predator": "float"}}},
    "check_composite": {"composite": "lotka-volterra"},
    "export_composite": {"composite": "lotka-volterra", "path": "exports/lotka-volterra.pbg"},
    "install_module": {"name": "viva-cobra"},
    "run_simulation": {"composite_id": "repressilator", "steps": 60, "params": {"hill_n": 3.0}},
    "run_ensemble": {"generator": "repressilator", "sweep": {"hill_n": [1.0, 2.0, 3.0]}, "observable": "TF1", "reduce": "max", "steps": 60, "interval": 1.0},
    "rerun": {"run_id": "<id from list_simulations>", "params": {"hill_n": 1.0}},
    "simulation_status": {"run_id": "<id from run_simulation>"},
    "fetch_results": {"run_id": "<a completed run id>"},
    "fetch_frames": {"run_id": "<a spatial run id, e.g. a cell_sorting run>"},
    "render_movie": {"run_id": "<a spatial run id>", "fmt": "html"},
    "study_detail": {"slug": "<study-slug from list_studies>"},
    "study_results": {"slug": "<study-slug>"},
    "study_audit": {"slug": "<study-slug from list_studies>"},
    "study_figures": {"slug": "<study-slug>"},
    "fetch_figure": {"study": "<study-slug>", "key": "<figure key from study_figures / latest_figure>"},
    "investigation_detail": {"slug": "<slug from list_investigations>"},
    "create_investigation": {"name": "glucose-limitation", "question": "Does growth rate track glucose availability?"},
    "create_study": {"name": "glucose-dose-response", "question": "How does growth rate depend on glucose?", "source": "pkg.composites.monod"},
    "run_study": {"study": "<study-slug>", "steps": 100},
    "run_investigation": {"investigation": "<investigation-slug>"},
    "job_status": {"job_id": "<the job_id run_investigation returned>"},
    "discovery_drive": {"investigation": "<slug from list_investigations>", "budget": {"generation_calls": 3}},
    "discovery_apply": {"result": {"<kind>": "a host-filled generation result from discovery_next"}},
}


def _help_default(value: Any) -> Any:
    """A JSON-friendly rendering of a parameter default for help output."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def tool_help(ws_root: Path, tool: "str | None" = None) -> dict[str, Any]:
    """Per-tool usage. With no ``tool``: every tool with its one-line purpose (the
    index — same map as ``orient``). With ``tool=<name>``: that tool's parameters
    (name, whether required, default, and any alias names it also accepts) plus a
    worked example call — the concrete, copyable invocation a bare tool schema
    leaves out. E.g. ``vwb mcp call help tool=run_simulation``."""
    import inspect

    if not tool:
        return {
            "tools": {name: desc for name, (_fn, desc) in TOOLS.items()},
            "hint": "call help with tool=<name> for that tool's parameters and a worked example",
        }
    entry = TOOLS.get(tool)
    if entry is None:
        return {"error": f"unknown tool {tool!r}", "tools": list(TOOLS)}
    fn, desc = entry
    # canonical parameter name -> the alias names a caller may use instead
    canon_aliases: dict[str, list[str]] = {}
    for alias, canon in _TOOL_PARAM_ALIASES.get(tool, {}).items():
        canon_aliases.setdefault(canon, []).append(alias)
    parameters = []
    for pname, p in inspect.signature(fn).parameters.items():
        if pname in ("ws_root", "self") or p.kind in (
                inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        required = p.default is inspect.Parameter.empty
        parameters.append({
            "name": pname,
            "required": required,
            "default": None if required else _help_default(p.default),
            "also_accepts": canon_aliases.get(pname, []),
        })
    return {
        "tool": tool,
        "purpose": desc,
        "parameters": parameters,
        "example": {"tool": tool, "params": _TOOL_EXAMPLES.get(tool, {})},
    }


TOOLS = {
    "orient": (tool_orient, "The playbook for this workspace: the three workflows, the discovery honesty rules, and every tool's purpose. Call first if unsure."),
    "help": (tool_help, "Per-tool usage: a tool's parameters (+ accepted aliases) and a worked example call. With no tool, the tool index."),
    "whoami": (tool_whoami, "Who this server fronts (a local, anonymous workbench backend) plus suggested_next: state-derived next tool calls."),
    "catalog": (tool_catalog, "The workspace catalog: installed modules, their process classes, and the curated modules you can install."),
    "list_composites": (tool_list_composites, "The runnable composites, each with its full id, short name and declared parameters."),
    "list_simulators": (tool_list_simulators, "The installed process classes (the local answer to viva-mcp's list_simulators)."),
    "component_card": (tool_component_card, "One process/step's component card: what it models, I/O ports, config schema, an example composite, and version."),
    "describe_process": (mcp_process.tool_describe_process, "One process/step's typed interface + contract: ports projected to JSON Schema, config schema, and a contract block (type-completeness, typed/untyped ports, declared contract). The typed unit for wiring into a composite."),
    "test_process": (mcp_process.tool_test_process, "The contract test for one process/step: static type-conformance of its declared interface (declares ports, every port typed, config projects). Returns ok + checks + issues."),
    "run_process": (mcp_process.tool_run_process, "Call one process/step once (seed inputs, run a single update) and validate its I/O against the typed face. Returns outputs + a type-conformance report. Runs in the isolated env-worker."),
    "contract_report": (mcp_process.tool_contract_report, "Run the contract test across EVERY process/step in the workspace and roll up to one pass/fail — the same check a workspace's CI gate (vwb test-contracts) runs."),
    "check_wiring": (mcp_process.tool_check_wiring, "Validate a proposed wiring of one process against its typed face (the composition law): every required port must be provided at a resolvable type. Returns a per-port report + overall ok."),
    "check_composite": (mcp_process.tool_check_composite, "Type-check a whole composite's wiring before running it: the per-process contract roll-up + the inter-process wiring audit (ports sharing a store must resolve) + the per-store coupling surface (resolved guarantees + advisory shift obligations). Returns {ok, status, wiring, coupling, issues}."),
    "validate_config": (mcp_process.tool_validate_config, "Pre-runtime config check: run a process's own design-by-contract config_requires against a candidate config BEFORE a run — returns {ok, findings} fail-loud (ok:None + notice when the process declares no config contract). The same guarantee local build gives, over MCP."),
    "export_composite": (tool_export_composite, "Write a composite as the document compose-api runs, without running it (then run it with viva-mcp). Returns {ok, id, path, addresses, files}."),
    "install_module": (tool_install_module, "Install a curated simulator module (PyPI-only) into the workspace environment."),
    "run_simulation": (tool_run_composite, "Run a composite by full id or short name, with optional params overrides (wait=True to block)."),
    "run_ensemble": (tool_run_ensemble, "Sweep a composite over a parameter grid (serial or Ray) and gather the reduced observable per cell + min/max/spread."),
    "rerun": (tool_rerun, "Rerun a previous run, optionally changing parameters."),
    "simulation_status": (tool_run_status, "Poll a composite run's status."),
    "list_simulations": (tool_list_runs, "Recent local runs in this workspace."),
    "fetch_results": (tool_fetch_results, "A completed run's emitted observables, figure, and a bounded downsampled trajectory."),
    "fetch_frames": (tool_fetch_frames, "A spatial run's captured 2-D field frames (from the run store), grouped by field, written to a .npz artifact; small lattices inlined."),
    "render_movie": (tool_render_movie, "Assemble a spatial run's field frames into an animation artifact: a self-contained HTML flipbook (default) or a GIF (fmt=gif, needs the [viz] extra)."),
    # Study / investigation / discovery — structured data over the workspace files,
    # no workbench server (lib/mcp_study). The host composes its own visualization.
    "list_studies": (mcp_study.tool_list_studies, "The studies in this workspace with their phase and derived verdict."),
    "study_detail": (mcp_study.tool_study_detail, "One study's structured state: narrative, model, derived verdict/metrics, graded tests, findings."),
    "study_results": (mcp_study.tool_study_results, "A study's results to visualize: verdict, key_metrics, graded tests, and numeric run series."),
    "study_audit": (mcp_study.tool_study_audit, "A study's assurance layer (the Audit tab): the rigor scorecard, the L0–L5 reproducibility contract, and test-sufficiency."),
    "study_figures": (mcp_study.tool_study_figures, "A study's figures as metadata (title, caption, interpretation, source) — the Visualizations tab, minus the heavy image bytes."),
    "fetch_figure": (mcp_study.tool_fetch_figure, "One study figure by key — the full image bytes (SVG text or img) for display; study_figures/latest_figure give the key."),
    "study_sections": (mcp_study.tool_study_sections, "The Study-view section registry: section -> canonical label, the data it holds, and the MCP tool that serves it. The one taxonomy the tabs/bundle/tools share."),
    "list_investigations": (mcp_study.tool_list_investigations, "The investigations in this workspace with their status and verdict."),
    "investigation_detail": (mcp_study.tool_investigation_detail, "One investigation: members, acceptance roll-up, executive verdict, and machine-checked closure."),
    "create_investigation": (mcp_study.tool_create_investigation, "Create a new investigation (scaffold investigations/<name>/investigation.yaml) — the connector's first authoring tool."),
    "create_study": (mcp_study.tool_create_study, "Create a new study directly (schema-valid studies/<name>/study.yaml via the v4 scaffold) — the direct 'make this study now' authoring tool."),
    "run_study": (mcp_study.tool_run_study, "Run a study's baseline or a variant (params/steps overrides); results land in the study's runs.db."),
    "run_investigation": (mcp_study.tool_run_investigation, "Run an investigation's member studies — async (returns a job_id to poll) for a v3 investigation, sync for legacy v2."),
    "job_status": (mcp_study.tool_job_status, "Poll an async run job (the job_id run_investigation returns) — per-study items + statuses; no job_id lists recent jobs."),
    "discovery_status": (mcp_study.tool_discovery_status, "Read-only discovery readout: closure, next action, open frontier, suggestions."),
    "discovery_progress": (mcp_study.tool_discovery_progress, "Render-ready progress IN ONE CALL: closure + frontier (by stage) + ready/needs-OK split, and a per-study verdict/key-metric/latest-figure table with planned/running/done counts. For a chat checkpoint or a live panel."),
    "discovery_drive": (mcp_study.tool_discovery_drive, "Drive the discovery loop from chat: closure + the next requests to fill (ready vs human-sanction) + how to continue."),
    "discovery_next": (mcp_study.tool_discovery_next, "Emit the next typed generation requests for the host to fill honestly."),
    "discovery_apply": (mcp_study.tool_discovery_apply, "Apply a host-filled generation result through the engine's honesty gates."),
}


def tool_names() -> list[str]:
    """The names of every tool this server exposes."""
    return list(TOOLS)


# Parameter names Claude is likely to GUESS from another tool's output, mapped to
# each tool's canonical name. Claude copies a field from one tool's result into the
# next call, so a mismatch (`list_composites` gives `id`/`default_n_steps`; `catalog`
# gives `key`) made its first call fail every time. Accepting the guesses as aliases
# turns those dead-ends into a landing call. Canonical names are unchanged.
_TOOL_PARAM_ALIASES: dict[str, dict[str, str]] = {
    "run_simulation": {"composite": "composite_id", "id": "composite_id",
                       "n_steps": "steps", "default_n_steps": "steps"},
    "run_ensemble": {"composite_id": "generator", "composite": "generator", "id": "generator"},
    # F4 (Claude-Science field report): check_composite's canonical is `composite`, so a
    # caller guessing composite_id/id (what run_simulation + list_composites use) failed
    # every time. Accept all three on every composite-taking tool — a consistency test
    # (test_composite_arg_aliases_are_uniform) enforces it for any future tool.
    "check_composite": {"composite_id": "composite", "id": "composite"},
    "export_composite": {"composite_id": "composite", "id": "composite"},
    "install_module": {"key": "name", "module": "name"},
}


def _apply_param_aliases(tool: str, params: dict[str, Any]) -> dict[str, Any]:
    """Rewrite a tool's alias params to its canonical names (alias wins only when
    the canonical key is absent, so an explicit canonical value is never clobbered)."""
    amap = _TOOL_PARAM_ALIASES.get(tool)
    if not amap:
        return params
    out = dict(params)
    for alias, canon in amap.items():
        if alias in out:
            v = out.pop(alias)  # always drop the alias (else it errors as an unknown arg)
            if canon not in out:  # but an explicit canonical value wins
                out[canon] = v
    return out


def call_tool(ws_root: Path, name: str, params: "dict[str, Any] | None" = None) -> dict[str, Any]:
    """Invoke a tool by name in-process, the same function the MCP server wraps.

    This is what ``vwb mcp call`` uses: a direct call needs neither fastmcp nor a
    running server, so a workspace can be driven from the CLI, a cell or a test
    without the ``mcp`` extra. Raises ``KeyError`` for an unknown tool; argument
    errors surface as the tool function's own ``TypeError``."""
    entry = TOOLS.get(name)
    if entry is None:
        raise KeyError(name)
    fn = entry[0]
    params = _apply_param_aliases(name, dict(params or {}))
    return fn(Path(ws_root).expanduser().resolve(), **params)


def build_mcp(ws_root: Path, *, experiment_executor=None):
    """Build the FastMCP server bound to ``ws_root``. Lazy-imports fastmcp so the
    ``mcp`` extra stays optional; raises a clear error if it is missing."""
    ws_root = Path(ws_root).expanduser().resolve()
    try:
        from fastmcp import FastMCP
    except ModuleNotFoundError as e:  # pragma: no cover - exercised via the CLI message
        raise ModuleNotFoundError(
            "vwb mcp needs the 'mcp' extra: pip install 'vivarium-workbench[mcp]'"
        ) from e

    mcp = FastMCP("viva-local", instructions=INSTRUCTIONS)

    # Optional extension of viva-core's executor seam. No dynamic imports or
    # caller-selected executor; a trusted host supplies this at construction.
    if experiment_executor is None:
        from viva_core.executor import current, ExecutorUnavailable
        from viva_core.recorded_investigation import is_recorded_workspace
        if not is_recorded_workspace(ws_root):
            try:
                candidate = current()
                if callable(getattr(candidate, "execute_experiment_plan", None)):
                    experiment_executor = candidate
            except ExecutorUnavailable:
                pass
    if experiment_executor is not None:
        from viva_core.experiment_execution import register_experiment_tool
        register_experiment_tool(mcp, ws_root, experiment_executor)

    @mcp.tool()
    def orient() -> dict:
        """The playbook for driving this workspace: the three workflows (run a composite; studies/investigations; the discovery loop), the discovery honesty rules, and every tool's purpose. Call first if unsure — same text as the server's instructions."""
        result = tool_orient(ws_root)
        from viva_core.connector_capabilities import capability_report
        result["capabilities"] = capability_report(backend="local", recorded_root=ws_root,
            live_workspace=True, experiment_executor=experiment_executor)
        if experiment_executor is not None:
            result["tools"]["execute_experiment_plan"] = "Execute a complete reserved plan with the bound executor."
        return result

    @mcp.tool()
    def help(tool: str = "") -> dict:
        """Per-tool usage. Pass tool=<name> for that tool's parameters (name, whether required, default, and any alias names it also accepts) plus a worked example call — the concrete, copyable invocation the bare schema omits. With no tool, lists every tool with its one-line purpose."""
        return tool_help(ws_root, tool or None)

    @mcp.tool()
    def whoami() -> dict:
        """Who this server fronts: a local, anonymous workbench backend."""
        return tool_whoami(ws_root)

    @mcp.tool()
    def catalog() -> dict:
        """The workspace catalog: installed modules and the process classes they provide."""
        return tool_catalog(ws_root)

    @mcp.tool()
    def list_composites() -> dict:
        """The runnable composites in this workspace. Each row gives `composite_id` and `steps` named exactly as run_simulation consumes them (copy them straight in — no renaming), and `params_schema`, the JSON Schema of the composite's parameters (valid keys, types, defaults, choices) so you can fill run_simulation's `params` correctly."""
        return tool_list_composites(ws_root)

    @mcp.tool()
    def list_simulators() -> dict:
        """The installed process classes in this workspace (the local answer to viva-mcp's list_simulators), each with its address and config parameters."""
        return tool_list_simulators(ws_root)

    @mcp.tool()
    def component_card(component: str) -> dict:
        """One process/step's component card: what it models, its inputs/outputs ports, config schema, an example composite that uses it, and its version + git-sha. `component` is a process name or address (as list_simulators gives). The host renders the returned shape as a card."""
        return tool_component_card(ws_root, component)

    @mcp.tool()
    def describe_process(process: str) -> dict:
        """One process/step's typed interface + contract, as one shape. Returns its `ports` and `ports_schema` (inputs/outputs projected to JSON Schema), `config_json_schema`, and a `contract` block: `type_completeness` (fraction of declared ports carrying a projectable type), the typed/untyped port split, and — when the class declares a structured ProcessContract — its prose + predicate-aware grade. This is the typed unit you read before wiring the process into a composite. `process` is a name or address (as list_simulators gives)."""
        return mcp_process.tool_describe_process(ws_root, process)

    @mcp.tool()
    def test_process(process: str) -> dict:
        """Run the contract test for one process/step: static type-conformance of its declared interface — it declares ports, every declared port carries a projectable type (`to_json_schema` succeeds), and any declared config projects too. Returns `{ok, completeness, checks, issues}`; `ok` is true when no check fails. Use it to verify a process honors its typed contract before composing or running it."""
        return mcp_process.tool_test_process(ws_root, process)

    @mcp.tool()
    def run_process(process: str, config: dict | None = None, inputs: dict | None = None, interval: float = 1.0) -> dict:
        """Call one process/step once and validate its I/O against its typed face. Instantiates the class from the workspace core, seeds its input ports from `inputs` (the worker fills the rest from the port schema), and runs a single update() — `update(state)` for a Step, `update(state, interval)` for a Process. Returns the emitted `outputs` plus a type-conformance report for the seeded inputs and produced outputs. Runs in the isolated env-worker, so bad config / un-fillable ports / a runtime error come back as `{ok: False, stage, error}`. `process` is a name or address (as list_simulators gives)."""
        return mcp_process.tool_run_process(ws_root, process, config=config, inputs=inputs, interval=interval)

    @mcp.tool()
    def contract_report(min_completeness: float = 0.0) -> dict:
        """Run the contract test across EVERY process/step in this workspace and roll up to one pass/fail. Each process passes when its interface is type-conformant and its typed-port fraction is at least `min_completeness` (default 0.0 — pass on type-conformance alone). Returns `{ok, n_total, n_failing, processes[...]}`. This is the same check the `vwb test-contracts` CI gate runs — call it to see, in one shot, whether every process in the workspace honors its typed contract."""
        return mcp_process.tool_contract_report(ws_root, min_completeness)

    @mcp.tool()
    def check_wiring(process: str, provided: dict | None = None) -> dict:
        """Validate a proposed wiring of one process/step against its typed face — the composition law. `provided` describes the types available at each port in the target composite: `{"inputs": {port: type}, "outputs": {port: type}}`. Every port the process requires must be provided at a type the core resolves against the declared port type (over-providing is fine; a missing or non-resolving port is a failure). Returns a per-port report (`required_type`, `provided_type`, `conforms`, `reason`) + overall `ok`. Call it before committing a process to a composite to catch a bad wiring early. `process` is a name or address."""
        return mcp_process.tool_check_wiring(ws_root, process, provided)

    @mcp.tool()
    def check_composite(composite: str, overrides: dict | None = None) -> dict:
        """Type-check a whole composite's wiring BEFORE you run it. Builds the composite's core + a live Composite in the isolated env-worker and audits it: the per-process contract roll-up plus the inter-process wiring check (ports that share a store must resolve to compatible types). Returns `{ok, status, wiring, issues}` — `ok` is false when the composite won't build or a wiring finding is raised, so you catch a bad edge at design time instead of after a long run. `composite` is a composite id (full dotted id or short name); `overrides` are optional parameter overrides. Use it right after composing (and before run_simulation) to verify the wiring holds."""
        return mcp_process.tool_check_composite(ws_root, composite, overrides)

    @mcp.tool()
    def validate_config(process: str, config: dict | None = None) -> dict:
        """Pre-runtime config check over MCP: run a process's own `validate_config` (its design-by-contract `config_requires`) against a candidate `config` BEFORE a run is submitted. Returns `{ok, findings}` fail-loud — `ok` is false on any violation, each finding naming the requirement — or `{ok: None, notice}` when the process declares no config contract (never a false pass). This is the same pre-run guarantee local build gives, usable by an agent through MCP. `process` is a name or address (as list_simulators gives)."""
        return mcp_process.tool_validate_config(ws_root, process, config)

    @mcp.tool()
    def export_composite(composite: str, path: str | None = None, overrides: dict | None = None) -> dict:
        """Write a composite as the document compose-api runs, WITHOUT running it. `composite` is a full id or short
        name from list_composites; `path` is a .pbg file inside the workspace (default .pbg/exports/<name>.pbg);
        `overrides` are composite parameters. Workspace files the composite names are packed with it into an .omex.
        Run the returned `path` with viva-mcp's run_simulation and an `environment`: as `document_path` on a viva-mcp
        on this computer; a hosted viva-mcp takes a .pbg's text as `document`."""
        return tool_export_composite(ws_root, composite, path=path, overrides=overrides)

    # Installs packages from PyPI into this environment: label it as destructive and
    # open-world for the client (hints only; the client decides how to prompt).
    @mcp.tool(annotations={"destructiveHint": True, "openWorldHint": True})
    def install_module(name: str = "", key: str = "", module: str = "") -> dict:
        """Install a curated simulator module (by key like 'cpm' or dist 'viva-cpm', or 'all') at its reviewed version into the running workspace environment. Gated to the known PyPI-installable set — see catalog's 'installable'. PyPI-only, so it works in a sandbox. After install the package is importable and composable (wrap it with /viva:model); it lists in list_simulators once a workspace composite imports it. (`key` and `module` are accepted as aliases for `name`, since catalog outputs `key`.)"""
        return tool_install_module(ws_root, name or key or module)

    @mcp.tool()
    def run_simulation(
        composite_id: str = "",
        steps: int = 5,
        params: dict | None = None,
        wait: bool = False,
        composite: str = "",
        id: str = "",
        n_steps: int | None = None,
        include_viz: bool = False,
    ) -> dict:
        """Run a composite by full id (pkg.composites.name) or short name. `steps` is the number of SIMULATED TIME UNITS to advance (at the composite's interval — NOT process updates: a 500-unit run at a 0.01 interval is 50,000 updates; the result reports `n_updates`). `params` overrides declared parameters (e.g. {"alpha": 1.5}); `wait=true` blocks for results. `include_viz=true` embeds the dashboard's (large) Plotly chart; by default figures are drawn from the numeric series in a recorded cell. (`composite`/`id` alias `composite_id`, `n_steps` aliases `steps`.)"""
        res = tool_run_composite(
            ws_root, composite_id or composite or id,
            steps=(n_steps if n_steps is not None else steps), params=params, wait=wait)
        if isinstance(res, dict):
            if not include_viz:
                res.pop("viz_html", None)  # F5: off by default on the --json path
            if "n_updates" not in res and res.get("history_rows") is not None:
                res["n_updates"] = res["history_rows"]  # F6: updates vs time units
        return res

    @mcp.tool()
    def run_ensemble(
        generator: str = "",
        sweep: dict | None = None,
        observable: str = "",
        reduce: str = "final",
        steps: int = 100,
        interval: float = 1.0,
        executor: str = "serial",
        max_concurrency: int | None = None,
        composite_id: str = "",
        composite: str = "",
        id: str = "",
    ) -> dict:
        """Sweep a composite over a parameter grid and gather the result. `sweep` is `{axis: [values]}` (cartesian grid of cells); `generator` is a registered composite-generator id (full dotted id or a `list_composites` short name); `observable` is a dotted emitter path (e.g. `parameters.PB`); `reduce` collapses each cell's series (final/last/first/min/max/mean/sum). `executor="serial"` runs the cells in-process, `executor="ray"` fans them across Ray workers (`max_concurrency` in flight). Returns the grid (per-cell value + `value_min`/`value_max`/`value_spread`). For a single run with no sweep, use run_simulation. (`composite_id`/`composite`/`id` are accepted as aliases for `generator`, since list_composites outputs `id`.)"""
        return tool_run_ensemble(
            ws_root, generator or composite_id or composite or id,
            sweep=sweep, observable=observable, reduce=reduce, steps=steps,
            interval=interval, executor=executor, max_concurrency=max_concurrency)

    @mcp.tool()
    def rerun(run_id: str, steps: int | None = None, params: dict | None = None, wait: bool = False) -> dict:
        """Rerun a previous run, optionally changing parameters (merged over the recorded ones) or step count. wait=True blocks for results."""
        return tool_rerun(ws_root, run_id, steps=steps, params=params, wait=wait)

    @mcp.tool()
    def simulation_status(run_id: str) -> dict:
        """Poll a composite run's status."""
        return tool_run_status(ws_root, run_id)

    @mcp.tool()
    def list_simulations() -> dict:
        """Recent local runs in this workspace."""
        return tool_list_runs(ws_root)

    @mcp.tool()
    def fetch_results(run_id: str, max_series: int = 16, points: int = 50, include_viz: bool = False) -> dict:
        """A completed run's emitted observables plus a bounded, downsampled trajectory. Draw figures from the numeric series in a recorded cell; `include_viz=true` additionally embeds the dashboard's Plotly HTML chart (large — a full CDN page with every point, off by default to keep the response small)."""
        return tool_fetch_results(ws_root, run_id, max_series=max_series, points=points, include_viz=include_viz)

    @mcp.tool()
    def fetch_frames(run_id: str, field: str | None = None, stride: int = 1, max_frames: int = 24) -> dict:
        """Retrieve captured spatial fields from the original run store, bounded by max_frames."""
        return tool_fetch_frames(ws_root, run_id, field=field, stride=stride, max_frames=max_frames)

    @mcp.tool()
    def render_movie(run_id: str, field: str | None = None, fmt: str = "flipbook", fps: int = 4, max_frames: int = 24) -> dict:
        """Render captured spatial fields (a single frame remains a snapshot, not a movie)."""
        return tool_render_movie(ws_root, run_id, field=field, fmt=fmt, fps=fps, max_frames=max_frames)

    # --- study / investigation / discovery (lib/mcp_study) ---

    @mcp.tool()
    def list_studies() -> dict:
        """The studies in this workspace, each with slug, title, question, phase, execution status, and derived verdict."""
        return mcp_study.tool_list_studies(ws_root)

    @mcp.tool()
    def study_detail(slug: str) -> dict:
        """One study's full structured state: narrative + model summary + DERIVED verdict/key_metrics/outcomes + graded tests, findings, and decisions still needed."""
        return mcp_study.tool_study_detail(ws_root, slug)

    @mcp.tool()
    def study_results(slug: str, max_series: int = 16, points: int = 100) -> dict:
        """A study's results as structured data to visualize: derived verdict + key_metrics, graded tests, and the recorded run's numeric observable series (the host draws the charts)."""
        return mcp_study.tool_study_results(ws_root, slug, max_series=max_series, points=points)

    @mcp.tool()
    def study_audit(slug: str) -> dict:
        """A study's assurance layer — the three reports behind the workbench Audit tab: `rigor` (the rigor scorecard: replication, negative_control, threshold_provenance, held_out_generalization, … each GAP/WARN/OK/NA + an overall score), `reproducibility` (the L0–L5 reproducibility contract, each check pass/warn/fail), and `test_sufficiency` (is the study's own test set discriminating — would a null/scrambled model also pass — plus the sufficiency gate). Each is best-effort; an `unavailable` block means that report could not be computed for this study."""
        return mcp_study.tool_study_audit(ws_root, slug)

    @mcp.tool()
    def study_figures(slug: str) -> dict:
        """A study's figures as structured metadata (the Visualizations tab): per figure its title, caption, interpretation, source, run_id, and whether an image/vector is attached. The heavy inline image bytes are omitted to keep the response small — view them in the dashboard/published bundle, or use render_movie for a spatial run's frames."""
        return mcp_study.tool_study_figures(ws_root, slug)

    @mcp.tool()
    def fetch_figure(study: str, key: str) -> dict:
        """One study figure by its `key`, with the full image bytes for display (inline SVG text, or `img` for a raster chart) — study_figures and discovery_progress's latest_figure omit the bytes to stay small, so when a figure lands, fetch it here to show it full-resolution. An unknown key returns the available keys."""
        return mcp_study.tool_fetch_figure(ws_root, study, key)

    @mcp.tool()
    def study_sections() -> dict:
        """The Study-view section registry: the one source of truth for the sections a study is shown in, each mapping its canonical label to the data it holds and the MCP tool that serves it (study_detail / study_audit / study_figures / study_results). The workbench tabs, the published bundle, and this connector all derive from this list, so the taxonomies can't drift."""
        return mcp_study.tool_study_sections(ws_root)

    @mcp.tool()
    def list_investigations() -> dict:
        """The investigations in this workspace, each with its status and verdict."""
        return mcp_study.tool_list_investigations(ws_root)

    @mcp.tool()
    def investigation_detail(slug: str) -> dict:
        """One investigation's structured state: question, member studies, acceptance roll-up, executive verdict + decisions needed, and machine-checked closure."""
        return mcp_study.tool_investigation_detail(ws_root, slug)

    @mcp.tool()
    def create_investigation(name: str, overview: str = "", question: str = "", parent_studies: list | None = None) -> dict:
        """Create a new investigation — scaffold investigations/<name>/investigation.yaml (a v2-shape spec with the narrative spine seeded as TODOs). `name` is a kebab-case slug; `overview` becomes the description; `parent_studies` optionally seeds member study slugs. The connector's first authoring tool: start an investigation from chat, then add studies and drive it with the study/discovery tools. Errors on a non-kebab name (400) or an existing investigation (409)."""
        return mcp_study.tool_create_investigation(ws_root, name, overview=overview, question=question, parent_studies=parent_studies)

    @mcp.tool()
    def create_study(name: str, question: str = "", source: str = "", investigation: str | None = None) -> dict:
        """Create a new study directly: a schema-valid studies/<name>/study.yaml via the canonical v4 scaffold (the same writer as the workbench "+ Study"). `question` records the research question; `source` optionally seeds a baseline composite (a pkg.composites.foo ref or a @composite_generator ref); `investigation` (slug) adds it as a member of an existing investigation. The direct "make this study now" tool — pair with create_investigation. Errors: bad name (400), unknown investigation (404), name exists (409)."""
        return mcp_study.tool_create_study(ws_root, name, question=question, source=source, investigation=(investigation or None))

    @mcp.tool()
    def run_study(study: str, variant: str | None = None, steps: int | None = None, params: dict | None = None, wait: bool = False) -> dict:
        """Run a study's baseline (or a named variant) with optional steps/params overrides; results land in the study's runs.db. wait=True runs inline and returns the terminal status, else detaches and returns the run id."""
        return mcp_study.tool_run_study(ws_root, study, variant=variant, steps=steps, params=params, wait=wait)

    @mcp.tool()
    def run_investigation(investigation: str, steps: int | None = None) -> dict:
        """Run an investigation's member studies. For a v3 investigation this is ASYNC and non-blocking: it submits a background run job and returns immediately with a `job_id` + per-study `items` (so a long multi-study run is never a 24-minute blocking black box) — poll it with `job_status(job_id)` and watch per-study progress with `discovery_progress`. A legacy v2 spec.yaml investigation still runs synchronously. `steps` overrides each run's length."""
        return mcp_study.tool_run_investigation(ws_root, investigation, steps=steps)

    @mcp.tool()
    def job_status(job_id: str = "") -> dict:
        """Poll an async run job — the `job_id` a non-blocking run_investigation returns — for its per-study `items` and their statuses; with no `job_id`, the recent jobs. The missing half of "no black box": launch the run (run_investigation returns a job_id at once), then poll job_status + discovery_progress as it proceeds instead of blocking. Reads the in-process run-job manager, so poll from the same connector session that launched the run (an unknown id → job not found); progress that survives across sessions is in discovery_progress (it reads the durable runs.db)."""
        return mcp_study.tool_job_status(ws_root, job_id)

    @mcp.tool()
    def discovery_status(investigation: str) -> dict:
        """Read-only discovery readout for an investigation: machine-checked closure, recommended next action, the open frontier, and suggestions."""
        return mcp_study.tool_discovery_status(ws_root, investigation)

    @mcp.tool()
    def discovery_progress(investigation: str, since: float | None = None, wait_ms: int = 0) -> dict:
        """Render-ready progress for an investigation in ONE call — for a chat checkpoint between bounded discovery_drive steps, or for a live panel to poll. Returns the engine's closure + next_action + frontier (each item tagged with its 6-stage `stage`, plus `frontier_by_stage`) + the ready_to_fill vs needs_human_sanction split, AND a per-study row of {status, verdict, has_testable_claim, top key_metric, latest figure} with planned/running/done + runs counts. Mirrors the /api/discovery-cycle panel contract so a cycle panel renders it with no re-assembly. A graded study with has_testable_claim=false is why closure stays open (#333). To watch a run live: pass back the previous call's `cursor` as `since` to get `changed_since_cursor` + only the new `events` (run_started/run_graded); add `wait_ms` to long-poll (block until activity advances past `since`, capped ~25s)."""
        return mcp_study.tool_discovery_progress(ws_root, investigation, since=since, wait_ms=wait_ms)

    @mcp.tool()
    def discovery_drive(investigation: str, goal: str = "", budget: dict | None = None, limit: int = 10) -> dict:
        """Drive the discovery loop for an investigation FROM CHAT in one call: the current closure, the next batch of generation requests split into ready_to_fill vs needs_human_sanction, and how to continue. Fill each ready request honestly and apply it with discovery_apply, then call discovery_drive again until done=true. budget={generation_calls?,simulation_runs?,wall_s?} bounds the batch."""
        return mcp_study.tool_discovery_drive(ws_root, investigation, goal=(goal or None), budget=budget, limit=limit)

    @mcp.tool()
    def discovery_next(investigation: str, goal: str | None = None, include_review: bool = True, limit: int = 10) -> dict:
        """Emit the next typed generation requests for an investigation. Fill ONE honestly (its 'produces' artifact; no fabricated numbers; provided mechanisms only), then call discovery_apply. goal steers generation."""
        return mcp_study.tool_discovery_next(ws_root, investigation, goal=goal, include_review=include_review, limit=limit)

    @mcp.tool()
    def discovery_apply(investigation: str, request: dict, result: dict) -> dict:
        """Apply a host-filled generation result (request from discovery_next + the artifact you generated). The engine validates and applies it through the honesty gates (measured fields are protected)."""
        return mcp_study.tool_discovery_apply(ws_root, investigation, request, result)

    return mcp


def serve(ws_root: Path) -> int:
    """Serve the local MCP over stdio (the default MCP transport)."""
    build_mcp(ws_root).run()
    return 0


# --------------------------------------------------------------------------- #
# Finding a workspace when the client starts us somewhere else.
#
# An MCP client chooses this server's working directory, and the Claude desktop app
# starts plugin servers in ``/``. The viva plugin passes ``--workspace .``, so without a
# fallback the server exits ("no workspace.yaml in /") and the client retries it until it
# gives up, with nothing shown to the person. The order below keeps an explicit, valid
# ``--workspace`` first; the fallbacks apply only when it holds no workspace.yaml.
# --------------------------------------------------------------------------- #
WORKSPACE_ENV = "VIVA_WORKSPACE"


def _local_init_starter() -> Path:
    """Where ``vwb local init`` puts its starter workspace by default."""
    from vivarium_workbench.lib.local_init import DEFAULT_DIR

    return Path(DEFAULT_DIR).expanduser() / "workspaces" / "starter"


def resolve_workspace(requested: str | Path) -> tuple[Path | None, str, list[str]]:
    """The workspace to serve, how it was found, and every place looked at.

    In order: ``requested`` (the ``--workspace`` argument); ``$VIVA_WORKSPACE``; the
    ``vwb local init`` starter workspace. A candidate counts only if it holds
    ``workspace.yaml``. Returns ``(None, "none", searched)`` when none does.
    """
    candidates: list[tuple[str, Path]] = [("--workspace", Path(requested).expanduser())]
    env = os.environ.get(WORKSPACE_ENV, "").strip()
    if env:
        candidates.append((f"${WORKSPACE_ENV}", Path(env).expanduser()))
    candidates.append(("local-init starter", _local_init_starter()))
    searched: list[str] = []
    for source, path in candidates:
        try:
            path = path.resolve()
        except OSError:
            continue
        searched.append(f"{source}: {path}")
        if (path / "workspace.yaml").is_file():
            return path, source, searched
    return None, "none", searched


SETUP_INSTRUCTIONS = """viva-local found no Vivarium workspace, so it is running in setup mode: \
only `whoami` and `orient` are available, and they say what is missing. A workspace is a folder \
holding workspace.yaml and a viva_<name>/ package. To get one, any of: run \
`uvx vivarium-workbench local init` (makes ~/claude-science/viva/workspaces/starter, which this \
server then finds by itself); set VIVA_WORKSPACE to an existing workspace in the environment that \
starts this server; or start the client (e.g. Claude Code) inside a workspace folder. Then restart \
the connector. Runs on compose-api do not need a workspace: use the viva-mcp connector for those."""


def tool_setup_status(searched: list[str]) -> dict[str, Any]:
    """What setup mode reports: no workspace, where it looked, and the fixes."""
    try:
        from vivarium_workbench import __version__ as ver
    except Exception:  # noqa: BLE001
        ver = None
    return {
        "backend": "local-workbench",
        "mode": "setup",
        "workspace": None,
        "searched": searched,
        "workbench_version": ver,
        "fix": [
            "uvx vivarium-workbench local init   # then restart the connector",
            f"set {WORKSPACE_ENV}=/path/to/workspace for the process that starts viva-local",
            "start the client inside a workspace folder (one holding workspace.yaml)",
        ],
        "note": "For runs on compose-api, use the viva-mcp connector; it needs no workspace.",
    }


def build_setup_mcp(searched: list[str]):
    """A minimal server for when no workspace was found: it starts, and explains."""
    try:
        from fastmcp import FastMCP
    except ModuleNotFoundError as e:  # pragma: no cover - exercised via the CLI message
        raise ModuleNotFoundError(
            "vwb mcp needs the 'mcp' extra: pip install 'vivarium-workbench[mcp]'"
        ) from e

    mcp = FastMCP("viva-local", instructions=SETUP_INSTRUCTIONS)

    @mcp.tool()
    def whoami() -> dict:
        """viva-local is in setup mode: no workspace was found. Says where it looked and how to fix it."""
        return tool_setup_status(searched)

    @mcp.tool()
    def orient() -> dict:
        """Setup mode: what viva-local needs before its workspace tools appear, and how to provide it."""
        return {"playbook": SETUP_INSTRUCTIONS, **tool_setup_status(searched)}

    return mcp


def serve_setup(searched: list[str]) -> int:
    """Serve setup mode over stdio."""
    build_setup_mcp(searched).run()
    return 0
