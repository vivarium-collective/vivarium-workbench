"""``vwb mcp call`` (in-process) and ``lib/mcp_client`` (fastmcp wrapper).

The in-process call path (mcp_server.call_tool + the CLI) needs no fastmcp and is
tested fully. The fastmcp round-trip is covered by one test that skips when the
``mcp`` extra is absent (as in the default test env / CI).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from vivarium_workbench import cli
from vivarium_workbench.lib import mcp_client, mcp_server, smoke


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="starter")


# --- in-process dispatch ---------------------------------------------------- #
def test_call_tool_invokes_by_name(ws: Path):
    who = mcp_server.call_tool(ws, "whoami")
    assert who["backend"] == "local-workbench"
    comps = mcp_server.call_tool(ws, "list_composites")
    assert any(c["short"] == "lotka-volterra" for c in comps["composites"])


def test_call_tool_passes_params(ws: Path):
    out = mcp_server.call_tool(ws, "run_simulation",
                               {"composite_id": "lotka-volterra", "steps": 5, "wait": True})
    assert out["status"] == "completed" and out["run_id"]


def test_call_tool_accepts_guessed_param_aliases(ws: Path):
    # Claude copies list_composites' `id`/`default_n_steps` (and catalog's `key`)
    # into the next call; accept them as aliases so the first call lands.
    out = mcp_server.call_tool(ws, "run_simulation",
                               {"composite": "lotka-volterra", "n_steps": 5, "wait": True})
    assert out["status"] == "completed" and out["run_id"]


def test_apply_param_aliases_maps_to_canonical_without_clobbering():
    f = mcp_server._apply_param_aliases
    assert f("run_simulation", {"composite": "lv", "n_steps": 7}) == {"composite_id": "lv", "steps": 7}
    assert f("install_module", {"key": "cpm"}) == {"name": "cpm"}
    # an explicit canonical value is never overwritten by an alias
    assert f("run_simulation", {"composite_id": "a", "id": "b"}) == {"composite_id": "a"}
    # unknown tool / no aliases: untouched
    assert f("whoami", {"x": 1}) == {"x": 1}


def test_call_tool_unknown_raises_keyerror(ws: Path):
    with pytest.raises(KeyError):
        mcp_server.call_tool(ws, "nope")


def test_tool_names_matches_TOOLS():
    assert mcp_server.tool_names() == list(mcp_server.TOOLS)


# --- key=value parsing ------------------------------------------------------ #
def test_parse_kv_params_coerces_json_else_string():
    p = cli._parse_kv_params(["steps=20", "name=lotka-volterra", 'params={"alpha":1.5}', "wait=true"])
    assert p == {"steps": 20, "name": "lotka-volterra", "params": {"alpha": 1.5}, "wait": True}
    assert isinstance(p["steps"], int) and isinstance(p["wait"], bool)


def test_parse_kv_params_rejects_bare_token():
    with pytest.raises(ValueError):
        cli._parse_kv_params(["nothasequals"])


# --- the CLI (vwb mcp call ...) --------------------------------------------- #
def _run_cli(argv: list[str]) -> int:
    import sys
    saved = sys.argv
    sys.argv = ["vwb", *argv]
    try:
        return cli.main()
    except SystemExit as e:  # argparse errors
        return int(e.code or 0)
    finally:
        sys.argv = saved


def test_cli_call_lists_tools_when_no_tool(ws: Path, capsys):
    assert _run_cli(["mcp", "call", "--workspace", str(ws)]) == 0
    out = capsys.readouterr().out
    assert "whoami" in out and "run_simulation" in out and "discovery_next" in out


def test_cli_call_prints_tool_json(ws: Path, capsys):
    assert _run_cli(["mcp", "call", "whoami", "--workspace", str(ws), "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["backend"] == "local-workbench"


def test_cli_call_unknown_tool_errors(ws: Path):
    assert _run_cli(["mcp", "call", "nope", "--workspace", str(ws)]) == 2


def test_cli_call_bad_param_errors(ws: Path):
    assert _run_cli(["mcp", "call", "whoami", "oops", "--workspace", str(ws)]) == 2


def test_cli_bare_mcp_still_means_serve(ws: Path, monkeypatch):
    # `vwb mcp --workspace .` (the starter .mcp.json form) must still serve, not call.
    called = {}

    def fake_serve(w):
        called["ws"] = w
        return 0

    monkeypatch.setattr(mcp_server, "serve", fake_serve)
    assert _run_cli(["mcp", "--workspace", str(ws)]) == 0
    assert called["ws"] == ws


# --- fastmcp client wrapper ------------------------------------------------- #
def test_connector_config_reads_mcp_json_and_passes_env(ws: Path):
    cfg = mcp_client.connector_config(ws)
    entry = cfg["mcpServers"]["viva-local"]
    assert entry["cwd"] == str(ws)
    assert "PATH" in entry["env"]            # full environment threaded through
    assert entry["command"] and entry["args"]


def test_mcp_client_round_trip_in_memory(ws: Path):
    # The real MCP protocol, in-memory (no subprocess), when fastmcp is installed.
    pytest.importorskip("fastmcp")
    server = mcp_server.build_mcp(ws)
    who = asyncio.run(mcp_client.call(server, "whoami"))
    assert who["backend"] == "local-workbench"
