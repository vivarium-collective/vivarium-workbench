"""Structure of the left rail (index.html.j2): the sidebar-nav redesign groups the
rail into labeled WORKSPACE / STUDY TOOLS / EXTENSIONS zones + a footer, parsed
straight from the template text (idiom: tests/test_chat_panel_frame.py)."""
from pathlib import Path

TPL = (Path(__file__).resolve().parent.parent / "vivarium_workbench" / "templates" / "index.html.j2").read_text(encoding="utf-8")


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


def test_customize_trigger_overflow_and_distinct_reset():
    assert 'viv-rail-customize-trigger' in TPL        # a Customize-sidebar trigger
    assert 'viv-rail-ext-more' in TPL                  # the "⋯ More" overflow container in EXTENSIONS
    # The customize reset is DISTINCT from the dock panels' "Reset layout".
    assert 'viv-rail-customize-reset' in TPL
    assert 'Reset sidebar' in TPL                       # customize reset label
    assert 'Reset layout' in TPL                        # ...and the separate dock-panels reset still exists


def test_extensions_group_has_add_affordance_and_hint():
    ext = TPL.split('data-rail-group="extensions"', 1)[1].split('viv-rail-footer', 1)[0]
    assert 'viv-rail-ext-add' in ext            # a [+] to add plugins lives in the EXTENSIONS group
    assert 'data-page="market"' in ext           # ...and it opens the Catalog
    assert 'viv-plugin-empty-hint' in ext        # a zero-state hint for when no plugins are enabled
