"""The ``viewers-bridge`` built-in plugin.

It surfaces the workspace's contributed ``workbench_viewers`` — the generic, repo-agnostic
"analysis viewers" discovered and launched in the env worker (``lib.analysis_viewers``) — as
a workbench plugin panel + router. This is the keystone of the Explore → plugins migration:
once every contributed view is a plugin panel, the core Explore tab can be retired without
losing any view.

Unlike a third-party plugin, the bridge is an **always-on built-in**: it replaces core
behavior, so it loads for every workspace without a ``workspace.yaml`` ``plugins:`` opt-in
(see ``plugins.discovery.builtin_plugins`` / ``BUILTIN_PLUGIN_NAMES`` and the enabled-filter
exemption in ``plugins.loader.load_plugins``). It is instantiated directly, never via an
entry-point.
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
        reg.ui("ui-manifest.json")       # one panel: bridge.js renders the viewers


__all__ = ["ViewersBridgePlugin"]
