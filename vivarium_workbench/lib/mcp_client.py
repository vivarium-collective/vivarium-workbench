"""Drive a workspace's ``viva-local`` MCP connector from Python.

This is the client side of ``vwb mcp``: it launches a workspace's own viva-local
entry (from its ``.mcp.json``) as an MCP server and calls it over the real stdio
protocol — so a Claude Science cell, a notebook, or a test can list composites,
run with parameter overrides, and fetch results without the dashboard, and so the
connector gets exercised end-to-end as a test harness.

    from vivarium_workbench.lib import mcp_client
    info = mcp_client.describe_sync("~/claude-science/viva/workspaces/starter")
    out = mcp_client.run_sync(ws, "lotka-volterra", steps=20, params={"alpha": 1.5})

For an *in-process* call with no subprocess and no fastmcp — the CLI's ``vwb mcp
call`` path — use :func:`vivarium_workbench.lib.mcp_server.call_tool` instead.

``fastmcp`` (the ``mcp`` extra) is required and imported lazily, so importing this
module never fails when the extra is absent.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

# A FastMCP server instance (for in-memory calls) is duck-typed; a workspace path
# (str/Path) is read for its .mcp.json. Both are accepted as a "connector".
Connector = Any


def connector_config(workspace: str | Path) -> dict[str, Any]:
    """The fastmcp ``Client`` config that launches the workspace's viva-local entry.

    Reads the workspace's ``.mcp.json`` and passes the full environment through, so
    proxies, CA bundles and PATH survive into the spawned server (the one thing a
    bare config forgets)."""
    ws = Path(workspace).expanduser().resolve()
    entry = json.loads((ws / ".mcp.json").read_text())["mcpServers"]["viva-local"]
    return {"mcpServers": {"viva-local": {
        "command": entry["command"], "args": entry["args"],
        "cwd": str(ws), "env": dict(os.environ)}}}


def _client_target(connector: Connector):
    """A fastmcp server instance passes through (in-memory transport); a path becomes
    a spawn config."""
    if isinstance(connector, (str, Path)):
        return connector_config(connector)
    return connector  # a FastMCP server (in-memory) or a ready-made config


def _text(result) -> dict[str, Any]:
    """The JSON a tool returned, from an MCP tool-call result."""
    payload = getattr(result, "data", None)
    if isinstance(payload, dict):
        return payload
    for part in getattr(result, "content", []) or []:
        if getattr(part, "type", None) == "text":
            return json.loads(part.text)
    return {}


async def call(connector: Connector, tool: str, args: dict[str, Any] | None = None,
               *, timeout: float = 900.0) -> dict[str, Any]:
    """Call one tool and return its dict. ``connector`` is a workspace path (uses
    its ``.mcp.json``) or a FastMCP server instance (in-memory, for tests)."""
    from fastmcp import Client

    async with Client(_client_target(connector), timeout=timeout) as c:
        return _text(await c.call_tool(tool, args or {}))


async def describe(connector: Connector) -> dict[str, Any]:
    """whoami + catalog + composites + simulators, in one connection."""
    from fastmcp import Client

    async with Client(_client_target(connector), timeout=900) as c:
        out: dict[str, Any] = {}
        for name in ("whoami", "catalog", "list_composites", "list_simulators"):
            out[name] = _text(await c.call_tool(name, {}))
        return out


async def run(connector: Connector, composite: str, *, steps: int = 20,
              params: dict[str, Any] | None = None, timeout: float = 900.0) -> dict[str, Any]:
    """Run one composite to completion and return its result dict (run_id, status,
    plus the fetched series/figure)."""
    from fastmcp import Client

    async with Client(_client_target(connector), timeout=timeout) as c:
        out = _text(await c.call_tool(
            "run_simulation", {"composite_id": composite, "steps": steps,
                               "params": params or {}, "wait": True}))
        while out.get("status") in ("running", "queued", "pending"):
            await asyncio.sleep(2)
            out = _text(await c.call_tool("simulation_status", {"run_id": out["run_id"]}))
        res = _text(await c.call_tool("fetch_results", {"run_id": out["run_id"]}))
        return {**out, **res}


# --- synchronous convenience (Claude Science cells / scripts) ----------------- #
def call_sync(connector: Connector, tool: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return asyncio.run(call(connector, tool, args))


def describe_sync(connector: Connector) -> dict[str, Any]:
    return asyncio.run(describe(connector))


def run_sync(connector: Connector, composite: str, *, steps: int = 20,
             params: dict[str, Any] | None = None) -> dict[str, Any]:
    return asyncio.run(run(connector, composite, steps=steps, params=params))
