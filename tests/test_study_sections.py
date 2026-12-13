"""Tests for the Study-view Section registry (lib/study_sections.py).

The registry is the single source of truth for the sections a study is shown in,
across the SPA tabs, the published bundle, and the MCP tools. These tests are the
DRIFT GUARD: they fail if a section's `spa_kind` stops matching a live SPA pillar,
or its `mcp_tool` stops being a registered connector tool — catching the exact
re-derivation the registry exists to prevent.
"""
import re
from pathlib import Path

from vivarium_workbench.lib import mcp_server, mcp_study
from vivarium_workbench.lib.study_sections import STUDY_SECTIONS, spa_kinds, study_sections

_REPO = Path(__file__).resolve().parents[1]
_SPA_HTML = _REPO / "vivarium_workbench" / "templates" / "study-detail.html"


def test_registry_is_well_formed():
    ids = [s["id"] for s in STUDY_SECTIONS]
    assert len(ids) == len(set(ids)), "section ids must be unique"
    for s in STUDY_SECTIONS:
        assert s["id"] and s["label"] and s["spa_kind"] and s["mcp_tool"]
    # study_sections() returns a safe copy
    copy = study_sections()
    copy[0]["label"] = "mutated"
    assert STUDY_SECTIONS[0]["label"] != "mutated"


def test_every_spa_kind_is_a_live_pillar():
    # DRIFT GUARD: each registry spa_kind must still be a data-kind in the live SPA.
    html = _SPA_HTML.read_text()
    live_kinds = set(re.findall(r'data-kind="([a-z-]+)"', html))
    for kind in spa_kinds():
        assert kind in live_kinds, (
            f"section spa_kind {kind!r} is not a live SPA pillar — the tab taxonomy drifted"
        )


def test_every_mcp_tool_is_registered():
    # DRIFT GUARD: each section's tool(s) must be real connector tools.
    for s in STUDY_SECTIONS:
        assert s["mcp_tool"] in mcp_server.TOOLS, f"{s['id']} -> unknown tool {s['mcp_tool']}"
        if s.get("also_tool"):
            assert s["also_tool"] in mcp_server.TOOLS, f"{s['id']} -> unknown also_tool {s['also_tool']}"


def test_canonical_labels_win_over_legacy():
    by_id = {s["id"]: s for s in STUDY_SECTIONS}
    assert by_id["tests"]["label"] == "Tests" and by_id["tests"]["legacy_label"] == "Audit"
    assert by_id["figures"]["label"] == "Figures" and by_id["figures"]["legacy_label"] == "Visualizations"


def test_study_sections_tool_and_surface():
    assert "study_sections" in mcp_server.TOOLS
    out = mcp_study.tool_study_sections(Path("/tmp/unused"))  # static — ws not read
    assert [s["id"] for s in out["sections"]] == [s["id"] for s in STUDY_SECTIONS]
    # reachable through the generic call_tool dispatch
    assert "sections" in mcp_server.call_tool(Path("/tmp/unused"), "study_sections", {})
