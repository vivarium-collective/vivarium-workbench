"""``vwb mcp`` — a local MCP server over a workbench workspace.

The offline/local counterpart to the hosted **viva-mcp** connector (which fronts
compose-api). This one needs no compose-api and no internet: it exposes the local
workspace's catalog and composite-run loop as MCP tools, backed directly by the
in-process lib seams (``catalog`` + ``cli_runs`` + ``composite_run_views``). Use it
as a **backup** when the hosted service is unreachable, or for genuinely offline
and dev work against editable checkouts.

Tool names overlap viva-mcp where the semantics match (``whoami``, ``catalog``,
``run_simulation``/``simulation_status``/``list_simulations``/``fetch_results``),
so a skill or client needs little or no change to fail over. ``list_composites``
is a local extra: the hosted service submits a document, so it has no fixed
catalog of named composites to enumerate. Two honest
differences from compose-api: runs here are of a **named composite from the local
workspace catalog** (not an arbitrary submitted document — that is the workbench's
model, and what ``/viva:run`` already does), and there is no remote auth (every
run is local and anonymous).

The tool bodies are plain functions (``tool_*``) so they are unit-tested without
fastmcp; :func:`build_mcp` only wires them onto a FastMCP instance (lazy import,
so the ``mcp`` extra is optional).
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

_TERMINAL = {"completed", "failed", "cancelled", "orphaned"}


def _workspace_name(ws_root: Path) -> str:
    try:
        import yaml
        data = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8")) or {}
        return str(data.get("name") or ws_root.name)
    except Exception:  # noqa: BLE001 — best effort; never raise from a tool
        return ws_root.name


def tool_whoami(ws_root: Path) -> dict[str, Any]:
    """Who this server is and what it fronts (a local, anonymous backend)."""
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
    }


def tool_catalog(ws_root: Path) -> dict[str, Any]:
    """The workspace's catalog — the installed modules and the process classes
    they contribute (the viva-mcp ``catalog`` shape). For the *runnable composites*
    and their short names, use :func:`tool_list_composites`."""
    from vivarium_workbench.lib.catalog import build_catalog

    cat = build_catalog(ws_root)
    modules = cat.get("modules", []) or []
    trimmed = [
        {
            "name": m.get("name"),
            "installed": m.get("installed"),
            "classes": m.get("classes") or m.get("process_classes"),
        }
        for m in modules
        if isinstance(m, dict)
    ]
    out: dict[str, Any] = {"workspace": _workspace_name(ws_root), "modules": trimmed}
    if cat.get("error"):
        out["error"] = cat["error"]
    return out


def _short_name(composite_id: str) -> str:
    """The bare composite name from a ``<pkg>.composites.<name>`` spec id."""
    if ".composites." in composite_id:
        return composite_id.split(".composites.", 1)[1]
    return composite_id


def _list_composites(ws_root: Path) -> tuple[list[dict[str, Any]], str | None]:
    """Every runnable composite visible to the workspace, as ``{id, short, name,
    module, workspace_local}`` rows. Returns ``(rows, error)``."""
    from vivarium_workbench.lib.composite_lookup import composites_data

    data = composites_data(ws_root)
    rows = [
        {
            "id": c.get("id"),
            "short": _short_name(c.get("id") or ""),
            "name": c.get("name"),
            "module": c.get("module"),
            "workspace_local": c.get("workspace_local"),
        }
        for c in data.get("composites", [])
        if isinstance(c, dict) and c.get("id")
    ]
    return rows, data.get("error")


def tool_list_composites(ws_root: Path) -> dict[str, Any]:
    """The runnable composites in this workspace, each with its full dotted
    ``id`` and its ``short`` name (both accepted by ``run_simulation``)."""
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


def tool_run_composite(
    ws_root: Path,
    composite_id: str,
    *,
    steps: int = 5,
    wait: bool = False,
    timeout: float = 120.0,
    poll: float = 1.0,
) -> dict[str, Any]:
    """Run a named composite from the workspace catalog.

    Returns ``{run_id, status, ...}``. Submission is detached (``status:
    "running"``); pass ``wait=True`` to poll to a terminal state (up to
    ``timeout`` seconds) and return the final status.
    """
    from vivarium_workbench.lib import cli_runs

    if not composite_id:
        return {"error": "missing composite_id"}
    resolved, err = _resolve_composite_id(ws_root, composite_id)
    if err is not None:
        return err
    composite_id = resolved  # full dotted spec id
    body, code = cli_runs.run_composite(ws_root, composite_id, steps=int(steps))
    if code not in (200, 202) or "run_id" not in body:
        return {"error": body.get("error", body), "status_code": code}
    run_id = body["run_id"]
    if not wait:
        return {"run_id": run_id, "status": body.get("status", "running")}

    deadline = time.monotonic() + float(timeout)
    last = {"run_id": run_id, "status": body.get("status", "running")}
    while time.monotonic() < deadline:
        st = tool_run_status(ws_root, run_id)
        last = st
        if str(st.get("status")) in _TERMINAL:
            return st
        time.sleep(float(poll))
    last["timed_out"] = True
    return last


def tool_run_status(ws_root: Path, run_id: str) -> dict[str, Any]:
    """Poll a composite run's status (and, when complete, its viz/downloadable flags)."""
    from vivarium_workbench.lib.composite_run_views import build_composite_run_status

    if not run_id:
        return {"error": "missing run_id"}
    body, code = build_composite_run_status(ws_root, run_id)
    if code != 200:
        return {"error": body.get("error", body), "status_code": code, "run_id": run_id}
    return body


