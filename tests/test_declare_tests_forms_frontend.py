"""Source-level assertions for the declare-tests / acceptance-criteria authoring
forms (#1618, Task 3b). There is no JS runner, so — following the repo's
"grep-the-static-asset" idiom — these pin the hooks that wire the Jinja forms to
the behavior-test / acceptance-criterion add+delete routes shipped in #1999.

They guard against a form being wired to the wrong endpoint, a renamed submit
handler, or a dropped delete affordance.
"""
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent / "vivarium_workbench"
_TMPL = (_ROOT / "templates" / "study-detail.html").read_text(encoding="utf-8")
_STUDY_JS = (_ROOT / "static" / "study-detail.js").read_text(encoding="utf-8")
_WALK_JS = (_ROOT / "static" / "walkthrough.js").read_text(encoding="utf-8")


# --- study behavior-test form (Tests tab, study-detail.html + study-detail.js) ---


def test_behavior_test_form_markup_present():
    # The declare form, wired to the add handler, with both classifications.
    assert 'onsubmit="return _submitStudyBehaviorTestAdd(this)"' in _TMPL
    assert 'study-behavior-test-add-form' in _TMPL
    assert 'study-behavior-test-add-status' in _TMPL
    assert '<option value="primary">' in _TMPL
    assert '<option value="secondary">' in _TMPL
    # name is required so a blank test can't be declared.
    assert 'name="name" required' in _TMPL


def test_behavior_test_rows_carry_delete_and_declared_at():
    assert 'study-behavior-test-del' in _TMPL
    assert 'data-name="{{ b.name }}"' in _TMPL
    assert 'declared {{ b.declared_at }}' in _TMPL


def test_behavior_test_submit_handler_posts_to_add_route():
    assert 'function _submitStudyBehaviorTestAdd' in _STUDY_JS
    assert 'window._submitStudyBehaviorTestAdd = _submitStudyBehaviorTestAdd' in _STUDY_JS
    assert "'/api/study-behavior-test-add'" in _STUDY_JS
    # posts name + classification + description keyed to the study.
    assert 'classification: classification' in _STUDY_JS


def test_behavior_test_delete_bind_posts_to_delete_route():
    assert "bindAll('.study-behavior-test-del'" in _STUDY_JS
    assert "'/api/study-behavior-test-delete'" in _STUDY_JS


# --- investigation acceptance-criterion form (Background brief, walkthrough.js) ---


def test_acceptance_criterion_form_rendered_in_brief():
    assert 'inv-ac-add-form' in _WALK_JS
    assert 'window._submitInvAcceptanceCriterionAdd(this' in _WALK_JS
    # renders the existing criteria from the brief payload, statement-or-behavior.
    assert 'd.acceptance_criteria' in _WALK_JS
    assert 'c.statement || c.behavior' in _WALK_JS


def test_acceptance_criterion_handlers_post_to_routes():
    assert 'window._submitInvAcceptanceCriterionAdd = function' in _WALK_JS
    assert 'window._deleteInvAcceptanceCriterion = function' in _WALK_JS
    assert "'/api/investigation-acceptance-criterion-add'" in _WALK_JS
    assert "'/api/investigation-acceptance-criterion-delete'" in _WALK_JS
    # add sends the statement, delete sends the id.
    assert 'statement: statement' in _WALK_JS
    assert 'investigation: slug, id: id' in _WALK_JS
