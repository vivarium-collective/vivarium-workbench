"""Process-level MCP tools (lib/mcp_process) — describe_process + test_process.

Server-free: the tool bodies are plain ``tool_*(ws_root, …)`` over a scaffolded
``pbg_smoke`` workspace (real registry introspection via the env worker), same
fixture the component-card tests use.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from vivarium_workbench.lib import mcp_process, mcp_server, smoke


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="proc-ws")


def test_describe_process_returns_typed_interface_and_contract(ws: Path):
    out = mcp_process.tool_describe_process(ws, "LotkaVolterraProcess")
    assert out["schema"] == "describe_process/v1"
    assert out["name"] == "LotkaVolterraProcess"
    # ports projected to JSON Schema (reused from the component card)
    assert "ports_schema" in out and isinstance(out["ports_schema"], dict)
    assert set(out["ports_schema"]) == {"inputs", "outputs"}
    # the contract block carries the type-completeness grade + typed/untyped split
    c = out["contract"]
    assert isinstance(c["type_completeness"], float)
    assert 0.0 <= c["type_completeness"] <= 1.0
    assert set(c["typed_ports"]) == {"inputs", "outputs"}
    assert set(c["untyped_ports"]) == {"inputs", "outputs"}


def test_describe_process_accepts_full_address(ws: Path):
    out = mcp_process.tool_describe_process(ws, "pbg_smoke.processes.LotkaVolterraProcess")
    assert out.get("schema") == "describe_process/v1"
    assert out.get("error") is None


def test_describe_process_unknown_is_an_error_not_a_raise(ws: Path):
    out = mcp_process.tool_describe_process(ws, "NoSuchProcess")
    assert out["schema"] == "describe_process/v1"
    assert "not found" in out["error"]


def test_test_process_reports_conformance(ws: Path):
    out = mcp_process.tool_test_process(ws, "LotkaVolterraProcess")
    assert out["schema"] == "test_process/v1"
    assert isinstance(out["ok"], bool)
    names = {c["name"] for c in out["checks"]}
    assert names == {"declares_ports", "all_ports_typed", "config_projects"}
    # a real, wired smoke process declares ports
    declares = next(c for c in out["checks"] if c["name"] == "declares_ports")
    assert declares["ok"] is True
    # ok counts only the GATING checks (an untyped wildcard port must not fail it)
    assert out["ok"] == all(c["ok"] for c in out["checks"] if c["gating"])
    assert any(c["name"] == "all_ports_typed" and c["gating"] is False for c in out["checks"])
    assert isinstance(out["issues"], list)


def test_untyped_wildcard_port_does_not_fail_the_contract_test(ws: Path):
    # emitters take an `any`/wildcard `results` port — legitimate, not a broken
    # contract — so the gate passes them (completeness reflects the untyped port).
    out = mcp_process.tool_test_process(ws, "SQLiteEmitter")
    assert out.get("error") is None
    assert out["ok"] is True
    assert out["untyped_port_count"] >= 1
    assert out["completeness"] < 1.0


def test_config_schema_with_wildcard_field_still_projects():
    # A config field typed `any` (e.g. SurrogateProcess's `fitted` — an opaque
    # fitted-model object) is a legitimate wildcard, exactly like an `any` PORT,
    # not a malformed-schema bug. Projecting the whole config in one call throws on
    # the `any`, so project per-field best-effort: the wildcard field is skipped and
    # the projectable fields still project. A truthy result keeps `config_projects`
    # (the one gating check) from hard-failing a process with a legitimate wildcard.
    from bigraph_schema import allocate_core

    from vivarium_workbench.lib.component_card import _config_json_schema

    core = allocate_core()
    js = _config_json_schema(core, {"observables": "list[string]", "fitted": "any"})
    assert js  # truthy — the config projects despite the `any` field
    props = js.get("properties", {})
    assert "observables" in props            # the projectable field is kept
    assert "fitted" not in props             # the wildcard field is skipped, not fatal


def test_config_schema_none_and_empty_project_as_before():
    from bigraph_schema import allocate_core

    from vivarium_workbench.lib.component_card import _config_json_schema

    core = allocate_core()
    assert _config_json_schema(core, None) is None
    # an all-wildcard record is well-formed (a record of wildcard fields), so it
    # projects to an empty-properties object rather than failing the gate.
    js = _config_json_schema(core, {"fitted": "any"})
    assert js == {"type": "object", "properties": {}}


def test_test_process_unknown_is_not_ok(ws: Path):
    out = mcp_process.tool_test_process(ws, "NoSuchProcess")
    assert out["ok"] is False
    assert "not found" in out["error"]


def test_all_tools_are_registered_and_dispatch(ws: Path):
    # wired into the server's tool registry + the generic call_tool dispatch
    for name in ("describe_process", "test_process", "run_process"):
        assert name in mcp_server.TOOLS
    via = mcp_server.call_tool(ws, "test_process", {"process": "LotkaVolterraProcess"})
    assert via["schema"] == "test_process/v1"


# --- run_process conformance helpers (pure, no env-worker) ------------------

def test_value_conforms_matches_json_type():
    assert mcp_process._value_conforms(5.0, {"type": "number"}) is True
    assert mcp_process._value_conforms("x", {"type": "number"}) is False
    assert mcp_process._value_conforms(True, {"type": "number"}) is False  # bool is not a number
    assert mcp_process._value_conforms(1, {}) is None                      # no checkable type


def test_conformance_flags_type_mismatches():
    rows, issues = mcp_process._conformance(
        {"prey": 10.0, "predator": "oops"},
        {"prey": {"type": "number"}, "predator": {"type": "number"}},
    )
    by_port = {r["port"]: r for r in rows}
    assert by_port["prey"]["conforms"] is True
    assert by_port["predator"]["conforms"] is False
    assert any("predator" in m for m in issues)


# --- run_process end-to-end (real env-worker, like the study-run tests) -----

def test_run_process_calls_and_validates(ws: Path):
    out = mcp_process.tool_run_process(
        ws, "LotkaVolterraProcess", inputs={"prey": 10.0, "predator": 5.0},
    )
    assert out["schema"] == "run_process/v1"
    # degrade-gracefully contract: either it ran (ok + outputs + conformance) or it
    # reported a structured failure — never a raise, never a missing schema.
    if out["ok"]:
        assert isinstance(out["outputs"], dict)
        assert set(out["conformance"]) == {"inputs", "outputs"}
        # the seeded numeric inputs conform to the declared number ports
        in_by_port = {r["port"]: r for r in out["conformance"]["inputs"]}
        assert in_by_port["prey"]["conforms"] is True
    else:
        assert "error" in out


def test_check_wiring_passes_a_complete_wiring(ws: Path):
    out = mcp_process.tool_check_wiring(
        ws, "LotkaVolterraProcess",
        {"inputs": {"prey": "float", "predator": "float"},
         "outputs": {"prey": "float", "predator": "float"}},
    )
    assert out["schema"] == "check_wiring/v1"
    assert out["ok"] is True
    assert all(r["conforms"] for r in out["ports"])


def test_check_wiring_flags_a_missing_port(ws: Path):
    out = mcp_process.tool_check_wiring(
        ws, "LotkaVolterraProcess",
        {"inputs": {"prey": "float"}, "outputs": {"prey": "float", "predator": "float"}},
    )
    assert out["ok"] is False
    missing = [r for r in out["ports"] if not r["conforms"]]
    assert any(r["port"] == "predator" and r["direction"] == "inputs" for r in missing)


def test_check_wiring_unknown_process_is_an_error(ws: Path):
    out = mcp_process.tool_check_wiring(ws, "NoSuchProcess", {})
    assert out["ok"] is False
    assert "not found" in out["error"]


def test_check_composite_type_checks_a_composites_wiring(ws: Path):
    # short name is resolved to the full id; a sound smoke composite passes
    out = mcp_process.tool_check_composite(ws, "lotka-volterra")
    assert out["schema"] == "check_composite/v1"
    assert out["id"] == "pbg_smoke.composites.lotka-volterra"
    assert out["ok"] is True
    assert out["status"] == "pass"
    assert out["issues"] == []


def test_check_composite_surfaces_the_coupling_block(ws: Path):
    # The per-store coupling surface rides along on the composite audit, through
    # the env-worker, into the MCP tool's result (release-gated: a pb with the
    # wire-check kernel reports "available"; an old one degrades, never raises).
    out = mcp_process.tool_check_composite(ws, "lotka-volterra")
    coupling = out["coupling"]
    assert isinstance(coupling, dict)
    assert coupling["status"] in ("available", "unavailable")
    if coupling["status"] == "available":
        assert isinstance(coupling["resolved"], list)
        assert isinstance(coupling["shifts"], list)
        # resolved guarantees carry the structural-trust tag + a store key
        for r in coupling["resolved"]:
            assert r["trust"] == "structural"
            assert isinstance(r["store"], str)


def test_check_composite_unknown_is_a_structured_error(ws: Path):
    out = mcp_process.tool_check_composite(ws, "no-such-composite")
    assert out["ok"] is False
    assert "not found" in out["error"]


def test_contract_report_gates_the_whole_workspace(ws: Path):
    rep = mcp_process.contract_report(ws)
    assert rep["schema"] == "contract_report/v1"
    assert rep["n_total"] > 0
    # default gate (type-conformance only) is green on a healthy workspace — an
    # untyped wildcard port or a port-less base type must NOT red CI.
    assert rep["ok"] is True
    assert rep["n_failing"] == 0


def test_contract_report_strict_floor_flags_untyped(ws: Path):
    strict = mcp_process.contract_report(ws, min_completeness=0.9)
    # requiring near-full typing opts into a stricter gate that the emitters fail
    assert strict["n_failing"] > 0
    assert strict["ok"] is False


def test_run_process_unknown_is_a_structured_error(ws: Path):
    out = mcp_process.tool_run_process(ws, "NoSuchProcess")
    assert out["schema"] == "run_process/v1"
    assert out["ok"] is False
    assert "not found" in out["error"]