def tool_list_runs(ws_root: Path) -> dict[str, Any]:
    """Recent local runs in this workspace."""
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
) -> dict[str, Any]:
    """Fetch a run's emitted results: the observable catalog plus a bounded,
    downsampled trajectory for its scalar leaves.

    This is the local counterpart to viva-mcp's ``fetch_results`` — it completes
    the run loop (run → status → fetch). The payload is bounded on purpose (an MCP
    result, not a bulk export): ``observables`` is capped and each series is
    subsampled to ``points`` points. Full arrays stay in the run's downloadable
    artifact, never inlined here.
    """
    from vivarium_workbench.lib import explorer_data
    from vivarium_workbench.lib.workspace_paths import WorkspacePaths

    if not run_id:
        return {"error": "missing run_id"}
    status = tool_run_status(ws_root, run_id)
    out: dict[str, Any] = {"run_id": run_id, "status": status.get("status")}
    if "error" in status:
        return {**out, **status}
    # Canonical resolution of the composite-runs DB (a workspace may relocate .pbg).
    db = WorkspacePaths.load(ws_root).pbg / "composite-runs.db"
    if not db.is_file():
        return {**out, "observables": [], "note": "no run database on disk"}
    try:
        cats = explorer_data.list_observables(
            str(db), run_id=run_id, workspace=ws_root
        ).get("categories", {})
    except Exception as e:  # noqa: BLE001 — never raise from a tool
        return {**out, "observables": [], "note": f"{type(e).__name__}: {e}"}
    leaves = [
        leaf
        for items in cats.values() if isinstance(items, list)
        for leaf in items if isinstance(leaf, dict) and leaf.get("path")
    ]
    out["observables"] = [{"path": leaf["path"], "kind": leaf.get("kind")} for leaf in leaves[:200]]
    scalar_paths = [leaf["path"] for leaf in leaves if leaf.get("kind") == "scalar"][: int(max_series)]
    if scalar_paths:
        try:
            got = explorer_data.get_series(
                str(db), [(p, None) for p in scalar_paths],
                subsample=int(points), run_id=run_id, workspace=ws_root,
            )
            out["time"] = got.get("time", [])
            out["series"] = got.get("series", {})
        except Exception as e:  # noqa: BLE001 — series are best-effort
            out["note"] = f"series unavailable: {type(e).__name__}: {e}"
    return out


#: The tool surface, as ``name -> (callable, description)``. One source of truth
#: for both :func:`build_mcp` and the tests.
TOOLS = {
    "whoami": (tool_whoami, "Who this server fronts: a local, anonymous workbench backend."),
    "catalog": (tool_catalog, "The workspace catalog: installed modules and the process classes they provide."),
    "list_composites": (tool_list_composites, "The runnable composites, each with its full id and short name."),
    "run_simulation": (tool_run_composite, "Run a composite from the catalog by full id or short name (wait=True to block)."),
    "simulation_status": (tool_run_status, "Poll a composite run's status."),
    "list_simulations": (tool_list_runs, "Recent local runs in this workspace."),
    "fetch_results": (tool_fetch_results, "A completed run's emitted observables + a bounded downsampled trajectory."),
}


def build_mcp(ws_root: Path):
    """Build the FastMCP server bound to ``ws_root``. Lazy-imports fastmcp so the
    ``mcp`` extra stays optional; raises a clear error if it is missing."""
    ws_root = Path(ws_root).expanduser().resolve()
    try:
        from fastmcp import FastMCP
    except ModuleNotFoundError as e:  # pragma: no cover - exercised via the CLI message
        raise ModuleNotFoundError(
            "vwb mcp needs the 'mcp' extra: pip install 'vivarium-workbench[mcp]'"
        ) from e

    mcp = FastMCP("viva-local")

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
        """The runnable composites in this workspace, each with its full dotted id and short name."""
        return tool_list_composites(ws_root)

    @mcp.tool()
    def run_simulation(composite_id: str, steps: int = 5, wait: bool = False) -> dict:
        """Run a composite from the catalog by full id (pkg.composites.name) or short name (wait=True blocks for results)."""
        return tool_run_composite(ws_root, composite_id, steps=steps, wait=wait)

    @mcp.tool()
    def simulation_status(run_id: str) -> dict:
        """Poll a composite run's status."""
        return tool_run_status(ws_root, run_id)

    @mcp.tool()
    def list_simulations() -> dict:
        """Recent local runs in this workspace."""
        return tool_list_runs(ws_root)

    @mcp.tool()
    def fetch_results(run_id: str, max_series: int = 16, points: int = 50) -> dict:
        """A completed run's emitted observables plus a bounded, downsampled trajectory."""
        return tool_fetch_results(ws_root, run_id, max_series=max_series, points=points)

    return mcp


def serve(ws_root: Path) -> int:
    """Serve the local MCP over stdio (the default MCP transport)."""
    build_mcp(ws_root).run()
    return 0
