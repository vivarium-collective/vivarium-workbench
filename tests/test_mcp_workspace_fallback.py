"""`vwb mcp` started outside a workspace (the Claude desktop app starts plugin servers in /).

It must not exit: it falls back to $VIVA_WORKSPACE, then the `vwb local init` starter, and
otherwise serves setup mode, which says what is missing. `vwb mcp call` stays strict.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from vivarium_workbench import cli
from vivarium_workbench.lib import mcp_client, mcp_server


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


def _workspace(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "workspace.yaml").write_text("name: t\n")
    return path


@pytest.fixture
def no_starter(monkeypatch, tmp_path):
    monkeypatch.delenv(mcp_server.WORKSPACE_ENV, raising=False)
    monkeypatch.setattr(mcp_server, "_local_init_starter", lambda: tmp_path / "no-starter")


def test_an_explicit_workspace_wins(tmp_path, no_starter, monkeypatch):
    ws = _workspace(tmp_path / "ws")
    other = _workspace(tmp_path / "other")
    monkeypatch.setenv(mcp_server.WORKSPACE_ENV, str(other))
    found, source, _ = mcp_server.resolve_workspace(ws)
    assert (found, source) == (ws.resolve(), "--workspace")


def test_falls_back_to_the_env_var(tmp_path, no_starter, monkeypatch):
    ws = _workspace(tmp_path / "ws")
    monkeypatch.setenv(mcp_server.WORKSPACE_ENV, str(ws))
    found, source, searched = mcp_server.resolve_workspace("/")
    assert found == ws.resolve() and source == "$VIVA_WORKSPACE"
    assert searched[0].startswith("--workspace: /")


def test_falls_back_to_the_local_init_starter(tmp_path, monkeypatch):
    monkeypatch.delenv(mcp_server.WORKSPACE_ENV, raising=False)
    starter = _workspace(tmp_path / "claude-science" / "viva" / "workspaces" / "starter")
    monkeypatch.setattr(mcp_server, "_local_init_starter", lambda: starter)
    found, source, _ = mcp_server.resolve_workspace("/")
    assert (found, source) == (starter.resolve(), "local-init starter")


def test_local_init_starter_path_matches_local_init():
    from vivarium_workbench.lib.local_init import DEFAULT_DIR
    assert mcp_server._local_init_starter() == Path(DEFAULT_DIR).expanduser() / "workspaces" / "starter"


def test_none_found(tmp_path, no_starter):
    found, source, searched = mcp_server.resolve_workspace(tmp_path / "empty")
    assert found is None and source == "none" and len(searched) == 2


def test_cli_serve_from_root_uses_the_fallback(tmp_path, no_starter, monkeypatch):
    ws = _workspace(tmp_path / "ws")
    monkeypatch.setenv(mcp_server.WORKSPACE_ENV, str(ws))
    called = {}

    def fake_serve(w):
        called["ws"] = w
        return 0

    monkeypatch.setattr(mcp_server, "serve", fake_serve)
    assert _run_cli(["mcp", "--workspace", "/"]) == 0
    assert called["ws"] == ws.resolve()


def test_cli_serve_with_no_workspace_serves_setup_mode(tmp_path, no_starter, monkeypatch):
    called = {}

    def fake_setup(searched):
        called["searched"] = searched
        return 0

    monkeypatch.setattr(mcp_server, "serve_setup", fake_setup)
    assert _run_cli(["mcp", "--workspace", str(tmp_path / "empty")]) == 0
    assert called["searched"]


def test_cli_call_stays_strict(tmp_path, no_starter, monkeypatch):
    ws = _workspace(tmp_path / "ws")
    monkeypatch.setenv(mcp_server.WORKSPACE_ENV, str(ws))
    assert _run_cli(["mcp", "call", "whoami", "--workspace", str(tmp_path / "empty")]) == 2


def test_setup_mode_server_explains_itself(tmp_path):
    pytest.importorskip("fastmcp")
    server = mcp_server.build_setup_mcp(["--workspace: /"])
    who = asyncio.run(mcp_client.call(server, "whoami"))
    assert who["mode"] == "setup" and who["workspace"] is None
    assert any("local init" in f for f in who["fix"])
    orient = asyncio.run(mcp_client.call(server, "orient"))
    assert "setup mode" in orient["playbook"]
