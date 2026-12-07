"""HTTP routes for the three built-in viewer plugins: ``viewers`` / ``simularium`` /
``saved-visualizations``.

Each plugin owns its own ``/api/plugins/<name>/`` namespace (the loader namespaces it) and
is a thin seam over ``lib.analysis_viewers`` / ``analysis_tools`` / ``saved_visualizations`` —
discovery and launch happen in the workspace env worker; these never touch workspace Python
directly. The ``viewers`` launcher reads the request context (``study`` / ``run``) via its
scoped ``plugin_access`` accessor to scope a launch. The workspace root is resolved via
``api.deps.get_workspace`` — the sanctioned pattern.

These used to be one always-on ``viewers-bridge`` plugin. They are now three independent,
opt-in plugins (enable per workspace via ``workspace.yaml`` ``plugins: [...]``), so each
viewer stands alone in the rail with no umbrella row.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from vivarium_workbench.api.deps import get_workspace
from vivarium_workbench.lib import analysis_tools, analysis_viewers, saved_visualizations
from vivarium_workbench.plugins.access import PluginAccess, plugin_access

# --- viewers: the generic contributed analysis-viewer launcher -------------------------
viewers_router = APIRouter()
_viewers_access = plugin_access("viewers")


class ViewerLaunchRequest(BaseModel):
    id: str


@viewers_router.get("/viewers")
def list_viewers(
    access: PluginAccess = Depends(_viewers_access),
    ws: Path = Depends(get_workspace),
) -> list[dict]:
    """GET /api/plugins/viewers/viewers — JSON-safe descriptors for the current context.
    Best-effort: an unavailable env worker yields ``[]`` (never a 500)."""
    return analysis_viewers.viewers_public(ws)


@viewers_router.post("/launch")
def launch_viewer(
    body: ViewerLaunchRequest,
    request: Request,
    access: PluginAccess = Depends(_viewers_access),
    ws: Path = Depends(get_workspace),
) -> dict:
    """POST /api/plugins/viewers/launch — resolve a launcher viewer's ``id`` in the env
    worker, threading the current ``study`` / ``run`` context and a request-derived
    ``public_base`` through to the contributor's ``launch`` callable."""
    public_base = str(request.base_url).rstrip("/")
    return analysis_viewers.resolve_launch(
        ws,
        body.id,
        study=access.context.get("study"),
        run=access.context.get("run"),
        ctx={"public_base": public_base},
    )


# --- simularium: the built-in Simularium embed -----------------------------------------
simularium_router = APIRouter()


@simularium_router.get("/simularium")
def simularium_viewer(ws: Path = Depends(get_workspace)) -> list[dict]:
    """GET /api/plugins/simularium/simularium — the built-in Simularium embed tool(s),
    each with its matched ``*.simularium`` candidates. ``[]`` when the workspace has none
    (so the panel hides itself). Delegates to ``build_analysis_tools`` (honors
    ``ui.analysis_tools_exclude``); fail-soft."""
    try:
        return [t for t in analysis_tools.build_analysis_tools(ws)
                if t.get("kind") == "embed-simularium"]
    except Exception:
        return []


# --- saved-visualizations: 3D scene packs + report cards -------------------------------
saved_router = APIRouter()


@saved_router.get("/saved-visualizations")
def saved_viz(ws: Path = Depends(get_workspace)) -> dict:
    """GET /api/plugins/saved-visualizations/saved-visualizations — ``{saved, report_cards}``
    (3D scene packs + report cards) from ``lib.saved_visualizations``. Fail-soft."""
    try:
        return saved_visualizations.build_saved_visualizations(ws)
    except Exception:
        return {"saved": [], "report_cards": []}
