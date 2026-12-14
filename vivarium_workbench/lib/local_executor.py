"""The workbench's concrete ``viva_core.executor.Executor`` — a thin forwarder.

viva-core's domain modules reach the host's run-execution layer through
``viva_core.executor.current()``; the workbench binds THIS executor at startup
(:func:`register_default`, called once when the package is imported). It only forwards to the existing
``env_worker_pool`` (workspace-env introspection) and ``cli_runs`` (run execution), so the local
behaviour is byte-for-byte what calling them directly does today. All the pool / detached-subprocess
/ warm-run machinery stays in the workbench as this class's private implementation. See the
viva-core ``docs/executor-seam.md``.
"""
from __future__ import annotations

from typing import Any

import viva_core.executor as _ex


class LocalExecutor:
    """Forwards viva-core's Executor ops to the workbench's run-execution layer."""

    def call(self, workspace: Any, method: str, params: "dict | None" = None) -> Any:
        from vivarium_workbench.lib.env_worker_client import EnvWorkerUnavailable
        from vivarium_workbench.lib.env_worker_pool import get_pool
        try:
            return get_pool().call(workspace, method, params)
        except EnvWorkerUnavailable as e:  # translate to the viva-core boundary error
            raise _ex.ExecutorUnavailable(str(e)) from e

    def run_study(self, workspace: Any, study: Any, **kwargs: Any) -> "tuple[dict, int]":
        from vivarium_workbench.lib import cli_runs
        return cli_runs.run_study(workspace, study, **kwargs)

    def run_composite(self, workspace: Any, spec_id: str, **kwargs: Any) -> "tuple[dict, int]":
        from vivarium_workbench.lib import cli_runs
        return cli_runs.run_composite(workspace, spec_id, **kwargs)

    def run_process(self, workspace: Any, address: str, **kwargs: Any) -> "tuple[dict, int]":
        from vivarium_workbench.lib import cli_runs
        return cli_runs.run_process(workspace, address, **kwargs)

    def rerun(self, workspace: Any, run_id: str, **kwargs: Any) -> "tuple[dict, int]":
        from vivarium_workbench.lib import cli_runs
        return cli_runs.rerun(workspace, run_id, **kwargs)


def register_default() -> None:
    """Register a :class:`LocalExecutor` as viva-core's process-wide default executor. Called
    once from ``vivarium_workbench/__init__.py`` so every path in this process — server, CLI,
    connector, tests, a direct library call — reaches it through ``viva_core.executor.current()``
    without needing an explicit bind. A test may still ``set_executor(...)`` a fake per context."""
    _ex.set_default_executor(LocalExecutor())
