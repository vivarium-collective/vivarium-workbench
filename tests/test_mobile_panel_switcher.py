"""On a phone the desktop IA (perspectives / views / dock) can't tile — every
place is a full-screen sheet. mobile-panels.js is the PRIMARY bottom tab bar over
the flat destination manifest (mobile-destinations.js): a curated set of places
(pages + views), one at a time, with "More" opening the hamburger drawer (the one
overflow surface). View availability is still discovered from VivPanelDock.panels()
(launcher rendered or open). These pin that contract; the behavioral detail is
exercised in tests/js/test_mobile_{destinations,panels_*,nav_api}.js.
"""
from pathlib import Path

STATIC = Path(__file__).parent.parent / "vivarium_workbench" / "static"
TEMPLATE = Path(__file__).parent.parent / "vivarium_workbench" / "templates" / "index.html.j2"


def test_switcher_script_is_loaded_after_the_panels_it_drives():
    html = TEMPLATE.read_text()
    assert "assets/mobile-panels.js" in html
    # Must load after the panel controllers it toggles (studies-panel + mobile-nav).
    assert html.index("assets/studies-panel.js") < html.index("assets/mobile-panels.js")
    assert html.index("assets/mobile-nav.js") < html.index("assets/mobile-panels.js")


def test_switcher_discovers_panels_from_the_dock_registry():
    js = (STATIC / "mobile-panels.js").read_text()
    # The bar is built by DISCOVERING panels at runtime from VivPanelDock.panels(),
    # not from a hand-maintained list — so new dockable panels appear automatically.
    assert "VivPanelDock" in js and ".panels(" in js
    # Each discovered panel is toggled through its own setOpen(bool) (single-open).
    assert "setOpen" in js
    # The old hardcoded panel-id / controller-name list must be gone (the whole point
    # of this rewrite): if any reappears, discovery has regressed to a static list.
    for stale in (
        "viv-studies-panel", "viv-cycle-panel", "viv-registry-panel",
        "StudiesPanel", "CyclePanel", "RegistryPanel", "ProcessCode", "GraphPanel",
    ):
        assert stale not in js, f"mobile-panels.js still hardcodes {stale}"


def test_mobile_tabs_reuse_rail_and_panel_icons_not_a_copied_svg_map():
    """Every bar destination shows a REAL icon, sourced at runtime from its rail
    launcher (railIconOf → the drawer glyph, so the bar matches the menu and covers
    views whose dock panel registered without an icon) then the panel's own `.icon`,
    not a hand-copied SVG map. Behavior: tests/js/test_mobile_panels_icons.js."""
    js = (STATIC / "mobile-panels.js").read_text()
    assert "railIconOf" in js          # clone the rail launcher's glyph (menu parity)
    assert ".icon" in js               # then the discovered panel's own icon
    # No wholesale copy of the rail SVGs lives in the mobile script.
    for sig in (
        'd="M11.5 11h5M11.5 14.5h5M11.5 18h3.5"',
        'd="M9.5 5.5h11M9.5 11.9h11M9.5 18.6h11"',
    ):
        assert sig not in js, "mobile-panels.js still carries a copied rail-icon SVG map"


def test_relevance_tracks_launcher_visibility_and_open_state():
    js = (STATIC / "mobile-panels.js").read_text()
    # Relevance = the panel's rail launcher renders OR the panel is open. Live-only
    # panels (chat/code) whose launcher is display:none drop out (read-only snapshot);
    # a launcher-less panel (graph/study) shows only while open.
    assert "getClientRects" in js      # launcher-rendered check
    assert "isOpen" in js              # ...OR currently open
    # The old page-scoped graph rule is gone (graph is now open-scoped).
    assert "activePage" not in js


def test_one_panel_at_a_time_and_a_way_back_to_content():
    js = (STATIC / "mobile-panels.js").read_text()
    assert "function openOnly" in js and "function closeAll" in js
    # No "Content" button anymore: the bar shows real destinations. Tapping the
    # foreground VIEW toggles back to the content beneath (closeAll), and the
    # overflow "More" opens the hamburger drawer rather than a second sheet.
    assert 'btnHTML("", "Content"' not in js
    assert "closeAll()" in js
    assert "openDrawer" in js


def test_the_bar_is_phone_only_and_sheets_leave_room_for_it():
    css = (STATIC / "responsive.css").read_text()
    # Hidden on desktop (outside the breakpoint), styled inside it.
    assert ".viv-mobile-panelbar { display: none; }" in css
    assert ".viv-mobile-panelbar {" in css
    # The full-screen panel sheets stop above the 56px bar (not inset bottom 0).
    assert "calc(56px + env(safe-area-inset-bottom))" in css
    # Page content is padded so nothing hides behind the bar when it's shown.
    assert "body.viv-has-panelbar .viv-content" in css


def test_dock_stacks_reserve_no_space_on_mobile_so_main_is_not_shoved():
    # A docked panel lives in its side's .vp-stack flex item, which on desktop
    # carries the panel's docked width/height. On a phone the panels are fixed-
    # overlay sheets, so the stack must collapse to zero or it shoves .viv-main
    # (and the mobile topbar inside it) sideways behind the sheet. It stays
    # displayed, though — display:none would hide its fixed panel child too.
    css = (STATIC / "responsive.css").read_text()
    block = css[css.index(".vp-stack {"):]
    block = block[: block.index("}")]
    assert "flex: 0 0 0 !important" in block
    assert "width: 0 !important" in block and "height: 0 !important" in block
    assert "display: none" not in block
