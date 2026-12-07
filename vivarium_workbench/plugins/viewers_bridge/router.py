"""HTTP routes for the ``viewers-bridge`` plugin.

Every route is served under ``/api/plugins/viewers-bridge/`` (the loader namespaces it).
Both routes are thin seams over ``lib.analysis_viewers`` — discovery and launch happen in
the workspace's env worker; this never touches workspace Python directly.

Context (``study`` / ``run``) comes from the scoped ``plugin_access`` accessor (read from the
request query params). The workspace root is resolved via ``api.deps.get_workspace`` — the
sanctioned pattern — since ``PluginAccess`` does not expose it directly.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from vivarium_workbench.api.deps import get_workspace
from vivarium_workbench.lib import analysis_tools, analysis_viewers, saved_visualizations
from vivarium_workbench.plugins.access import PluginAccess, plugin_access

router = APIRouter()

_access = plugin_access("viewers-bridge")


class ViewersBridgeLaunchRequest(BaseModel):
    id: str


@router.get("/viewers")
def list_viewers(
    access: PluginAccess = Depends(_access),
    ws: Path = Depends(get_workspace),
) -> list[dict]:
    """GET /api/plugins/viewers-bridge/viewers — JSON-safe descriptors for the current
    context. Best-effort: an unavailable env worker yields ``[]`` (never a 500)."""
    return analysis_viewers.viewers_public(ws)


@router.post("/launch")
def launch_viewer(
    body: ViewersBridgeLaunchRequest,
    request: Request,
    access: PluginAccess = Depends(_access),
    ws: Path = Depends(get_workspace),
) -> dict:
    """POST /api/plugins/viewers-bridge/launch — resolve a launcher viewer's ``id`` in the
    env worker, threading the current ``study`` / ``run`` context and a request-derived
    ``public_base`` through to the contributor's ``launch`` callable."""
    public_base = str(request.base_url).rstrip("/")
    return analysis_viewers.resolve_launch(
        ws,
        body.id,
        study=access.context.get("study"),
        run=access.context.get("run"),
        ctx={"public_base": public_base},
    )


@router.get("/simularium")
def simularium_viewer(
    access: PluginAccess = Depends(_access),
    ws: Path = Depends(get_workspace),
) -> list[dict]:
    """GET /api/plugins/viewers-bridge/simularium — the built-in Simularium embed tool(s),
    each with its matched ``*.simularium`` candidates. ``[]`` when the workspace has none
    (so the panel hides itself). Reuses ``lib.analysis_tools`` discovery; fail-soft."""
    try:
        sims = analysis_tools._simularium_candidates(ws)
        out = []
        for t in analysis_tools.builtin_tools():
            if "simularium" not in (t.get("requires") or []):
                continue
            matched = analysis_tools.match(t["requires"], sims)
            if matched:
                out.append({**t, "matched": matched})
        return out
    except Exception:
        return []


@router.get("/saved-visualizations")
def saved_viz(
    access: PluginAccess = Depends(_access),
    ws: Path = Depends(get_workspace),
) -> dict:
    """GET /api/plugins/viewers-bridge/saved-visualizations — ``{saved, report_cards}``
    (3D scene packs + report cards) from ``lib.saved_visualizations``. Fail-soft."""
    try:
        return saved_visualizations.build_saved_visualizations(ws)
    except Exception:
        return {"saved": [], "report_cards": []}
