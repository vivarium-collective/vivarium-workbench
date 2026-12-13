"""Component cards (lib/component_card) — one card per process/step.

Builds against the scaffolded pbg_smoke workspace (real registry introspection
via the env worker), so these exercise the aggregator + renderer end-to-end.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from vivarium_workbench.lib import component_card as cc
from vivarium_workbench.lib import mcp_server, smoke


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="card-ws")


def test_build_component_card_for_a_process(ws: Path):
    card = cc.build_component_card(ws, "LotkaVolterraProcess")
    assert card["schema"] == "component_card/v1"
    assert card["name"] == "LotkaVolterraProcess"
    assert card["kind"] == "process"
    assert card["models"]  # a real description, not empty
    assert set(card["ports"]["inputs"]) == {"prey", "predator"}
    assert "alpha" in (card["config_schema"] or {})
    # the example composite is the one that uses this process
    assert card["example_composite"]["id"] == "pbg_smoke.composites.lotka-volterra"
    assert card["env_id"]  # a stamped environment id


def test_component_card_resolves_by_address(ws: Path):
    card = cc.build_component_card(ws, "pbg_smoke.processes.LotkaVolterraProcess")
    assert card["name"] == "LotkaVolterraProcess"


def test_component_card_not_found(ws: Path):
    card = cc.build_component_card(ws, "NoSuchProcess")
    assert "error" in card and card["schema"] == "component_card/v1"


def test_component_card_pulls_reproduces_not_recompute(ws: Path):
    # the card renders a reproduce summary passed in; it never recomputes it
    card = cc.build_component_card(
        ws, "LotkaVolterraProcess",
        reproduce_summary={"message": "4/4 today", "color": "brightgreen"},
    )
    html = cc.render_component_card_html(card)
    assert "reproduces: 4/4 today" in html
    assert "prey" in html and "predator" in html  # port rows rendered
    assert "<div" in html


def test_component_card_renders_without_reproduces(ws: Path):
    card = cc.build_component_card(ws, "IncreaseProcess")
    html = cc.render_component_card_html(card)
    assert "reproduces:" not in html  # no pill when none provided
    assert "IncreaseProcess" in html or "Increase" in html


def test_mcp_tool_component_card(ws: Path):
    card = mcp_server.tool_component_card(ws, "LotkaVolterraProcess")
    assert card["schema"] == "component_card/v1"
    assert card["name"] == "LotkaVolterraProcess"
    # registered in the TOOLS table
    assert "component_card" in mcp_server.TOOLS


def test_component_card_projects_ports_and_config_as_json_schema(ws: Path):
    # ports/config are projected to JSON Schema via bigraph-schema to_json_schema
    # (the type system's own description) — not a hand re-extraction.
    card = cc.build_component_card(ws, "LotkaVolterraProcess")
    ps = card["ports_schema"]
    assert ps["inputs"]["prey"] == {"type": "number"}
    assert ps["inputs"]["predator"] == {"type": "number"}
    cjs = card["config_json_schema"]
    assert cjs["type"] == "object"
    assert cjs["properties"]["alpha"] == {"type": "number", "default": 1.1}
    # the raw bigraph ports/config stay for back-compat
    assert card["ports"]["inputs"] == {"prey": "float", "predator": "float"}
