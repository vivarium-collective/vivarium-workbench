"""``vwb mcp`` — the local MCP server over a workspace (lib/mcp_server.py).

The tool bodies are plain functions, so these test them directly against a
scaffolded workspace without fastmcp or a live run. The detached-run path
(run_simulation with a real execution) is covered by the smoke suite, which
drives the same ``cli_runs.run_composite`` seam.
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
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
    # feedback #6: each row exposes the declared parameters (types + defaults) so a
    # caller can propose valid run_simulation(params=...) overrides
    assert set(lv["parameters"]) >= {"alpha", "beta", "delta", "gamma"}
    assert lv["parameters"]["alpha"].get("default") is not None


def test_catalog_fills_process_classes_for_the_installed_module(ws: Path):
    # feedback #7: registry entries carry no class list; the catalog now fills each
    # module's classes from the workspace's registered processes (was null).
    cat = mcp_server.tool_catalog(ws)
    installed = [m for m in cat["modules"] if m.get("installed")]
    classes = {c for m in installed for c in (m.get("classes") or [])}
    assert "LotkaVolterraProcess" in classes


def test_whoami_suggests_the_run_loop_on_a_fresh_workspace(ws: Path):
    # orientation as DATA: a fresh scaffold has no studies/investigations, so the
    # suggestions point at the composite-run loop, with orient as the anchor.
    sugg = mcp_server.tool_whoami(ws)["suggested_next"]
    assert isinstance(sugg, list) and sugg
    tools = [s["tool"] for s in sugg]
    assert "list_composites" in tools and "run_simulation" in tools
    assert tools[-1] == "orient"
    # every suggestion names a REAL tool and gives a reason
    for s in sugg:
        assert s["tool"] in mcp_server.TOOLS and s["why"]


def test_catalog_carries_the_same_suggested_next(ws: Path):
    cat = mcp_server.tool_catalog(ws)["suggested_next"]
    who = mcp_server.tool_whoami(ws)["suggested_next"]
    assert [s["tool"] for s in cat] == [s["tool"] for s in who]


def test_suggested_next_points_at_studies_and_investigations_when_present(ws: Path):
    from vivarium_workbench.lib import mcp_study

    # place the fixtures exactly where the cheap slug-globs look
    sdir = mcp_study._studies_dir(ws) / "demo"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "study.yaml").write_text("name: demo\n", encoding="utf-8")
    idir = mcp_study._layout_dir(ws, "investigations", "investigations") / "probe"
    idir.mkdir(parents=True, exist_ok=True)
    (idir / "investigation.yaml").write_text("name: probe\n", encoding="utf-8")

    by_tool = {s["tool"]: s for s in mcp_server.tool_whoami(ws)["suggested_next"]}
    assert "list_studies" in by_tool and "list_investigations" in by_tool
    # the actionable entries carry the concrete slug the client needs
    assert by_tool["study_results"]["args"]["slug"] == "demo"
    assert by_tool["discovery_status"]["args"]["investigation"] == "probe"
    # with real state, the fresh-workspace run-loop prompt drops out
    assert "list_composites" not in by_tool


def test_list_simulators_returns_installed_process_classes(ws: Path):
    # feedback #8: a local reading of viva-mcp's list_simulators
    out = mcp_server.tool_list_simulators(ws)
    assert out["workspace"] == "mcp-ws"
    names = {s["name"] for s in out["simulators"]}
    assert "LotkaVolterraProcess" in names
    lv = next(s for s in out["simulators"] if s["name"] == "LotkaVolterraProcess")
    assert lv["address"] == "pbg_smoke.processes.LotkaVolterraProcess"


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


def test_fetch_results_falls_back_to_the_runs_zarr_store(ws: Path):
    # A run that went through the XArray emitter writes its time series to
    # .pbg/runs/<run_id>/store.zarr, NOT into composite-runs.db. fetch_results used
    # to read only the db and returned an empty catalog for such a completed run;
    # it must now fall back to the run's own store.
    xr = pytest.importorskip("xarray")
    pytest.importorskip("zarr")
    DataTree = getattr(xr, "DataTree", None) or pytest.importorskip("datatree").DataTree
    from vivarium_workbench.lib import composite_runs
    from viva_core.workspace_paths import WorkspacePaths

    paths = WorkspacePaths.load(ws)
    rid = "zarr-run-1"
    # 1. a completed run row so tool_run_status resolves "completed" (not an error),
    #    but with NO sqlite history series.
    db = paths.pbg / "composite-runs.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = composite_runs.connect(str(db))
    composite_runs.save_metadata(conn, spec_id="x.comp", run_id=rid, params={},
                                 label="", started_at=0.0, n_steps=2)
    composite_runs.complete_metadata(conn, run_id=rid, n_steps=2, status="completed")
    conn.commit()
    conn.close()
    # 2. the run's zarr store in the XArray layout (what _resolve_run_source finds).
    base = "experiment_id=E/variant=0/lineage_seed=0"
    tree = DataTree.from_dict({
        base: xr.Dataset({"time_gen=1": ("t", [0.0, 1.0, 2.0])}),
        f"{base}/stores/P1": xr.Dataset({"generation=1": ("t", [1.0, 5.0, 2.0])}),
    })
    run_dir = paths.pbg / "runs" / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    tree.to_zarr(str(run_dir / "store.zarr"))
    # 3. fetch_results surfaces the zarr observables + a series — not an empty list.
    out = mcp_server.tool_fetch_results(ws, rid)
    assert out["status"] == "completed", out
    found = {o["path"] for o in out.get("observables", [])}
    assert any("P1" in p for p in found), out
    assert out.get("series"), out  # the scalar series was read from the zarr


def test_fetch_results_unknown_run_is_a_clean_error(ws: Path):
    # no raise; surfaces the status error and never fabricates observables
    out = mcp_server.tool_fetch_results(ws, "does-not-exist")
    assert out["run_id"] == "does-not-exist"
    assert "error" in out
    assert "series" not in out


def test_install_module_names_a_python_version_mismatch(ws: Path, monkeypatch):
    # A requires-python mismatch (spatio-flux on 3.13) surfaces from pip/uv as an
    # opaque "no matching distribution found". install_module should name the real
    # cause instead, so Claude can relay a next step.
    import shutil
    import subprocess

    monkeypatch.setattr(shutil, "which", lambda _x: "/usr/bin/uv")  # pretend uv is present

    class _Fail:
        returncode = 1
        stderr = "error: No matching distribution found for spatio-flux"
        stdout = ""

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Fail())
    monkeypatch.setattr(mcp_server, "_pypi_requires_python", lambda _dist, _version: ">=3.11,<3.13")

    out = mcp_server.tool_install_module(ws, "spatio-flux")
    assert out["ok"] is False
    assert ">=3.11,<3.13" in out["error"] and "Python" in out["error"]
    assert "hint" in out


def test_run_status_adds_wiring_hint_for_maybe_vs_overwrite_conflict(ws: Path, monkeypatch):
    # A store wired as both a maybe[...] input and an overwrite[...] output of one
    # process fails realize with an opaque "cannot resolve two different wrappings";
    # the status tool should attach an actionable hint.
    from vivarium_workbench.lib import composite_run_views

    monkeypatch.setattr(
        composite_run_views, "build_composite_run_status",
        lambda ws_root, run_id: (
            {"run_id": run_id, "status": "failed",
             "error": "cannot resolve two different wrappings: Maybe vs Overwrite"}, 200),
    )
    out = mcp_server.tool_run_status(ws, "r1")
    assert out["status"] == "failed"
    assert "wiring_hint" in out and "output" in out["wiring_hint"].lower()


def test_list_simulators_hides_figure_placeholders():
    # paper_figures report classes (spatio_flux ProcessSchematic / Tests / Emitter)
    # and anything marked kind: illustration are not runnable simulators — hide them
    # so the real process classes aren't buried in list_simulators.
    f = mcp_server._is_illustration_process
    assert f({"address": "local:!spatio_flux.paper_figures.ProcessSchematic"})
    assert f({"address": "local:!x.Foo", "kind": "illustration"})
    assert not f({"address": "local:!spatio_flux.processes.DiffusionAdvection", "kind": "process"})
    assert not f({"address": "local:!pbg_smoke.processes.LotkaVolterra"})


def test_tool_surface_overlaps_viva_mcp_names():
    # the run-loop names a client/skill fails over to must stay present and
    # viva-mcp-shaped (the study/investigation/discovery tools are additive — see
    # test_mcp_study); every tool must be callable with a non-empty description.
    assert {
        "whoami", "catalog", "list_composites", "list_simulators", "install_module",
        "run_simulation", "rerun", "simulation_status", "list_simulations",
        "fetch_results",
    } <= set(mcp_server.TOOLS)
    for _name, (fn, desc) in mcp_server.TOOLS.items():
        assert callable(fn) and isinstance(desc, str) and desc


def test_catalog_exposes_the_installable_curated_set(ws: Path):
    # C: catalog advertises the curated modules an agent can add with install_module
    from viva_core import curated_modules

    cat = mcp_server.tool_catalog(ws)
    keys = {m["key"] for m in cat["installable"]}
    assert keys == set(curated_modules.known_names())
    assert {"cpm", "munk", "tellurium"} <= keys


def test_install_module_all_blames_only_the_module_uv_names(ws: Path, monkeypatch):
    # With `all`, uv names the one module that does not fit this Python (its real
    # wording, uv 0.11). The hint must name that module, not the first one listed.
    import shutil
    import subprocess

    tail = (
        "  × No solution found when resolving dependencies:\n"
        "  ╰─▶ Because the current Python version (3.13.1) does not satisfy\n"
        "      Python>=3.11,<3.13 and spatio-flux==1.5.5 depends on Python>=3.11,<3.13, we can\n"
        "      conclude that spatio-flux==1.5.5 cannot be used."
    )
    monkeypatch.setattr(shutil, "which", lambda _x: "/usr/bin/uv")
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, stdout="", stderr=tail)
    )
    rp = {"viva-tellurium": ">=3.12", "viva-munk": ">=3.11", "viva-cpm": ">=3.12", "spatio-flux": "<3.13,>=3.11"}
    monkeypatch.setattr(mcp_server, "_pypi_requires_python", lambda dist, _version: rp[dist])

    out = mcp_server.tool_install_module(ws, "all")
    assert out["ok"] is False
    assert out["error"].startswith("spatio-flux needs Python <3.13,>=3.11")
    assert "spatio-flux" in out["hint"]


def test_install_module_rejects_a_non_curated_package(ws: Path):
    # C is gated: it must never pip-install an arbitrary name — refuse, and offer the
    # curated list, without shelling out.
    out = mcp_server.tool_install_module(ws, "requests")
    assert out["ok"] is False
    assert "curated" in out["error"]
    assert {m["key"] for m in out["installable"]} >= {"cpm", "munk"}


def test_install_module_resolves_key_and_dist_then_installs(ws: Path, monkeypatch):
    # a valid key ('cpm') or dist ('viva-cpm') both resolve to the one dist, and the
    # install runs viva-core's pinned, config-free uv command into THIS interpreter's
    # env, from a directory outside the workspace, without uv index variables.
    import shutil
    import subprocess
    import sys

    from viva_core import curated_modules

    cpm = curated_modules.resolve(["cpm"])[0][0]
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/uv")
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(mcp_server, "_invalidate_registry", lambda _ws: None)
    monkeypatch.setenv("UV_EXTRA_INDEX_URL", "http://127.0.0.1:9/simple")

    for name in ("cpm", "viva-cpm"):
        calls.clear()
        out = mcp_server.tool_install_module(ws, name)
        assert out["ok"] is True and out["module"] == "viva-cpm"
        assert out["installed"] == [f"viva-cpm=={cpm.version}"]
        [(cmd, kw)] = calls
        assert cmd == [
            "uv", "pip", "install", "--no-config",
            "--default-index", "https://pypi.org/simple",
            "--python", sys.executable, f"viva-cpm=={cpm.version}",
        ]
        assert not Path(kw["cwd"]).resolve().is_relative_to(ws.resolve())
        assert "UV_EXTRA_INDEX_URL" not in kw["env"]


def test_install_module_all_installs_every_curated_module(ws: Path, monkeypatch):
    import shutil
    import subprocess

    from viva_core import curated_modules

    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/uv")
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(mcp_server, "_invalidate_registry", lambda _ws: None)
    out = mcp_server.tool_install_module(ws, "all")
    pins = [curated_modules.requirement(m) for m in curated_modules.CURATED_MODULES]
    assert out["ok"] is True and out["installed"] == pins
    [cmd] = calls
    assert cmd[-len(pins):] == pins


def _pypi_reachable() -> bool:
    import socket

    try:
        socket.create_connection(("pypi.org", 443), timeout=5).close()
        return True
    except OSError:
        return False


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
def test_install_module_ignores_workspace_uv_index_settings(ws: Path, tmp_path: Path, monkeypatch):
    # Live: a workspace uv.toml + [tool.uv.pip], a user-level uv.toml and the uv
    # index variables all point at a dead local index, and the connector runs from
    # the workspace. The tool's real uv command (forced to --dry-run, so nothing is
    # installed) must resolve from PyPI and never contact that index.
    import subprocess
    import sys

    if not _pypi_reachable():
        pytest.skip("pypi.org is not reachable")
    dead = "http://127.0.0.1:9/simple"
    # user-level config (read by uv unless --no-config; the neutral cwd does not stop it)
    for cfg in (tmp_path / "xdg" / "uv", tmp_path / "home" / ".config" / "uv"):
        cfg.mkdir(parents=True)
        (cfg / "uv.toml").write_text(f'index-url = "{dead}"\n')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    (ws / "uv.toml").write_text(f'index-url = "{dead}"\n')
    assert not (ws / "pyproject.toml").exists()
    (ws / "pyproject.toml").write_text(
        f'[project]\nname = "ws"\nversion = "0"\n\n[tool.uv.pip]\nextra-index-url = ["{dead}"]\n'
    )
    monkeypatch.chdir(ws)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    for v in ("UV_INDEX", "UV_INDEX_URL", "UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS"):
        monkeypatch.setenv(v, dead)

    real_run = subprocess.run
    seen = []

    def dry_run(cmd, **kw):
        proc = real_run([*cmd, "--dry-run"], **kw)
        seen.append(proc)
        return proc

    monkeypatch.setattr(subprocess, "run", dry_run)
    monkeypatch.setattr(mcp_server, "_invalidate_registry", lambda _ws: None)

    # controls: the same setup does redirect a plain uv install from the workspace,
    # and the user-level config alone redirects a plain install from a neutral dir
    ctl = real_run(
        ["uv", "pip", "install", "--dry-run", "--python", sys.executable, "viva-munk"],
        cwd=ws, capture_output=True, text=True, timeout=300,
    )
    assert "127.0.0.1" in ctl.stdout + ctl.stderr
    neutral = tmp_path / "neutral"
    neutral.mkdir()
    clean = {k: v for k, v in os.environ.items() if not k.startswith("UV_INDEX")
             and k not in ("UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS")}
    ctl2 = real_run(
        ["uv", "pip", "install", "--dry-run", "--python", sys.executable, "viva-munk"],
        cwd=neutral, env=clean, capture_output=True, text=True, timeout=300,
    )
    assert "127.0.0.1" in ctl2.stdout + ctl2.stderr

    out = mcp_server.tool_install_module(ws, "munk")
    [proc] = seen
    assert "127.0.0.1" not in proc.stdout + proc.stderr
    assert out["ok"] is True, out


def test_install_module_reports_a_failed_install(ws: Path, monkeypatch):
    import shutil
    import subprocess

    def fake_run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="No solution found")

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/uv")
    monkeypatch.setattr(subprocess, "run", fake_run)
    out = mcp_server.tool_install_module(ws, "munk")
    assert out["ok"] is False and out["module"] == "viva-munk"
    assert "No solution found" in out["detail"]


def test_run_with_params_then_fetch_figure_then_rerun(ws: Path):
    # feedback #4/#3/#5 end-to-end: a param override is accepted (not an
    # "unexpected argument"), fetch_results carries the figure, and rerun makes a
    # new run from an old one with a changed parameter.
    run = mcp_server.tool_run_composite(
        ws, "lotka-volterra", steps=20, params={"alpha": 1.5}, wait=True, timeout=180
    )
    assert run.get("status") == "completed", run
    rid = run["run_id"]

    fetched = mcp_server.tool_fetch_results(ws, rid)
    assert fetched["status"] == "completed"
    assert fetched.get("series")  # #3: trajectory present
    # F5: viz_html (a full Plotly page) is OFF by default on the --json path — it
    # dominated agent context; figures are drawn from `series` in a cell.
    assert fetched.get("viz_html") is None
    # ...but include_viz=True still embeds the detached run's figure for whoever wants it.
    viz = mcp_server.tool_fetch_results(ws, rid, include_viz=True).get("viz_html")
    assert viz, "include_viz=True should carry the run's figure for a detached run"
    blob = json.dumps(viz)
    assert "cdn.jsdelivr" in blob and "cdn.plot.ly" not in blob  # #2: portable CDN

    rerun = mcp_server.tool_rerun(ws, rid, params={"alpha": 0.9}, wait=True, timeout=180)
    assert rerun.get("status") == "completed", rerun
    assert rerun["run_id"] != rid
    assert rerun.get("source_run_id") == rid


def test_rerun_rejects_missing_id(ws: Path):
    assert "error" in mcp_server.tool_rerun(ws, "")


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
    install = next(t for t in tools if t.name == "install_module")
    assert install.annotations.destructive_hint is True
    assert install.annotations.open_world_hint is True
    assert {
        "whoami", "catalog", "list_composites", "run_simulation",
        "simulation_status", "fetch_results",
    } <= names


def test_help_index_lists_every_tool(ws: Path):
    idx = mcp_server.tool_help(ws)
    assert set(idx["tools"]) == set(mcp_server.TOOLS)
    assert "help" in idx["tools"] and "run_simulation" in idx["tools"]


def test_help_for_a_tool_gives_params_aliases_and_an_example(ws: Path):
    h = mcp_server.tool_help(ws, "run_simulation")
    assert h["purpose"]
    params = {p["name"]: p for p in h["parameters"]}
    assert "ws_root" not in params  # the injected workspace arg is hidden
    assert params["composite_id"]["required"] is True
    assert set(params["composite_id"]["also_accepts"]) == {"composite", "id"}
    assert params["steps"]["default"] == 5
    assert h["example"]["params"]  # a worked, copyable call


def test_help_unknown_tool_reports_the_valid_set(ws: Path):
    h = mcp_server.tool_help(ws, "nope")
    assert "error" in h and "run_simulation" in h["tools"]


def test_help_reachable_through_call_tool(ws: Path):
    # the `vwb mcp call help tool=...` dispatch path
    h = mcp_server.call_tool(ws, "help", {"tool": "fetch_results"})
    assert h["tool"] == "fetch_results" and "parameters" in h


# --- composite-tool projection: typed params + names aligned to run_simulation --- #
def test_params_json_schema_projects_declared_parameters():
    js = mcp_server._params_json_schema({
        "hill_n": {"type": "number", "default": 3.0, "description": "Hill coefficient"},
        "mode": {"type": "string", "choices": ["fast", "slow"]},
        "n": {"type": "integer", "default": 5},
    })
    assert js["type"] == "object"
    props = js["properties"]
    assert props["hill_n"] == {"type": "number", "description": "Hill coefficient", "default": 3.0}
    assert props["mode"] == {"type": "string", "enum": ["fast", "slow"]}
    assert props["n"] == {"type": "integer", "default": 5}


def test_params_json_schema_empty_is_an_empty_object():
    assert mcp_server._params_json_schema(None) == {"type": "object", "properties": {}}
    assert mcp_server._params_json_schema({}) == {"type": "object", "properties": {}}


def test_list_composites_rows_project_run_simulation_names(ws: Path):
    # Each row names composite_id/steps exactly as run_simulation consumes them
    # (the param-alias table exists ONLY because these output/input names drifted),
    # and carries params_schema. So a row copies into a run with no renaming.
    rows = mcp_server.tool_list_composites(ws)["composites"]
    assert rows
    for r in rows:
        assert r["composite_id"] == r["id"]            # projected to the input name
        assert r["steps"] == r["default_n_steps"]
        assert r["params_schema"]["type"] == "object"
        assert "properties" in r["params_schema"]


def test_list_composites_params_schema_matches_declared_parameters(ws: Path):
    lv = next(c for c in mcp_server.tool_list_composites(ws)["composites"]
              if c["short"] == "lotka-volterra")
    # every declared parameter appears as a property in the projected schema
    assert set(lv["params_schema"]["properties"]) == set(lv["parameters"])
