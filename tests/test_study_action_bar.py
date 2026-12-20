"""Pins for the per-panel action bar + main menu bar work.

Raw-source assertions (repo convention, see tests/test_investigation_header_title.py)
— index.html.j2 / study-detail.html need a large render context, so we assert on
the template/static source text rather than a full Jinja render.
"""
from pathlib import Path

ROOT = Path(__file__).parent.parent / "vivarium_workbench"
STUDY_PANEL_JS = ROOT / "static" / "study-panel.js"
STUDY_DETAIL = ROOT / "templates" / "study-detail.html"
INDEX_J2 = ROOT / "templates" / "index.html.j2"
STYLE_CSS = ROOT / "static" / "style.css"


def _relocate_body(js: str) -> str:
    start = js.index("function relocateStudyActions()")
    end = js.index("})();", start)
    return js[start:end]


def test_study_actions_relocated_into_title_bar():
    """Single-panel dock: Back / Edit / Shortcuts / Run / Archive are promoted INTO
    the dock title bar (the study window's menu bar)."""
    body = _relocate_body(STUDY_PANEL_JS.read_text())
    for btn in (
        "viv-study-back", "viv-study-edit", "viv-study-shortcuts",
        "viv-study-run", "viv-study-archive",
    ):
        assert btn in body, f"{btn} must be relocated into the dock title bar"


def test_parent_run_button_proxies_study_run():
    """The promoted Run button exists in the parent head and proxies the study's
    real run control."""
    html = INDEX_J2.read_text()
    assert 'id="viv-study-run"' in html, "parent head needs a Run button to relocate"
    assert "proxyClick('study-run-current-spec')" in html, "Run must proxy the real control"


def test_in_page_bar_drops_duplicates_when_actions_are_up():
    """When the actions live UP in the dock title bar (single panel), the study's
    in-page bar hides its duplicate buttons and keeps only status. The mode is driven
    by `dock-titlebar-up`, mirrored from `vp-in-tabgroup`."""
    assert "syncDockActionMode" in STUDY_PANEL_JS.read_text()
    assert "vp-in-tabgroup" in STUDY_PANEL_JS.read_text()
    css = STUDY_DETAIL.read_text()
    assert "dock-titlebar-up" in css
    for dup in ("study-ie-btn", "study-export-btn", "study-back-embed"):
        assert dup in css, f"{dup} must be hidden in the single-panel dock"


def test_tabgroup_action_row_has_run():
    """In a tab group the in-page bar (.study-head-bar) is the action row under the
    tab strip; it carries ▶ Run, proxying #study-run-current-spec, hidden in snapshots."""
    html = STUDY_DETAIL.read_text()
    bar = html[html.index('class="study-head-bar"'):html.index("</header>")]
    assert 'id="study-run-header"' in bar, ".study-head-bar must carry a Run button"
    assert "study-run-current-spec" in bar, "header Run must proxy #study-run-current-spec"
    assert "runHeaderBtn" in html, "the header Run must be hidden in snapshot mode"


def test_main_menu_bar_is_flush():
    """The main window's .inv-header-bar reads as a full-bleed toolbar flush to the
    top/sides — square corners, a single bottom divider, negative (full-bleed)
    margins — not a floating rounded card; and it is not a drag handle."""
    css = STYLE_CSS.read_text()
    block = css[css.index(".inv-header-bar {"):css.index("}", css.index(".inv-header-bar {"))]
    assert "border-radius: 0" in block, "flush toolbar has square corners"
    assert "border-bottom:" in block, "flush toolbar keeps a bottom divider"
    assert "margin: -8px -14px" in block, "full-bleed: cancels the page padding"
    assert "cursor: default" in block, "the main menu bar is not a drag handle"
