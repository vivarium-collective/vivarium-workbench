"""Task 2: scoped capability accessors + the ``plugin_access`` dependency."""
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from vivarium_workbench.api.deps import get_workspace
from vivarium_workbench.plugins.access import PluginAccess, plugin_access
from vivarium_workbench.plugins.base import PluginContributions


def _app(caps, tmp_path, captured):
    app = FastAPI()
    app.dependency_overrides[get_workspace] = lambda: tmp_path
    app.state.plugin_capabilities = {"p": list(caps)}

    @app.get("/probe")
    def probe(access: PluginAccess = Depends(plugin_access("p"))):
        captured["access"] = access
        return {"ok": True}

    return app


def _get(caps, tmp_path, url="/probe"):
    cap = {}
    r = TestClient(_app(caps, tmp_path, cap)).get(url)
    assert r.status_code == 200, r.text
    return cap["access"]


def test_declared_accessor_present_undeclared_absent(tmp_path):
    a = _get(["runs.db:read"], tmp_path)
    assert hasattr(a, "runs")
    assert not hasattr(a, "registry")
    assert not hasattr(a, "graph")
    assert a.context == {"run": None, "study": None, "investigation": None}


def test_registry_run_gated(tmp_path):
    ro = _get(["registry:read"], tmp_path)
    assert hasattr(ro.registry, "composites") and hasattr(ro.registry, "processes")
    assert not hasattr(ro.registry, "run")
    rw = _get(["registry:read", "registry:run"], tmp_path)
    assert hasattr(rw.registry, "run")


def test_registry_run_only_exposes_only_run(tmp_path):
    a = _get(["registry:run"], tmp_path)
    assert hasattr(a.registry, "run")
    assert not hasattr(a.registry, "composites")
    assert not hasattr(a.registry, "processes")


def test_runs_enumerate_and_context_default(tmp_path, monkeypatch):
    from vivarium_workbench.lib import simulations_index as si

    rows = [{"run_id": "r1", "studies": ["s1"]}, {"run_id": "r2", "studies": ["s2"]}]
    monkeypatch.setattr(si, "build_simulations_data",
                        lambda ws, **kw: {"simulations": rows, "current": None})
    a = _get(["runs.db:read"], tmp_path, "/probe?run=r2&study=s1")
    assert [r["run_id"] for r in a.runs.list()] == ["r1", "r2"]  # context is a default, not a filter
    assert [r["run_id"] for r in a.runs.list(study="s1")] == ["r1"]
    assert a.runs.context_run == "r2"
    assert a.runs.read("r1")["run_id"] == "r1"
    assert _get(["runs.db:read"], tmp_path).runs.context_run is None


def test_graph_requires_capability(tmp_path, monkeypatch):
    assert not hasattr(_get(["runs.db:read"], tmp_path), "graph")
    from vivarium_workbench.lib import investigation_graph_views as igv

    monkeypatch.setattr(igv, "build_investigation_graph",
                        lambda ws, slug: ({"slug": slug}, 200))
    a = _get(["investigation-graph:read"], tmp_path, "/probe?investigation=inv1")
    assert a.graph.get() == {"slug": "inv1"}
    assert a.graph.get("other") == {"slug": "other"}


def test_loader_records_capabilities_on_app_state():
    from vivarium_workbench.plugins.loader import _record_capabilities

    app = FastAPI()
    c = PluginContributions(name="p")
    c.capabilities = ["runs.db:read"]
    _record_capabilities(app, [c])
    assert app.state.plugin_capabilities == {"p": ["runs.db:read"]}


def test_registry_run_threads_steps_and_emit_paths(tmp_path, monkeypatch):
    from vivarium_workbench.lib import cli_runs

    calls = []

    def fake(ws, spec_id, **kw):
        calls.append((spec_id, kw))
        return {}, 200

    monkeypatch.setattr(cli_runs, "run_composite", fake)
    for caps in (["registry:run"], ["registry:read", "registry:run"]):
        calls.clear()
        a = _get(caps, tmp_path)
        a.registry.run("some-composite", steps=60, emit_paths=["a/b"])
        a.registry.run("some-composite")
        assert calls[0][1]["steps"] == 60
        assert calls[0][1]["emit_paths"] == ["a/b"]
        assert calls[1][1]["steps"] == 5
        assert calls[1][1]["emit_paths"] is None
