"""E1: every dockable panel must carry its OWN icon so the phone bottom-bar tab
(mobile-panels.js reads VivPanelDock.panels()[].icon, which is opts.ghostIcon)
renders with an icon instead of text-only. Chat and Code already passed a
ghostIcon; Studies / Discovery (cycle) / Registry / Study / Investigation (graph)
did not, so their bar tabs were blank. These pin that each make() call supplies a
ghostIcon.

The launcher-backed panels (studies/cycle/registry) reuse their rail launcher's
own SVG (the .viv-rail-link-icon markup in index.html.j2) rather than copying it,
so rail and bar stay in lockstep from a single source. The launcher-less panels
(study/graph) carry a literal inline <svg> (they have no rail tab to borrow from).
"""
from pathlib import Path

STATIC = Path(__file__).parent.parent / "vivarium_workbench" / "static"


def _make_block(js: str) -> str:
    """The dock options block in a panel file: VivPanelDock.make({...}) or, for a panel
    migrated onto VivSurface (Phase 3), the register({...}) descriptor carrying dockOpts."""
    tok = ".make(" if ".make(" in js else ".register("
    i = js.index(tok)
    # close enough: from the call to the first '});' after it
    return js[i : js.index("});", i)]


def test_launcher_backed_panels_reuse_their_rail_launcher_icon():
    # studies / cycle / registry each have a rail launcher; their bar icon must be
    # derived from that launcher's .viv-rail-link-icon (single source), not blank.
    for fname in ("studies-panel.js", "registry-panel.js", "discovery-cycle.js"):
        js = (STATIC / fname).read_text()
        block = _make_block(js)
        assert "ghostIcon" in block, f"{fname}: make() passes no ghostIcon"
        # Derived from the launcher's rail icon rather than a hand-copied SVG.
        assert "viv-rail-link-icon" in js, (
            f"{fname}: bar icon should reuse the rail launcher's .viv-rail-link-icon"
        )


def test_launcherless_panels_carry_a_literal_icon():
    # study has no rail tab, so it ships a literal inline SVG ghostIcon.
    for fname in ("study-panel.js",):
        js = (STATIC / fname).read_text()
        block = _make_block(js)
        assert "ghostIcon" in block, f"{fname}: make() passes no ghostIcon"
        assert "<svg" in block, f"{fname}: ghostIcon should be a literal inline SVG"
