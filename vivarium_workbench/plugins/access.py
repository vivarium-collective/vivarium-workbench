"""Scoped, capability-gated access for plugin routers.

A plugin declares capabilities (``PluginRegistry.capabilities``); a route then takes
``access: PluginAccess = Depends(plugin_access("<plugin-name>"))``. The ``runs`` /
``registry`` / ``graph`` attributes exist ONLY when the matching capability was declared
(``registry.run`` only with ``registry:run``). The context (``study`` / ``run`` /
``investigation`` query params) is a default, never a hard filter.

Not a security sandbox: plugins run in-process. This gates which attributes exist and wires
context; every accessor is a thin wrapper over an existing ``lib`` helper.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import Depends, Request

from vivarium_workbench.api.deps import get_workspace


class RunsAccess:
    def __init__(self, ws_root: Path, context: dict):
        self._ws = ws_root
        self.context_run: Optional[str] = context.get("run")

    def list(self, study: Optional[str] = None) -> list[dict]:
        from vivarium_workbench.lib import simulations_index

        rows = list(simulations_index.build_simulations_data(self._ws).get("simulations") or [])
        if study is not None:
            rows = [r for r in rows if study in (r.get("studies") or [])]
        return rows

    def read(self, run_id: str) -> dict:
        from vivarium_workbench.lib import simulations_index

        for r in self.list():
            if r.get("run_id") == run_id:
                return r
        raise simulations_index.RunNotFound(run_id)


class _RegistryRead:
    def __init__(self, ws_root: Path):
        self._ws = ws_root

    def composites(self) -> list[dict]:
        from vivarium_workbench.lib import composites_query

        return list((composites_query.composites_via_subprocess(self._ws) or {}).get("composites") or [])

    def processes(self) -> list[dict]:
        from vivarium_workbench.lib import registry

        return list(registry.build_registry(self._ws).get("processes") or [])


class _RegistryRun:
    def __init__(self, ws_root: Path):
        self._ws = ws_root

    def run(self, composite: str, params: Optional[dict] = None, *,
            steps: int = 5, emit_paths: Optional[list] = None) -> dict:
        from vivarium_workbench.lib import cli_runs

        body, status = cli_runs.run_composite(
            self._ws, composite, params=params, steps=int(steps), emit_paths=emit_paths)
        if status >= 400:
            raise RuntimeError(body.get("error") or f"run failed ({status})")
        return body


class _RegistryReadRun(_RegistryRead, _RegistryRun):
    pass


def _registry_access(ws_root: Path, caps: set):
    """Read methods only with ``registry:read``; ``.run`` only with ``registry:run``."""
    read, run = "registry:read" in caps, "registry:run" in caps
    cls = _RegistryReadRun if read and run else _RegistryRead if read else _RegistryRun
    return cls(ws_root)


class GraphAccess:
    def __init__(self, ws_root: Path, context: dict):
        self._ws = ws_root
        self._inv = context.get("investigation")

    def get(self, investigation: Optional[str] = None) -> dict:
        from vivarium_workbench.lib import investigation_graph_views

        slug = investigation or self._inv
        if not slug:
            raise ValueError("no investigation given and none in the request context")
        body, status = investigation_graph_views.build_investigation_graph(self._ws, slug)
        if status >= 400:
            raise RuntimeError(body.get("error") or f"graph unavailable ({status})")
        return body


class PluginAccess:
    """Attributes present iff declared; ``context`` is always present."""

    def __init__(self, ws_root: Path, capabilities, context: dict):
        self.context = context
        caps = set(capabilities or ())
        if "runs.db:read" in caps:
            self.runs = RunsAccess(ws_root, context)
        if caps & {"registry:read", "registry:run"}:
            self.registry = _registry_access(ws_root, caps)
        if "investigation-graph:read" in caps:
            self.graph = GraphAccess(ws_root, context)


def plugin_access(name: str):
    """Dependency factory: ``Depends(plugin_access("my-plugin"))``."""

    def _dep(
        request: Request,
        study: Optional[str] = None,
        run: Optional[str] = None,
        investigation: Optional[str] = None,
        ws: Path = Depends(get_workspace),
    ) -> PluginAccess:
        caps = (getattr(request.app.state, "plugin_capabilities", None) or {}).get(name, [])
        return PluginAccess(ws, caps, {"run": run, "study": study, "investigation": investigation})

    return _dep
