"""Structure of the left rail (index.html.j2): the sidebar-nav redesign groups the
rail into labeled WORKSPACE / STUDY TOOLS / EXTENSIONS zones + a footer, parsed
straight from the template text (idiom: tests/test_chat_panel_frame.py)."""
from pathlib import Path

_STATIC = Path(__file__).resolve().parent.parent / "vivarium_workbench" / "static"
TPL = (Path(__file__).resolve().parent.parent / "vivarium_workbench" / "templates" / "index.html.j2").read_text(encoding="utf-8")


def _static(name: str) -> str:
    return (_STATIC / name).read_text(encoding="utf-8")


def test_rail_has_three_labeled_groups():
    for label in ("WORKSPACE", "STUDY TOOLS", "EXTENSIONS"):
        assert label in TPL
    for g in ("workspace", "study-tools", "extensions"):
        assert f'data-rail-group="{g}"' in TPL


def test_settings_is_in_footer_not_study_tools():
    footer = TPL.split('viv-rail-footer', 1)[1]
    assert 'viv-settings-toggle' in footer          # Settings moved into the footer
    study = TPL.split('data-rail-group="study-tools"', 1)[1].split('data-rail-group="extensions"', 1)[0]
    assert 'viv-settings-toggle' not in study        # ...and out of STUDY TOOLS


def test_toggle_ids_preserved():
    for i in ("viv-studies-toggle", "viv-cycle-toggle", "viv-registry-toggle", "viv-ai-toggle", "viv-code-toggle"):
        assert f'id="{i}"' in TPL


def test_settings_popover_has_no_autocollapse_toggle():
    # The route-aware auto-collapse behavior (and its Settings toggle) was replaced by
    # route-aware panel SWITCHING in the dock engine — opening a page's tool panel and
    # closing the siblings, with no user-facing setting. The old control must be gone.
    assert 'viv-autocollapse-toggle' not in TPL
    assert 'viv.rail.autocollapse' not in TPL


def test_unified_tabs_trigger_and_distinct_reset():
    # The old separate "Customize sidebar" + "Tab placement" controls were unified
    # into ONE "Tabs" control (trigger + popover + reset).
    assert 'viv-rail-tabs-trigger' in TPL              # the single unified Tabs trigger
    # The Tabs reset is DISTINCT from the dock panels' "Reset layout".
    assert 'viv-rail-tabs-reset' in TPL
    # ...and the separate dock-panels reset still exists (relabeled from the old
    # "Reset layout" to "Reset to default layout"; same _vivResetPanels handler).
    assert 'Reset to default layout' in TPL
    assert '_vivResetPanels' in TPL


def test_old_extensions_overflow_removed():
    # The EXTENSIONS-only fixed-count overflow was superseded by the rail-wide,
    # height-responsive overflow (rail-overflow.js) — its element must be gone.
    assert 'viv-rail-ext-more' not in TPL


def test_configurable_rail_scripts_included():
    for js in ("rail-tabs.js", "rail-overflow.js", "rail-placement.js", "rail-placement-ui.js",
               "viv-surface.js", "rail-surface-bootstrap.js"):
        assert f'assets/{js}' in TPL, f"{js} must be loaded by the template"


def test_unified_tabs_popover_present():
    assert 'id="viv-rail-tabs-pop"' in TPL             # the unified Tabs popover
    assert 'id="viv-rail-tabs-list"' in TPL            # the per-tab control list container


def test_customize_no_longer_skips_workspace_group():
    # WORKSPACE icons are now hideable: the hardcoded workspace skip is gone.
    src = _static("rail-customize.js")
    assert "group === 'workspace'" not in src
    assert "group !== 'workspace'" not in src


def test_zero_change_default_markup_preserved():
    # With no stored overrides the rail is unchanged: WORKSPACE links keep data-page and
    # the study-tool launchers keep their button role (their modules still wire the docks).
    assert 'data-page="simulations"' in TPL
    assert 'data-page="investigations"' in TPL
    studies_toggle = TPL.split('id="viv-studies-toggle"', 1)[1][:200]
    assert 'role="button"' in studies_toggle


def test_extensions_group_has_add_affordance_and_hint():
    ext = TPL.split('data-rail-group="extensions"', 1)[1].split('viv-rail-footer', 1)[0]
    assert 'viv-rail-ext-add' in ext            # a [+] to add plugins lives in the EXTENSIONS group
    assert 'data-page="market"' in ext           # ...and it opens the Catalog
    assert 'viv-plugin-empty-hint' in ext        # a zero-state hint for when no plugins are enabled


def test_popout_pagemode_css_exists():
    css = _static("style.css")
    assert "body.viv-popout.viv-popout-pagemode .viv-content" in css
    assert "viv-popout-pagemode .viv-content .page:not(.active)" in css
