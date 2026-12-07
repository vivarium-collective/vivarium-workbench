"""``vwb mcp`` — the local MCP server over a workspace (lib/mcp_server.py).

The tool bodies are plain functions, so these test them directly against a
scaffolded workspace without fastmcp or a live run. The detached-run path
(run_simulation with a real execution) is covered by the smoke suite, which
drives the same ``cli_runs.run_composite`` seam.
"""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from vivarium_workbench.lib import mcp_server
from vivarium_workbench.lib import smoke


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="mcp-ws")


def test_whoami_is_local_and_anonymous(ws: Path):
    who = mcp_server.tool_whoami(ws)
    assert who["backend"] == "local-workbench"
    assert who["workspace"] == "mcp-ws"
    assert who["anonymous"] is True
    assert who["workspace_path"] == str(ws)


def test_whoami_reports_the_real_package_version(ws: Path):
    """Regression: ``__version__`` was a hardcoded "0.1.0" that set_version.sh
    never bumped, so whoami misreported the backend version. It now derives from
    the installed distribution, so it tracks pyproject and is never "0.1.0"."""
    from importlib.metadata import version

    import vivarium_workbench

    expected = version("vivarium-workbench")
    assert vivarium_workbench.__version__ == expected
    assert vivarium_workbench.__version__ != "0.1.0"
    assert mcp_server.tool_whoami(ws)["workbench_version"] == expected


def test_catalog_returns_modules_without_raising(ws: Path):
    cat = mcp_server.tool_catalog(ws)
    assert cat["workspace"] == "mcp-ws"
    assert isinstance(cat["modules"], list)  # may be empty for a minimal ws, never missing


def test_list_composites_surfaces_scaffold_composites_by_short_name(ws: Path):
    out = mcp_server.tool_list_composites(ws)
    assert out["workspace"] == "mcp-ws"
    shorts = {c["short"] for c in out["composites"]}
    # the scaffold ships both demos; each row carries a full dotted id too
    assert {"increase-demo", "lotka-volterra"} <= shorts
    lv = next(c for c in out["composites"] if c["short"] == "lotka-volterra")
    assert lv["id"] == "pbg_smoke.composites.lotka-volterra"


def test_run_simulation_resolves_a_short_name_to_the_full_id(ws: Path):
    resolved, err = mcp_server._resolve_composite_id(ws, "lotka-volterra")
    assert err is None
    assert resolved == "pbg_smoke.composites.lotka-volterra"
    # a full id passes through untouched, even without a catalog scan
    passed, err2 = mcp_server._resolve_composite_id(ws, "pbg_smoke.composites.increase-demo")
    assert err2 is None and passed == "pbg_smoke.composites.increase-demo"


def test_run_simulation_unknown_short_name_is_a_clean_error_with_options(ws: Path):
    resolved, err = mcp_server._resolve_composite_id(ws, "no-such-composite")
    assert resolved is None
    assert "not found" in err["error"]
    assert "lotka-volterra" in err["available"]


def test_run_composite_rejects_missing_id(ws: Path):
    assert "error" in mcp_server.tool_run_composite(ws, "")


def test_run_status_rejects_missing_id(ws: Path):
    assert "error" in mcp_server.tool_run_status(ws, "")


def test_run_status_unknown_run_is_a_clean_error(ws: Path):
    out = mcp_server.tool_run_status(ws, "does-not-exist")
    assert "error" in out
    assert out["run_id"] == "does-not-exist"


def test_list_runs_on_fresh_workspace_does_not_raise(ws: Path):
    out = mcp_server.tool_list_runs(ws)
    assert isinstance(out.get("runs"), list)


def test_fetch_results_rejects_missing_id(ws: Path):
    assert "error" in mcp_server.tool_fetch_results(ws, "")


def test_fetch_results_unknown_run_is_a_clean_error(ws: Path):
    # no raise; surfaces the status error and never fabricates observables
    out = mcp_server.tool_fetch_results(ws, "does-not-exist")
    assert out["run_id"] == "does-not-exist"
    assert "error" in out
    assert "series" not in out


def test_tool_surface_overlaps_viva_mcp_names():
    # the names a client/skill fails over to must be stable and viva-mcp-shaped
    assert set(mcp_server.TOOLS) == {
        "whoami", "catalog", "list_composites", "run_simulation",
        "simulation_status", "list_simulations", "fetch_results",
    }
    for _name, (fn, desc) in mcp_server.TOOLS.items():
        assert callable(fn) and isinstance(desc, str) and desc


def test_build_mcp_requires_the_extra_with_a_clear_message(ws: Path, monkeypatch):
    # simulate the extra being absent: make `from fastmcp import FastMCP` fail
    import builtins

    real_import = builtins.__import__

    def _blocked(name, *a, **k):
        if name == "fastmcp":
            raise ModuleNotFoundError("No module named 'fastmcp'")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", _blocked)
    with pytest.raises(ModuleNotFoundError, match=r"vivarium-workbench\[mcp\]"):
        mcp_server.build_mcp(ws)


@pytest.mark.skipif(
    importlib.util.find_spec("fastmcp") is None, reason="fastmcp (the mcp extra) not installed"
)
def test_build_mcp_wires_the_tools_when_fastmcp_present(ws: Path):
    mcp = mcp_server.build_mcp(ws)
    assert mcp is not None
    import asyncio

    tools = asyncio.run(mcp.list_tools())
    names = {getattr(t, "name", t) for t in tools}
    assert {
        "whoami", "catalog", "list_composites", "run_simulation",
        "simulation_status", "fetch_results",
    } <= names
