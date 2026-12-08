"""The ``viewers-bridge`` built-in plugin.

It surfaces the workspace's contributed ``workbench_viewers`` — the generic, repo-agnostic
"analysis viewers" discovered and launched in the env worker (``lib.analysis_viewers``) — as
the workbench's Explore surface. With ``viewer_rows`` in its UI manifest, the client renders
**one flat rail row per viewer** the ``/viewers`` route returns (each workspace's own explore
tools become first-class plugin entries), instead of a single aggregated panel.

It is an in-tree built-in (instantiated directly, never via an entry-point) but, like any
plugin, it is **opt-in**: it loads only when a workspace enables ``viewers-bridge`` in its
``workspace.yaml`` ``plugins:`` list or the ``VIVARIUM_WORKBENCH_PLUGINS`` env. It is no
longer always-on (see ``plugins.discovery.BUILTIN_PLUGIN_NAMES``), so a workspace with no
viewers never shows an empty Viewers surface.
"""
from __future__ import annotations

from vivarium_workbench.plugins.base import WorkbenchPlugin


class ViewersBridgePlugin(WorkbenchPlugin):
    name = "viewers-bridge"

    def register(self, reg) -> None:
        from vivarium_workbench.plugins.viewers_bridge.router import router

        # It reads the request context (study/run) to scope a launch; it does not run
        # composites, so runs.db:read is all it declares (capabilities are not a sandbox).
        reg.capabilities(["runs.db:read"])
        reg.api_router(router)           # routes → /api/plugins/viewers-bridge/*
        reg.static_dir("static")         # assets → /plugins/viewers-bridge/*
        reg.ui("ui-manifest.json")       # viewer_rows: one flat rail row per /viewers entry


__all__ = ["ViewersBridgePlugin"]
