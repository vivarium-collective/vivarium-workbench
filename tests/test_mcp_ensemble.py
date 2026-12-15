"""``vwb mcp call run_ensemble`` — the local ensemble-sweep tool (lib/mcp_server.py).

``run_ensemble`` is a thin wrapper over
``viva_basic_processes.ensemble.run_ensemble``: it drives a composite over a
parameter grid and returns the gathered grid (per-cell reduced observable +
min/max/spread). The primitive lives in viva-basic-processes, which is NOT a
workbench dependency, so the wrapper lazy-imports it and translates a missing
package or a bad argument into a clean ``{"error": ...}`` dict — the same
landing-call contract the other ``mcp_server`` tools follow. These tests pin the
wrapper's own behavior (arg validation, error translation, passthrough) with a
fake primitive, so they never need viva-basic-processes installed.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from vivarium_workbench.lib import mcp_server
from vivarium_workbench.lib import smoke


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="mcp-ws")


def _install_fake_ensemble(monkeypatch, run_ensemble) -> None:
    """Put a fake ``viva_basic_processes.ensemble`` on ``sys.modules`` so the
    wrapper's lazy import resolves to ``run_ensemble`` (no real package needed)."""
    pkg = types.ModuleType("viva_basic_processes")
    mod = types.ModuleType("viva_basic_processes.ensemble")
    mod.run_ensemble = run_ensemble  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "viva_basic_processes", pkg)
    monkeypatch.setitem(sys.modules, "viva_basic_processes.ensemble", mod)


def test_run_ensemble_rejects_missing_generator(ws: Path):
    out = mcp_server.tool_run_ensemble(
        ws, "", sweep={"severity": [0, 1]}, observable="parameters.PB"
    )
    assert "error" in out


def test_run_ensemble_rejects_missing_observable(ws: Path):
    out = mcp_server.tool_run_ensemble(
        ws, "sepsis_sbml", sweep={"severity": [0, 1]}, observable=""
    )
    assert "error" in out


def test_run_ensemble_rejects_missing_sweep_pointing_at_run_simulation(ws: Path):
    out = mcp_server.tool_run_ensemble(
        ws, "sepsis_sbml", sweep=None, observable="parameters.PB"
    )
    assert "error" in out
    # a single run is run_simulation's job — say so, so the empty sweep lands somewhere
    assert "run_simulation" in str(out["error"])


def test_run_ensemble_rejects_empty_sweep(ws: Path):
    out = mcp_server.tool_run_ensemble(
        ws, "sepsis_sbml", sweep={}, observable="parameters.PB"
    )
    assert "error" in out


def test_run_ensemble_missing_package_is_a_clean_error(ws: Path, monkeypatch):
    # Force the lazy import to fail (deterministic even if the package is present).
    monkeypatch.setitem(sys.modules, "viva_basic_processes", None)
    monkeypatch.setitem(sys.modules, "viva_basic_processes.ensemble", None)
    out = mcp_server.tool_run_ensemble(
        ws, "sepsis_sbml", sweep={"severity": [0, 1]}, observable="parameters.PB"
    )
    assert "error" in out
    assert "viva-basic-processes" in str(out["error"])


def test_run_ensemble_forwards_args_and_returns_the_grid(ws: Path, monkeypatch):
    captured: dict = {}

    def fake_run_ensemble(
        generator, sweep, observable, *, reduce, steps, interval,
        executor, max_concurrency,
    ):
        captured.update(
            generator=generator, sweep=sweep, observable=observable,
            reduce=reduce, steps=steps, interval=interval,
            executor=executor, max_concurrency=max_concurrency,
        )
        return {
            "generator": generator, "observable": observable, "reduce": reduce,
            "axes": list(sweep.keys()), "cells": [], "n_cells": 0,
            "value_min": None, "value_max": None, "value_spread": None,
            "executor": executor,
        }

    _install_fake_ensemble(monkeypatch, fake_run_ensemble)

    out = mcp_server.tool_run_ensemble(
        ws, "sepsis_sbml", sweep={"severity": [0, 1, 3]}, observable="parameters.PB",
        reduce="max", steps=60, interval=10.0, executor="serial", max_concurrency=4,
    )
    assert out["n_cells"] == 0
    assert out["executor"] == "serial"
    assert captured == {
        "generator": "sepsis_sbml",
        "sweep": {"severity": [0, 1, 3]},
        "observable": "parameters.PB",
        "reduce": "max",
        "steps": 60,
        "interval": 10.0,
        "executor": "serial",
        "max_concurrency": 4,
    }


def test_run_ensemble_translates_a_value_error(ws: Path, monkeypatch):
    def fake_run_ensemble(*a, **k):
        raise ValueError("unknown executor 'nope'; choose 'serial' or 'ray'")

    _install_fake_ensemble(monkeypatch, fake_run_ensemble)
    out = mcp_server.tool_run_ensemble(
        ws, "g", sweep={"x": [1]}, observable="o", executor="nope"
    )
    assert "error" in out
    assert "unknown executor" in str(out["error"])


def test_run_ensemble_translates_a_missing_ray_runtime_error(ws: Path, monkeypatch):
    def fake_run_ensemble(*a, **k):
        raise RuntimeError("executor='ray' needs Ray installed")

    _install_fake_ensemble(monkeypatch, fake_run_ensemble)
    out = mcp_server.tool_run_ensemble(
        ws, "g", sweep={"x": [1]}, observable="o", executor="ray"
    )
    assert "error" in out
    assert "Ray" in str(out["error"])


def test_run_ensemble_is_registered_and_reachable_via_call_tool(ws: Path):
    assert "run_ensemble" in mcp_server.tool_names()
    # reachable through the generic dispatcher; missing sweep is a clean error, not KeyError
    out = mcp_server.call_tool(ws, "run_ensemble", {"generator": "g", "observable": "o"})
    assert "error" in out


def test_run_ensemble_accepts_composite_id_as_an_alias_for_generator(ws: Path, monkeypatch):
    captured: dict = {}

    def fake_run_ensemble(generator, sweep, observable, **k):
        captured["generator"] = generator
        return {"generator": generator, "cells": [], "n_cells": 0, "executor": "serial"}

    _install_fake_ensemble(monkeypatch, fake_run_ensemble)
    # a client that just called list_composites copies `composite_id`, not `generator`
    out = mcp_server.call_tool(
        ws, "run_ensemble",
        {"composite_id": "sepsis_sbml", "sweep": {"severity": [0, 1]}, "observable": "parameters.PB"},
    )
    assert "error" not in out
    assert captured["generator"] == "sepsis_sbml"
