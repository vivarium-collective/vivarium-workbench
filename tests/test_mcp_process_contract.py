"""Task 3: the design-by-contract (config_requires/config_ensures/ensures + trust)
is usable over MCP — `describe_process` surfaces it and a `validate_config` tool
runs the process's pre-runtime check fail-loud. Generic: any process class that
defines `process_contract()` / `validate_config()` opts in.
"""
from pathlib import Path

from vivarium_workbench.lib import component_card, process_docs
from vivarium_workbench.lib import mcp_process, mcp_server


class _StubStep:
    @classmethod
    def process_contract(cls):
        return {
            "config_requires": [{"name": "positive_dt", "expr": "config.dt > 0"}],
            "config_ensures": [{"name": "face_determined", "expr": "outputs fixed"}],
            "ensures": [{
                "name": "firing_conserves_total", "expr": "total conserved",
                "trust": "proven", "proof": "kani:mass_balanced_firing_conserves_total",
                "scope": "engine_invariant",
            }],
        }

    @staticmethod
    def validate_config(config):
        if config.get("dt", 1.0) <= 0:
            return (False, [{"name": "positive_dt", "message": "config.dt must be > 0"}])
        return (True, [])


class _PlainStep:  # no contract methods → opts out
    pass


def test_validate_config_tool_fails_loud(monkeypatch):
    monkeypatch.setattr(process_docs, "_resolve_class", lambda addr: _StubStep)
    res = mcp_process.tool_validate_config(Path("."), "stub", {"dt": 0.0})
    assert res["ok"] is False
    assert any(f["name"] == "positive_dt" for f in res["findings"])


def test_validate_config_tool_ok(monkeypatch):
    monkeypatch.setattr(process_docs, "_resolve_class", lambda addr: _StubStep)
    res = mcp_process.tool_validate_config(Path("."), "stub", {"dt": 0.1})
    assert res["ok"] is True
    assert res["findings"] == []


def test_validate_config_no_method(monkeypatch):
    monkeypatch.setattr(process_docs, "_resolve_class", lambda addr: _PlainStep)
    res = mcp_process.tool_validate_config(Path("."), "plain", {"dt": 0.1})
    assert res["ok"] is None  # cannot check → notice, not a false pass
    assert "notice" in res


def test_describe_surfaces_design_contract_and_trust(monkeypatch):
    monkeypatch.setattr(process_docs, "_resolve_class", lambda addr: _StubStep)
    monkeypatch.setattr(
        component_card, "build_component_card",
        lambda ws, p: {"id": "local:stub", "name": "stub", "kind": "step",
                       "ports": {}, "ports_schema": {}, "config_schema": {}},
    )
    out = mcp_process.tool_describe_process(Path("."), "stub")
    design = out["contract"]["design"]
    assert design["ensures"][0]["trust"] == "proven"
    assert design["ensures"][0]["proof"] == "kani:mass_balanced_firing_conserves_total"
    assert design["config_requires"][0]["name"] == "positive_dt"


def test_validate_config_registered_in_server():
    assert "validate_config" in mcp_server.tool_names()
