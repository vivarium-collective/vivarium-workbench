"""Frontend assertions for making an intervention runnable (#1618, Task 4).

The backend CRUD is covered in test_study_crud_mutations_lib.py; here we pin the
form + row hooks (source-level, per the repo's no-JS-runner idiom) and prove with
a real Jinja render that a linked intervention surfaces its variant link, its
▶ Run button (reusing the existing study-variant-run handler — genuinely
runnable), and its overrides.
"""
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent / "vivarium_workbench"
_TMPL = (_ROOT / "templates" / "study-detail.html").read_text(encoding="utf-8")
_JS = (_ROOT / "static" / "study-detail.js").read_text(encoding="utf-8")


def test_intervention_form_has_variant_link_and_overrides():
    assert '<select name="variant"' in _TMPL
    assert 'name="overrides"' in _TMPL
    # the select is populated from the study's variants.
    assert '{% for v in study.variants or [] %}<option value="{{ v.name }}">' in _TMPL


def test_intervention_submit_handler_sends_link_fields():
    assert 'if (variant) body.variant = variant' in _JS
    assert 'if (overrides) body.param_overrides = overrides' in _JS
    # overrides parsed as JSON, same guard as the variant form.
    assert 'Overrides must be a JSON object.' in _JS


def test_linked_intervention_renders_runnable():
    ws = Path(tempfile.mkdtemp())
    from vivarium_workbench.lib import _root
    _root.set_workspace_root(ws)
    (ws / "workspace.yaml").write_text("name: t\n")
    (ws / "studies" / "s1").mkdir(parents=True)
    spec = {
        "schema_version": 3, "name": "s1",
        "baseline": [{"name": "core", "composite": "p.c.foo", "params": {}}],
        "variants": [{"name": "fast", "base_composite": "core",
                      "parameter_overrides": {"k": 1}}],
        "interventions": [{"name": "ko-dnaA", "description": "KO",
                           "variant": "fast", "param_overrides": {"dnaA": 0}}],
    }
    from vivarium_workbench.lib.study_page import render_study_detail_html
    html = render_study_detail_html(ws, "s1", spec)
    assert "runs <code>fast</code>" in html                       # link shown
    assert 'study-variant-run" data-variant="fast"' in html       # runnable ▶ Run
    assert "dnaA" in html                                         # overrides chip
