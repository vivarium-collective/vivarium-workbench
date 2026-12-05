"""A plugin panel is a `.vp-panel` (plugin-loader.js), and style.css also has a `.vp-panel`
rule for the RFC-0007 validation box: margin, padding, a border and 0.85em text. Without
its own frame a docked plugin panel inherits that box, and as a block its body (sized to
the panel) is pushed down by the title bar the dock engine adds, so the content runs past
the panel's bottom edge. The frame below is the one core's own docked panels use.
"""
from pathlib import Path

STATIC = Path(__file__).parent.parent / "vivarium_workbench" / "static"


def _rule(css: str, selector: str) -> str:
    start = css.index(selector + "{")
    return css[start:css.index("}", start)]


def test_plugin_panel_is_a_flex_column_without_the_validation_box():
    rule = _rule((STATIC / "chat.css").read_text(), ".vp-panel.viv-plugin-panel")
    for decl in ("display:flex", "flex-direction:column", "min-height:0",
                 "margin:0", "padding:0", "border-radius:0", "font-size:13px"):
        assert decl in rule, decl


def test_plugin_panel_body_takes_the_space_under_the_title_bar_and_scrolls():
    rule = _rule((STATIC / "chat.css").read_text(), ".viv-plugin-panel > .viv-plugin-panel-body")
    for decl in ("flex:1 1 0", "min-height:0", "overflow:auto"):
        assert decl in rule, decl


def test_hidden_plugin_panels_stay_hidden():
    # display:flex would otherwise beat the [hidden] attribute the dock engine toggles
    assert ".vp-panel.viv-plugin-panel[hidden]{ display:none" in (STATIC / "chat.css").read_text()
