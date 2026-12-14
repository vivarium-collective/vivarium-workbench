"""The workbench's LocalExecutor + its registration as viva-core's process default."""
from __future__ import annotations

import pytest

import viva_core.executor as ex
from vivarium_workbench.lib.local_executor import LocalExecutor, register_default


@pytest.fixture(autouse=True)
def _restore():
    prev = ex.set_executor(None)
    prevd = ex.set_default_executor(None)
    yield
    ex.set_executor(prev)
    ex.set_default_executor(prevd)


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


def test_register_default_makes_current_a_local_executor():
    assert not ex.has_executor()            # fixture cleared context + default
    register_default()
    assert isinstance(ex.current(), LocalExecutor)


def test_context_override_beats_default():
    register_default()
    fake = object()
    ex.set_executor(fake)                   # type: ignore[arg-type]
    assert ex.current() is fake
