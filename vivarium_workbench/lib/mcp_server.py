"""``vwb mcp`` — a local MCP server over a workbench workspace.

The offline/local counterpart to the hosted **viva-mcp** connector (which fronts
compose-api). This one needs no compose-api and no internet: it exposes the local
workspace's catalog and composite-run loop as MCP tools, backed directly by the
in-process lib seams (``catalog`` + ``cli_runs`` + ``composite_run_views``). Use it
as a **backup** when the hosted service is unreachable, or for genuinely offline
and dev work against editable checkouts.

Tool names overlap viva-mcp where the semantics match (``whoami``,
``list_processes``, ``run_simulation``/``simulation_status``/``list_simulations``),
so a skill or client needs little or no change to fail over. Two honest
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


def tool_list_catalog(ws_root: Path) -> dict[str, Any]:
    """The workspace's catalog — the composites and process classes it can run."""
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


#: The tool surface, as ``name -> (callable, description)``. One source of truth
#: for both :func:`build_mcp` and the tests.
TOOLS = {
    "whoami": (tool_whoami, "Who this server fronts: a local, anonymous workbench backend."),
    "list_catalog": (tool_list_catalog, "The workspace catalog: composites and process classes it can run."),
    "run_simulation": (tool_run_composite, "Run a named composite from the workspace catalog (wait=True to block)."),
    "simulation_status": (tool_run_status, "Poll a composite run's status."),
    "list_simulations": (tool_list_runs, "Recent local runs in this workspace."),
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
    def list_catalog() -> dict:
        """The workspace catalog: the composites and process classes it can run."""
        return tool_list_catalog(ws_root)

    @mcp.tool()
    def run_simulation(composite_id: str, steps: int = 5, wait: bool = False) -> dict:
        """Run a named composite from the workspace catalog (wait=True blocks for results)."""
        return tool_run_composite(ws_root, composite_id, steps=steps, wait=wait)

    @mcp.tool()
    def simulation_status(run_id: str) -> dict:
        """Poll a composite run's status."""
        return tool_run_status(ws_root, run_id)

    @mcp.tool()
    def list_simulations() -> dict:
        """Recent local runs in this workspace."""
        return tool_list_runs(ws_root)

    return mcp


def serve(ws_root: Path) -> int:
    """Serve the local MCP over stdio (the default MCP transport)."""
    build_mcp(ws_root).run()
    return 0
