"""Grading editor on the Tests tab (#1618 grading follow-up, Task 3).

Declaring a behavior test (#2000) writes name/classification/description and
leaves measure/pass_if empty. This per-row editor fills them in via
/api/study-behavior-test-update (shipped alongside), after which the existing
"Run tests" button (/api/study-grade) grades the test against the latest run
with no re-simulation. There is no JS runner, so — the repo's
"grep-the-static-asset" idiom — these pin the hooks, plus a real Jinja render.
"""
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent / "vivarium_workbench"
_TMPL = (_ROOT / "templates" / "study-detail.html").read_text(encoding="utf-8")
_JS = (_ROOT / "static" / "study-detail.js").read_text(encoding="utf-8")


# --- source-level hooks -----------------------------------------------------


def test_grading_editor_markup_present():
    assert 'class="study-bt-grading-form"' in _TMPL
    assert 'onsubmit="return _submitStudyBehaviorTestGrading(this)"' in _TMPL
    # the measure (free-text) + the four pass_if operator choices.
    assert 'name="measure"' in _TMPL
    assert 'class="study-bt-grading-op"' in _TMPL
    for frag in ('≤ at most', '≥ at least', 'within band', 'within tolerance'):
        assert frag in _TMPL
    # the operator-specific inputs the toggle reveals.
    for f in ('f-value', 'f-low', 'f-high', 'f-target', 'f-tol'):
        assert 'study-bt-grading-' + f in _TMPL
    # summary label swaps between set/edit depending on whether it grades.
    assert 'Set grading' in _TMPL
    assert 'Edit grading' in _TMPL


def test_grading_submit_handler_posts_to_update_route():
    assert 'function _submitStudyBehaviorTestGrading' in _JS
    assert 'window._submitStudyBehaviorTestGrading = _submitStudyBehaviorTestGrading' in _JS
    assert "'/api/study-behavior-test-update'" in _JS
    # builds the pass_if shapes the grader understands.
    assert '{operator: op, value: v}' in _JS
    assert '{low: lo, high: hi}' in _JS
    assert '{target: t, tolerance: tol}' in _JS
    # only sends keys that are filled (partial-safe with the update route).
    assert 'if (measure) body.measure = measure' in _JS
    assert 'if (pass_if) body.pass_if = pass_if' in _JS


def test_grading_operator_toggle_present():
    assert 'function _studyBtGradingToggle' in _JS
    assert 'onchange="_studyBtGradingToggle(this)"' in _TMPL


# --- real Jinja render ------------------------------------------------------


def _render(spec):
    ws = Path(tempfile.mkdtemp())
    from vivarium_workbench.lib import _root
    _root.set_workspace_root(ws)
    (ws / "workspace.yaml").write_text("name: t\n")
    (ws / "studies" / "s1").mkdir(parents=True)
    from vivarium_workbench.lib.study_page import render_study_detail_html
    return render_study_detail_html(ws, "s1", spec)


def test_editor_renders_for_an_ungraded_declared_test():
    spec = {
        "schema_version": 3, "name": "s1",
        "behavior_tests": [
            {"name": "daughters-hydrated", "classification": "primary",
             "description": "both daughters advance", "declared_at": "2026-12-13",
             "measure": {}, "pass_if": {}},
        ],
    }
    html = _render(spec)
    assert 'class="study-bt-grading-form"' in html
    assert 'data-test-name="daughters-hydrated"' in html
    # an ungraded test invites you to SET grading.
    assert 'Set grading (measure / pass_if)' in html


def test_editor_shows_edit_and_prefills_for_a_graded_test():
    spec = {
        "schema_version": 3, "name": "s1",
        "behavior_tests": [
            {"name": "biomass-ok", "classification": "primary",
             "measure": "final_biomass", "pass_if": {"operator": "<=", "value": 0.5}},
        ],
    }
    html = _render(spec)
    # a graded test offers to EDIT, and prefills the free-text measure.
    assert 'Edit grading' in html
    assert 'value="final_biomass"' in html
