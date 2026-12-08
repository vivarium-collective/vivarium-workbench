"""Emit a workspace-agnostic "live runner" artifact bundle.

The runner is a claude.ai artifact page backed by the artifact database: visitors
queue simulation requests, a connected Claude session drains the queue through the
viva-local MCP connector and writes results back. This module generalises a
Lotka-Volterra-specific prototype (from a Claude Science session) into a reusable
bundle that works for ANY workspace composite.

``build_runner_bundle(ws_root, out_dir)`` emits four files into ``out_dir``:

- ``index.html``      — the generalised page (shipped as a package template; the
                        chart overlays every numeric series in ``result.series``
                        keyed by observable name, and the runs table shows a
                        generic per-observable summary — no prey/predator names).
- ``capabilities.json`` — the artifact-DB rules (catalog read=view/write=owner;
                        requests read=view/write=interact).
- ``db-schema.md``    — the generalised queue/catalog schema doc.
- ``catalog.json``    — the seed catalog derived from THIS workspace: one entry
                        per runnable composite ``{id, short, workspace, description,
                        parameters}``, built from the workbench's own
                        ``mcp_server.tool_list_composites`` seam.

The page's ``catalog`` DB collection is seeded from ``catalog.json`` by the owner
(or by Claude) once the page is published; the page reads it live at runtime.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vivarium_workbench.lib.atomic_io import atomic_write_text

# The page + its DB rules + schema doc ship as package template files so a wheel
# install carries them (see pyproject `[tool.hatch.build]` packages = [...]).
_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "runner"

_BUNDLE_TEMPLATES = ("index.html", "capabilities.json", "db-schema.md")


def _composite_description(row: dict[str, Any]) -> str:
    """A generic, workspace-agnostic one-liner for a composite catalog card.

    Prefer the composite's own ``description``; otherwise synthesise a neutral
    line from its id and declared parameter names (no model-specific wording)."""
    desc = row.get("description")
    if isinstance(desc, str) and desc.strip():
        return desc.strip()
    params = row.get("parameters") or {}
    names = ", ".join(sorted(params)) if isinstance(params, dict) and params else ""
    short = row.get("short") or row.get("name") or row.get("id") or "composite"
    if names:
        return f"Composite {short} with parameters: {names}."
    return f"Composite {short}."


def build_catalog(ws_root: Path) -> list[dict[str, Any]]:
    """The seed catalog for this workspace: one ``{id, short, workspace,
    description, parameters}`` entry per runnable composite, derived from the
    workbench's own ``tool_list_composites`` seam (so it matches exactly what the
    viva-local connector will accept as a ``run_simulation`` target)."""
    from vivarium_workbench.lib import mcp_server

    listed = mcp_server.tool_list_composites(ws_root)
    workspace = listed.get("workspace") or mcp_server.tool_whoami(ws_root).get("workspace")
    catalog: list[dict[str, Any]] = []
    for row in listed.get("composites", []) or []:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        catalog.append(
            {
                "id": row["id"],
                "short": row.get("short") or "",
                "workspace": workspace,
                "description": _composite_description(row),
                "parameters": row.get("parameters") or {},
            }
        )
    catalog.sort(key=lambda c: c.get("short") or c.get("id") or "")
    return catalog


def build_runner_bundle(ws_root: Path, out_dir: Path) -> dict[str, Any]:
    """Emit the runner bundle for ``ws_root`` into ``out_dir``; return a summary.

    Writes ``index.html``, ``capabilities.json`` and ``db-schema.md`` (copied from
    the package templates) plus ``catalog.json`` (seeded from the workspace). All
    writes go through :func:`atomic_write_text`. Returns
    ``{out, files: [...], composites: N}``."""
    ws_root = Path(ws_root).resolve()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    files: list[str] = []
    for name in _BUNDLE_TEMPLATES:
        atomic_write_text(out_dir / name, (_TEMPLATE_DIR / name).read_text(encoding="utf-8"))
        files.append(name)

    catalog = build_catalog(ws_root)
    atomic_write_text(out_dir / "catalog.json", json.dumps(catalog, indent=2) + "\n")
    files.append("catalog.json")

    return {"out": str(out_dir.resolve()), "files": files, "composites": len(catalog)}
