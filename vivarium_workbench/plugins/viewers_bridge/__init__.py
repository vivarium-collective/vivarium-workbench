"""The built-in viewer plugins: ``viewers`` / ``simularium`` / ``saved-visualizations``.

These surface the workspace's analysis viewers as workbench plugin panels + routers —
the generic contributed ``workbench_viewers`` launcher (``lib.analysis_viewers``), the
built-in Simularium embed (``lib.analysis_tools``), and saved 3D scene packs + report
cards (``lib.saved_visualizations``). Together they are the Explore-tab replacement.

They ship in-tree (instantiated directly in ``plugins.discovery.builtin_plugins``, not via
an entry-point), but they are **opt-in like any plugin**: off by default, enabled per
workspace via ``workspace.yaml`` ``plugins: [...]`` (or ``VIVARIUM_WORKBENCH_PLUGINS``).
Each stands alone in the rail — there is no ``viewers-bridge`` umbrella plugin anymore.
"""
from __future__ import annotations

from vivarium_workbench.plugins.base import WorkbenchPlugin


class ViewersPlugin(WorkbenchPlugin):
    """The generic contributed-viewer launcher (``workbench_viewers``)."""

    name = "viewers"

    def register(self, reg) -> None:
        from vivarium_workbench.plugins.viewers_bridge.router import viewers_router

        # It reads the request context (study/run) to scope a launch; it does not run
        # composites, so runs.db:read is all it declares (capabilities are not a sandbox).
        reg.capabilities(["runs.db:read"])
        reg.api_router(viewers_router)        # → /api/plugins/viewers/*
        reg.static_dir("static")              # → /plugins/viewers/*
        reg.ui("viewers-manifest.json")


class SimulariumPlugin(WorkbenchPlugin):
    """The built-in Simularium trajectory embed."""

    name = "simularium"

    def register(self, reg) -> None:
        from vivarium_workbench.plugins.viewers_bridge.router import simularium_router

        reg.api_router(simularium_router)     # → /api/plugins/simularium/*
        reg.static_dir("static")              # → /plugins/simularium/*
        reg.ui("simularium-manifest.json")


class SavedVisualizationsPlugin(WorkbenchPlugin):
    """Saved 3D scene packs + report cards."""

    name = "saved-visualizations"

    def register(self, reg) -> None:
        from vivarium_workbench.plugins.viewers_bridge.router import saved_router

        reg.api_router(saved_router)          # → /api/plugins/saved-visualizations/*
        reg.static_dir("static")              # → /plugins/saved-visualizations/*
        reg.ui("saved-visualizations-manifest.json")


__all__ = ["ViewersPlugin", "SimulariumPlugin", "SavedVisualizationsPlugin"]
