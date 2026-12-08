"""The self-documenting connector: the ``orient`` tool, the server ``instructions``,
and the workspace-root ORIENTATION.md — the places Claude Science sees guidance.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from vivarium_workbench.lib import mcp_server, smoke


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="orient-ws")


def test_instructions_name_the_three_workflows_and_honesty_rule():
    text = mcp_server.INSTRUCTIONS
    assert text.strip()
    # the three entry points a client must know
    for tool in ("list_composites", "run_simulation", "fetch_results",
                 "run_study", "discovery_next", "discovery_apply", "install_module"):
        assert tool in text, f"instructions omit {tool}"
    # the discovery honesty rule must be stated where the model first reads it
    assert "no fabricated numbers" in text.lower()
    assert "orient" in text  # tells the model how to get the full playbook again


def test_orient_tool_returns_playbook_and_every_tool(ws: Path):
    out = mcp_server.tool_orient(ws)
    assert out["workspace"] == "orient-ws"
    assert out["playbook"] == mcp_server.INSTRUCTIONS
    assert set(out["tools"]) == set(mcp_server.TOOLS)          # every tool documented
    assert out["tools"]["run_simulation"]                      # each has a description


def test_orient_is_registered_and_first(ws: Path):
    assert mcp_server.TOOLS["orient"][0] is mcp_server.tool_orient
    assert next(iter(mcp_server.TOOLS)) == "orient"            # prominent (listed first)


def test_scaffold_writes_orientation_file(ws: Path):
    doc = (ws / "ORIENTATION.md").read_text()
    assert "orient" in doc and "viva-local" in doc
    assert "serve --workspace" in doc                          # the run-it-yourself path


def test_build_mcp_carries_the_instructions(ws: Path):
    pytest.importorskip("fastmcp")
    server = mcp_server.build_mcp(ws)
    assert getattr(server, "instructions", "") == mcp_server.INSTRUCTIONS
