"""The workbench's LocalExecutor + its binding at the connector entry (viva-core executor seam)."""
from __future__ import annotations

import pathlib
import tempfile

import pytest

import viva_core.executor as ex
from vivarium_workbench.lib.local_executor import LocalExecutor, bind_local_executor


@pytest.fixture(autouse=True)
def _restore():
    prev = ex.set_executor(None)
    yield
    ex.set_executor(prev)


def test_forwards_call_to_pool(monkeypatch):
    seen = {}
    class _Pool:
        def call(self, ws, method, params=None):
            seen.update(ws=ws, method=method); return {"ok": method}
    monkeypatch.setattr("vivarium_workbench.lib.env_worker_pool.get_pool", lambda: _Pool())
    assert LocalExecutor().call("ws", "discover_composites") == {"ok": "discover_composites"}
    assert seen == {"ws": "ws", "method": "discover_composites"}


def test_translates_env_worker_unavailable(monkeypatch):
    from vivarium_workbench.lib.env_worker_client import EnvWorkerUnavailable
    class _Pool:
        def call(self, ws, method, params=None): raise EnvWorkerUnavailable("no worker")
    monkeypatch.setattr("vivarium_workbench.lib.env_worker_pool.get_pool", lambda: _Pool())
    with pytest.raises(ex.ExecutorUnavailable):
        LocalExecutor().call("ws", "x")


def test_run_forwards_to_cli_runs(monkeypatch):
    monkeypatch.setattr("vivarium_workbench.lib.cli_runs.run_study",
                        lambda ws, study, **kw: ({"study": study, "kw": kw}, 200))
    assert LocalExecutor().run_study("ws", "s1", steps=20) == ({"study": "s1", "kw": {"steps": 20}}, 200)


def test_connector_entry_binds_local_executor():
    from vivarium_workbench.lib import mcp_server, smoke
    with tempfile.TemporaryDirectory() as d:
        ws = smoke.scaffold_workspace(pathlib.Path(d), name="t")
        mcp_server.call_tool(ws, "whoami", {})
    assert isinstance(ex.current(), LocalExecutor)


def test_bind_is_idempotent():
    bind_local_executor(); first = ex.current()
    bind_local_executor(); assert ex.current() is first
