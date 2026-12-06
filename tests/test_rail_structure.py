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
