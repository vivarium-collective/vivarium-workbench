"""Run-length control on 'Run current spec' (#1618, Task 5).

The backend already honors ``body.steps`` on /api/study-run-baseline
(test_study_runs_overrides.test_run_study_baseline_body_steps_honored); the gap
was purely frontend — the 'Run current spec' button posted no length, so it
silently used the composite default. These pin the steps field + its wiring into
the POST, and a real Jinja render that the field appears.
"""
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent / "vivarium_workbench"
_TMPL = (_ROOT / "templates" / "study-detail.html").read_text(encoding="utf-8")
_JS = (_ROOT / "static" / "study-detail.js").read_text(encoding="utf-8")


def test_steps_field_in_template():
    assert 'id="study-run-steps"' in _TMPL
    assert 'type="number"' in _TMPL
    # placeholder reflects the study/workspace default when known.
    assert "default_n_steps" in _TMPL


def test_js_sends_steps_when_positive():
    # reads the field and only forwards a positive integer.
    assert "document.getElementById('study-run-steps')" in _JS
    assert "body.steps = n" in _JS
    assert "parseInt(sv, 10)" in _JS


def test_run_actions_render_with_steps_field():
    ws = Path(tempfile.mkdtemp())
    from vivarium_workbench.lib import _root
    _root.set_workspace_root(ws)
    (ws / "workspace.yaml").write_text("name: t\n")
    (ws / "studies" / "s1").mkdir(parents=True)
    spec = {
        "schema_version": 3, "name": "s1",
        "baseline": [{"name": "core", "composite": "p.c.foo", "params": {}}],
        "runtime": {"default_n_steps": 42},
    }
    from vivarium_workbench.lib.study_page import render_study_detail_html
    html = render_study_detail_html(ws, "s1", spec)
    assert 'id="study-run-steps"' in html
    assert 'placeholder="42"' in html          # resolved default surfaced as the hint
