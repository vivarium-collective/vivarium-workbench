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
from vivarium_workbench.lib import analysis_viewers, saved_visualizations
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


@router.get("/saved-visualizations")
def list_saved_visualizations(
    access: PluginAccess = Depends(_access),
    ws: Path = Depends(get_workspace),
) -> dict:
    """GET /api/plugins/viewers-bridge/saved-visualizations — the workspace's saved 3D scene
    packs + report cards (scanned from the runs DB / viz artifacts). This is the data source
    the 3D (bundle) viewer's run picker lists: each pack carries a ``pack_url`` and a
    ``viewer_bundle_package`` so a selected run opens in the matching contributed viewer.
    Best-effort: a scan error yields the empty shape (never a 500)."""
    try:
        return saved_visualizations.build_saved_visualizations(ws)
    except Exception:  # noqa: BLE001 — the picker degrades to "no saved runs", never a 500
        return {"saved": [], "report_cards": []}


@router.post("/launch")
def launch_viewer(
    body: ViewersBridgeLaunchRequest,
    request: Request,
    access: PluginAccess = Depends(_access),
    ws: Path = Depends(get_workspace),
) -> dict:
    """POST /api/plugins/viewers-bridge/launch — resolve a launcher viewer's ``id`` in the
    env worker, threading the current ``study`` / ``run`` context and a request-derived
    ``public_base`` through to the contributor's ``launch`` callable.

    A viewer that serves its own page on a loopback port and opts in with ``"proxy": true`` is
    hosted under the workbench's own address, the same way ``GET /api/analysis-viewer/{uid}/launch``
    does (``lib.viewer_proxy``): the page then works wherever the workbench is reached, and can
    call the workbench (the v2ecoli Explorer's chat does, through ``/api/chat/turn``)."""
    public_base = str(request.base_url).rstrip("/")
    result = analysis_viewers.resolve_launch(
        ws,
        body.id,
        study=access.context.get("study"),
        run=access.context.get("run"),
        ctx={"public_base": public_base},
    )
    if result.pop("proxy", False) and isinstance(result.get("url"), str):
        from vivarium_workbench.lib import viewer_proxy
        hosted = viewer_proxy.host_url(ws, body.id, result["url"], request.scope.get("root_path") or "")
        if hosted:
            result["url"] = hosted
    return result
