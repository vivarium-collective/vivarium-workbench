"""Unit tests for the single-study report renderer.

Covers ``POST /api/study-report-single`` via the pure handler
``build_single_study_report_for_test`` and the underlying
``render_single_study_report``.
"""
from pathlib import Path

import pytest
import yaml

from vivarium_workbench.lib.single_study_report import (
    build_single_study_report_for_test,
    render_single_study_report,
    resolve_focus_study,
)


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def _ws(tmp_path):
    """Workspace with the minimum directory layout the renderer expects."""
    ws = tmp_path / "ws"
    (ws / "investigations").mkdir(parents=True)
    (ws / "studies").mkdir(parents=True)
    (ws / "workspace.yaml").write_text(
        "schema_version: 2\nname: ws\nplugin_version: 0.6.1\npackage_path: pkg\n"
    )
    return ws


def _write_study(ws: Path, slug: str, **fields) -> Path:
    """Write a minimal study.yaml under studies/<slug>/."""
    p = ws / "studies" / slug / "study.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"schema_version": 4, "name": slug, **fields}
    p.write_text(yaml.safe_dump(data, sort_keys=False))
    return p


def _write_investigation(ws: Path, slug: str, **fields) -> Path:
    p = ws / "investigations" / slug / "investigation.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"name": slug, **fields}
    p.write_text(yaml.safe_dump(data, sort_keys=False))
    return p


def _write_viz(ws: Path, study_slug: str, name: str, html: str) -> Path:
    p = ws / "studies" / study_slug / "viz" / f"{name}.html"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(html)
    return p


# ---------------------------------------------------------------------------
# resolve_focus_study
# ---------------------------------------------------------------------------


def test_resolve_focus_study_returns_field(_ws):
    _write_investigation(_ws, "inv", focus_study="dnaa-00")
    assert resolve_focus_study(_ws, "inv") == "dnaa-00"


def test_resolve_focus_study_none_when_field_missing(_ws):
    _write_investigation(_ws, "inv", title="something")
    assert resolve_focus_study(_ws, "inv") is None


def test_resolve_focus_study_none_when_investigation_missing(_ws):
    assert resolve_focus_study(_ws, "no-such-inv") is None


def test_resolve_focus_study_whitespace_stripped(_ws):
    _write_investigation(_ws, "inv", focus_study="  dnaa-00  ")
    assert resolve_focus_study(_ws, "inv") == "dnaa-00"


# ---------------------------------------------------------------------------
# render_single_study_report (low-level)
# ---------------------------------------------------------------------------


def test_render_writes_file_and_returns_path(_ws):
    _write_study(_ws, "s1", report={"title": "S1", "verdict": "passing"})
    out = render_single_study_report(_ws, "s1")
    assert out.exists()
    assert out.name == "single-study-s1.html"
    text = out.read_text()
    assert "S1" in text
    assert "Passing" in text


def test_render_inlines_viz_html(_ws):
    _write_study(_ws, "s1", report={"title": "S1"})
    _write_viz(_ws, "s1", "trace", "<html><body>VIZ_BODY</body></html>")
    out = render_single_study_report(_ws, "s1")
    text = out.read_text()
    # Viz HTML is iframe-srcdoc-embedded, so the marker should be present
    # (HTML-escaped). The viz name surfaces as a section heading.
    assert "trace" in text
    assert "VIZ_BODY" in text


def test_render_includes_biological_summary(_ws):
    _write_study(
        _ws, "s1",
        report={"title": "S1"},
        biological_summary="DnaA drives the cell into replication.",
    )
    out = render_single_study_report(_ws, "s1")
    text = out.read_text()
    assert "Biological summary" in text
    assert "DnaA drives the cell" in text


def test_single_study_shell_loads_katex(_ws):
    # the single-study self-contained report is iframe'd (the parent SPA's
    # KaTeX can't reach into it) and offered standalone — so its own shell must
    # load the vendored KaTeX and typeset, or _multiline's math-awareness renders
    # nowhere. Math delimiters must also survive into the body.
    _write_study(
        _ws, "s1",
        report={"title": "S1"},
        biological_summary=r"Binding is set by $k_d$.",
    )
    out = render_single_study_report(_ws, "s1")
    text = out.read_text()
    assert "vendor/katex/katex.min.css" in text
    assert "vendor/katex/katex.min.js" in text
    assert "auto-render.min.js" in text
    assert "renderMathInElement" in text
    assert "$k_d$" in text


def test_render_emits_key_metrics(_ws):
    _write_study(_ws, "s1", report={
        "title": "S1",
        "key_metrics": [
            "band [300,800]",
            {"label": "DnaA count", "value": "~325", "status": "pass"},
        ],
    })
    out = render_single_study_report(_ws, "s1")
    text = out.read_text()
    assert "band [300,800]" in text
    assert "DnaA count" in text
    assert "~325" in text


def test_render_excludes_investigation_overview(_ws):
    """The whole point: the single-study report must NOT carry the
    investigation-level overview, comparative, or cross-study chrome."""
    _write_investigation(_ws, "inv", focus_study="s1",
                         lead="INVESTIGATION_LEAD",
                         at_a_glance=[{"study": "s1", "role": "AAG_ROLE"}],
                         glossary=[{"term": "X", "definition": "GLOSS_DEF"}])
    _write_study(_ws, "s1", report={"title": "S1"})
    out = render_single_study_report(_ws, "s1", investigation_slug="inv")
    text = out.read_text()
    assert "INVESTIGATION_LEAD" not in text
    assert "AAG_ROLE" not in text
    assert "GLOSS_DEF" not in text


def test_render_raises_when_study_missing(_ws):
    with pytest.raises(FileNotFoundError):
        render_single_study_report(_ws, "no-such-study")


# ---------------------------------------------------------------------------
# build_single_study_report_for_test (pure handler)
# ---------------------------------------------------------------------------


def test_handler_with_explicit_study(_ws):
    _write_study(_ws, "s1", report={"title": "S1"})
    resp, code = build_single_study_report_for_test(_ws, {"study": "s1"})
    assert code == 200, resp
    assert resp["study"] == "s1"
    assert resp["html_path"].endswith("single-study-s1.html")
    assert resp["size_bytes"] > 0


def test_handler_resolves_focus_study_from_investigation(_ws):
    _write_investigation(_ws, "inv", focus_study="s1")
    _write_study(_ws, "s1", report={"title": "S1"})
    resp, code = build_single_study_report_for_test(_ws, {"investigation": "inv"})
    assert code == 200, resp
    assert resp["study"] == "s1"
    assert resp["investigation"] == "inv"


def test_handler_explicit_study_wins_over_investigation_focus(_ws):
    _write_investigation(_ws, "inv", focus_study="s-focus")
    _write_study(_ws, "s-focus", report={"title": "Focus"})
    _write_study(_ws, "s-override", report={"title": "Override"})
    resp, code = build_single_study_report_for_test(
        _ws, {"investigation": "inv", "study": "s-override"},
    )
    assert code == 200, resp
    assert resp["study"] == "s-override"


def test_handler_400_when_neither_provided(_ws):
    resp, code = build_single_study_report_for_test(_ws, {})
    assert code == 400
    assert "required" in resp["error"]


def test_handler_404_when_investigation_has_no_focus_study(_ws):
    _write_investigation(_ws, "inv", title="no focus here")
    resp, code = build_single_study_report_for_test(_ws, {"investigation": "inv"})
    assert code == 404
    assert "focus_study" in resp["error"]


def test_handler_404_when_study_missing(_ws):
    resp, code = build_single_study_report_for_test(_ws, {"study": "nope"})
    assert code == 404
    assert "nope" in resp["error"] or "not found" in resp["error"]


def test_handler_writes_to_reports_dir(_ws):
    _write_study(_ws, "s1", report={"title": "S1"})
    resp, code = build_single_study_report_for_test(_ws, {"study": "s1"})
    assert code == 200
    out = _ws / "reports" / "single-study-s1.html"
    assert out.is_file()
    # html_path is relative to ws_root in the response
    assert resp["html_path"] == "reports/single-study-s1.html"


def test_handler_includes_report_narrative_slots(_ws):
    """The report.purpose/result/decision narrative slots from study.yaml
    should appear under 'Study narrative' in the rendered HTML."""
    _write_study(_ws, "s1", report={
        "title": "S1",
        "purpose": "PURPOSE_TEXT",
        "result": "RESULT_TEXT",
        "decision": "DECISION_TEXT",
    })
    resp, code = build_single_study_report_for_test(_ws, {"study": "s1"})
    assert code == 200
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert "PURPOSE_TEXT" in text
    assert "RESULT_TEXT" in text
    assert "DECISION_TEXT" in text
    assert "Study narrative" in text


def test_renders_sticky_strip_with_title_and_section_nav(_ws):
    """Single-study reports get a sticky top-of-page strip with the
    title + verdict + jump nav to Overview / Biology / Visualisations.
    Stays pinned via CSS position:sticky so the user can navigate
    long viz-heavy reports without scrolling back to the topbar."""
    _write_study(_ws, "s1", report={
        "title": "My Study",
        "verdict": "passing",
        "conclusion": "All good.",
    }, biological_summary="Mechanism prose.")
    resp, code = build_single_study_report_for_test(_ws, {"study": "s1"})
    assert code == 200
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    # Sticky strip + nav present
    assert 'class="ssr-sticky-strip"' in text
    assert 'class="ssr-sticky-title"' in text
    assert 'class="ssr-section-nav"' in text
    assert 'position: sticky' in text
    # Jump anchors target the section IDs
    assert 'href="#overview"' in text
    assert 'href="#biology"' in text
    assert 'id="overview"' in text
    assert 'id="biology"' in text


def test_section_nav_omits_chips_for_empty_sections(_ws):
    """If a section would render empty, its jump chip is suppressed —
    dead-end nav links are worse than no nav. The Overview chip still
    renders here because the report block contributes head_blocks."""
    _write_study(_ws, "s1", report={"title": "T", "conclusion": "x"})
    # No biological_summary / readouts / viz → those chips should be absent.
    resp, code = build_single_study_report_for_test(_ws, {"study": "s1"})
    assert code == 200
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'href="#overview"' in text       # has head_blocks
    assert 'href="#biology"' not in text    # no biological_summary
    assert 'href="#viz"' not in text        # no viz embeds


# ---------------------------------------------------------------------------
# W24 — skeptical-reader report mode
# ---------------------------------------------------------------------------

# These exercise the new render paths that lean on discovery_engine.reporting.rigor /
# needs_attention. The renderer degrades gracefully when those aren't
# importable, so skip the strict-content assertions in that case.
_HAS_RIGOR = False
try:  # pragma: no cover - environment dependent
    from discovery_engine.reporting.rigor import study_rigor, finding_evidential_weight  # noqa: F401
    from vivarium_workbench.lib.needs_attention import open_epistemic_debts  # noqa: F401
    _HAS_RIGOR = True
except Exception:  # pragma: no cover
    _HAS_RIGOR = False

_needs_rigor = pytest.mark.skipif(
    not _HAS_RIGOR, reason="pbg-superpowers rigor/needs_attention not importable")


def _rich_skeptic_study(ws: Path, slug: str = "s1") -> Path:
    """A study with the fields the skeptic mode / weight / debts read."""
    return _write_study(
        ws, slug,
        report={"title": "Rich", "conclusion": "done"},
        objective="Test the thing.",
        falsifiability="A growth rate outside [0.1, 0.5] would overturn this.",
        findings=[{
            "id": "F-01", "tier": "interpretation", "mechanism_origin": "emergent",
            "statement": "The model reproduces the observed division time.",
            "evidence": {"from_test": "division-time", "observed": "42 min"},
            "next_action": "Sweep the elongation rate to confirm.",
            "calibration_anchor": {"divergence_factor": 1.2},
        }],
        controls=[{
            "name": "shuffle-control", "kind": "negative", "result": "PASS",
            "observed": "no division", "expected": "no division",
        }],
        alternative_hypotheses=[
            {"claim": "It is an artifact.", "status": "excluded",
             "discriminated_by": "division-time"},
            {"claim": "Something else entirely.", "status": "not-excluded"},
        ],
        robustness={"n_replicates": 3, "seeds": [0, 1, 2]},
        limitations=["Single medium only."],
        behavior_tests=[{"name": "division-time", "pass_if": {"op": "in_range",
                                                              "low": 0.1, "high": 0.5}}],
    )


def test_skeptic_mode_writes_distinct_file_and_reorders(_ws):
    _rich_skeptic_study(_ws)
    resp, code = build_single_study_report_for_test(
        _ws, {"study": "s1", "skeptic": True})
    assert code == 200
    assert resp["skeptic"] is True
    assert resp["html_path"] == "reports/single-study-s1-skeptic.html"
    out = _ws / "reports" / "single-study-s1-skeptic.html"
    assert out.is_file()
    # The default (non-skeptic) file is NOT clobbered.
    assert not (_ws / "reports" / "single-study-s1.html").is_file()
    text = out.read_text()
    # Audit trail leads the body, before the conclusion verdicts.
    assert 'id="audit-trail"' in text
    if 'id="verdicts"' in text:
        assert text.index('id="audit-trail"') < text.index('id="verdicts"')


def test_skeptic_audit_trail_threshold_provenance_none(_ws):
    # No behavior-test band carries cites / calibration_anchor → "none".
    _write_study(_ws, "s1", report={"title": "T"},
                 findings=[{"id": "F-01", "statement": "claim"}],
                 behavior_tests=[{"name": "x", "pass_if": {"op": "at_least", "low": 1}}])
    render_single_study_report(_ws, "s1", skeptic=True)
    text = (_ws / "reports" / "single-study-s1-skeptic.html").read_text()
    assert "Threshold provenance" in text
    assert "none" in text.lower()


def test_non_skeptic_mode_has_no_audit_trail(_ws):
    _rich_skeptic_study(_ws)
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'id="audit-trail"' not in text


# ---------------------------------------------------------------------------
# W8 — per-finding evidential-weight chip
# ---------------------------------------------------------------------------

@_needs_rigor
def test_finding_weight_chip_rendered(_ws):
    _rich_skeptic_study(_ws)
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'class="finding-weight"' in text
    # A well-supported finding should not be labelled weak.
    assert ("strong" in text) or ("moderate" in text)


# ---------------------------------------------------------------------------
# W15 — open epistemic debts panel
# ---------------------------------------------------------------------------

@_needs_rigor
def test_epistemic_debts_panel_rendered(_ws):
    # A bare study with no controls/alternatives/replication accrues debts.
    _write_study(_ws, "s1", report={"title": "Bare"},
                 findings=[{"id": "F-01", "statement": "An untested claim."}])
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'id="epistemic-debts"' in text
    assert "Open epistemic debts" in text


# ---------------------------------------------------------------------------
# Wave 2 — C-COMMIT / C-INVAR / C-CF / C-MODELCARD render sections.
# Each consumes a field the model WRITES into study.yaml and degrades to no
# section when the field is absent.
# ---------------------------------------------------------------------------

from vivarium_workbench.lib.single_study_report import (  # noqa: E402
    _render_model_card,
    _render_representation,
)


def test_composition_commitment_panel_rendered(_ws):
    _write_study(
        _ws, "s1", report={"title": "S1"},
        composition_commitment={
            "component_added": ["Membrane"],
            "deficit_addressed": {"note": "no boundary producer",
                                  "closure_gap_item": ["membrane_lipids"]},
            "new_behavior": ["grows-boundary"],
            "invariants_required": [{"study": "study-1-loop", "test": "closes-loop"}],
            "alternatives_excluded": ["external-maintenance"],
        },
    )
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'id="commitment"' in text
    assert "Theoretical commitment" in text
    assert "Membrane" in text
    assert "membrane_lipids" in text
    assert "study-1-loop" in text
    assert "external-maintenance" in text


def test_composition_commitment_omitted_when_absent(_ws):
    _write_study(_ws, "s1", report={"title": "S1"})
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'id="commitment"' not in text


def test_invariant_checks_section_rendered_and_ordered(_ws):
    _write_study(
        _ws, "s1", report={"title": "S1"},
        invariant_check=[
            {"study": "study-1", "test": "closes-loop", "prior": 0.0,
             "now": 0.0, "status": "preserved"},
            {"study": "study-1", "test": "precarious", "prior": 1.0,
             "now": 0.2, "status": "invalidated"},
        ],
    )
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'id="invariants"' in text
    assert "Invariant checks" in text
    # invalidated must sort before preserved (gap statuses first). Compare the
    # status-chip positions (the intro prose also contains "preserved").
    assert text.index(">invalidated</span>") < text.index(">preserved</span>")


def test_causal_necessity_table_rendered(_ws):
    _write_study(
        _ws, "s1", report={"title": "S1"},
        ablations=[
            {"process": "membrane", "target": ["membrane_lipids"], "mode": "knockout",
             "behavior_test": "grows-boundary", "baseline_result": True,
             "ablated_result": False, "role": "necessary", "causally_necessary": True},
            {"process": "supply", "target": ["nutrient"], "mode": "scale",
             "behavior_test": "grows-boundary", "baseline_result": True,
             "ablated_result": True, "role": "redundant", "causally_necessary": False},
        ],
    )
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'id="causal-necessity"' in text
    assert "Causal necessity" in text
    assert "membrane_lipids" in text
    assert "knockout" in text
    assert "necessary" in text and "redundant" in text


def test_model_card_from_composite_doc():
    doc = {
        "nutrient": 0.0,
        "membrane_lipids": 40.0,
        "membrane": {
            "_type": "process", "address": "local:Membrane",
            "config": {"rate": 1.0},
            "inputs": {"lipid": ["lipid"], "membrane_lipids": ["membrane_lipids"]},
            "outputs": {"membrane_lipids": ["membrane_lipids"]},
            "doc": "Grows the boundary by incorporating lipids.",
        },
    }
    html = _render_model_card(
        doc,
        model_representation={"boundary": ["nutrient"]},
        readouts=[{"name": "membrane-size"}],
        behavior_tests=[{"measure": {"path": "membrane_lipids"}}],
        variants=[{"name": "starved"}],
    )
    assert 'id="model-card"' in html
    assert "Membrane" in html and "local:Membrane" in html
    assert "membrane_lipids" in html
    assert "membrane-size" in html       # observable
    assert "starved" in html             # perturbation
    assert "boundary" in html            # store boundary badge


def test_model_card_accepts_state_wrapper_and_omits_when_empty():
    assert _render_model_card(None) == ""
    assert _render_model_card({}) == ""
    wrapped = {"state": {"p": {"_type": "process", "address": "local:P",
                               "inputs": {}, "outputs": {}}}}
    assert 'id="model-card"' in _render_model_card(wrapped)


def test_representation_table_rendered():
    mr = {
        "provides": ["lipid"],
        "requires": ["nutrient"],
        "boundary": ["nutrient"],
        "derived": ["volume"],
        "self_produced": ["membrane_lipids"],
        "gap": [],
        "interface_closed": True,
        "semantic": {"semantically_closed": False},
    }
    html = _render_representation(mr)
    assert 'id="representation"' in html
    assert "Representation claims" in html
    assert "self-produced" in html
    assert "boundary-crossing" in html
    assert "derived" in html
    assert "CLOSED" in html and "OPEN" in html


def test_representation_omitted_when_absent():
    assert _render_representation(None) == ""
    assert _render_representation({}) == ""


# ---------------------------------------------------------------------------
# Wave 3a — workflow typing + framing render (critiques #10 / #7 / #18)
# ---------------------------------------------------------------------------

from vivarium_workbench.lib.single_study_report import (  # noqa: E402
    _study_type,
    _render_study_type_badge,
    _next_action_type_chip,
    _render_preregistration_chip,
)


def test_study_type_reads_field_and_aliases():
    # #10 — explicit study_type wins; kind/study_kind are aliases; default standard.
    assert _study_type({"study_type": "diagnostic"}) == "diagnostic"
    assert _study_type({"kind": "adversarial"}) == "adversarial"
    assert _study_type({"study_kind": "confirmatory"}) == "confirmatory"
    assert _study_type({}) == "standard"
    # Unknown value falls through to the default.
    assert _study_type({"study_type": "bogus"}) == "standard"


def test_study_type_badge_omits_implicit_standard():
    assert _render_study_type_badge({}) == ""
    assert _render_study_type_badge({"study_type": "standard"}) == ""
    badge = _render_study_type_badge({"study_type": "adversarial"})
    assert "adversarial" in badge and "study-type-badge" in badge


def test_study_type_badge_in_report_header(_ws):
    _write_study(_ws, "s1", report={"title": "S1"}, study_type="diagnostic")
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert "study-type-badge" in text
    assert "diagnostic" in text


def test_next_action_type_chip_known_and_absent():
    # #7 — known enum value renders; absent → no chip.
    assert _next_action_type_chip({}) == ""
    assert _next_action_type_chip({"next_action_type": ""}) == ""
    chip = _next_action_type_chip({"next_action_type": "calibrate"})
    assert "calibrate" in chip and "next-action-type" in chip
    # Unknown still renders (faithful to the model; the linter flags it).
    assert "weird" in _next_action_type_chip({"next_action_type": "weird"})


def test_next_action_type_chip_in_report_finding(_ws):
    _write_study(
        _ws, "s1", report={"title": "S1"},
        findings=[{"id": "F-01", "tier": "observation",
                   "statement": "DnaA peaks at initiation.",
                   "next_action": "rerun across seeds",
                   "next_action_type": "replicate"}],
    )
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert "next-action-type" in text
    assert "replicate" in text


def test_preregistration_chip_omitted_when_no_block(_ws):
    # #18 — no preregistered block → no chip (also covers the no-pbg degrade).
    assert _render_preregistration_chip({}) == ""
    _write_study(_ws, "s1", report={"title": "S1"})
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert "prereg-chip" not in text


def test_preregistration_chip_renders_from_status(monkeypatch):
    # #18 — drive the chip directly via a stubbed preregistration_status so the
    # render is covered even when pbg-superpowers isn't importable.
    import vivarium_workbench.lib.single_study_report as ssr
    monkeypatch.setattr(
        ssr, "_preregistration_status",
        lambda spec: {"preregistered": True, "registered_before_run": True,
                      "criteria_match": True},
    )
    chip = ssr._render_preregistration_chip({"preregistered": {"criteria": []}})
    assert "prereg-chip" in chip and "pre-registered" in chip

    monkeypatch.setattr(
        ssr, "_preregistration_status",
        lambda spec: {"preregistered": True, "registered_before_run": False,
                      "criteria_match": False},
    )
    chip2 = ssr._render_preregistration_chip({"preregistered": {"criteria": []}})
    assert "post-hoc" in chip2 and "drifted" in chip2


# ---------------------------------------------------------------------------
# Wave 3b — per-finding claim_scope (#21) / generality (#22) / lifecycle (#25)
# chips + measurement-integrity section (threshold provenance/sensitivity #9,
# calibration ladder #20).
# ---------------------------------------------------------------------------

from vivarium_workbench.lib.single_study_report import (  # noqa: E402
    _claim_scope_chip,
    _generality_chip,
)
from vivarium_workbench.lib.single_study_report_rigor import (  # noqa: E402
    _threshold_provenance_chip,
    _pass_if_text,
    _render_threshold_sensitivity,
    _render_calibration_ladder,
)


def test_claim_scope_chip_known_and_absent():
    # #21 — present value renders; absent → no chip.
    assert _claim_scope_chip({}) == ""
    assert _claim_scope_chip({"claim_scope": ""}) == ""
    chip = _claim_scope_chip({"claim_scope": "theoretical"})
    assert "theoretical" in chip and "claim-scope" in chip
    # Unknown value still renders (faithful to the model).
    assert "weird" in _claim_scope_chip({"claim_scope": "weird"})


def test_generality_chip_axes_and_level():
    # #22 — level coloured, axis count surfaced, axes in tooltip.
    assert _generality_chip({}) == ""
    assert _generality_chip({"generality": {}}) == ""
    chip = _generality_chip({"generality": {
        "axes_tested": ["parameter_regime", "initial_conditions"],
        "level": "mechanism"}})
    assert "generality" in chip and "mechanism" in chip
    assert "2 ax" in chip                       # axis count
    assert "parameter_regime" in chip           # in the title tooltip
    # Axes-only (no level) still renders.
    assert "generality" in _generality_chip(
        {"generality": {"axes_tested": ["geometry"]}})


def test_lifecycle_chip_authored_and_floor(monkeypatch):
    # #25 — authored value wins; absent → derived floor (marked); none → ''.
    import vivarium_workbench.lib.single_study_report as ssr
    monkeypatch.setattr(ssr, "_lifecycle_floor", lambda spec, f: None)
    assert ssr._lifecycle_chip({}, {}) == ""
    authored = ssr._lifecycle_chip({}, {"lifecycle_state": "generalized"})
    assert "generalized" in authored and "lifecycle-state" in authored
    assert "floor" not in authored
    # No authored state but a derived floor → chip shows the floor, marked.
    monkeypatch.setattr(ssr, "_lifecycle_floor",
                        lambda spec, f: "tested-vs-alternatives")
    derived = ssr._lifecycle_chip({}, {"id": "F-01"})
    assert "tested-vs-alternatives" in derived and "floor" in derived


def test_finding_chips_in_report(_ws):
    _write_study(
        _ws, "s1", report={"title": "S1"},
        findings=[{"id": "F-01", "tier": "interpretation",
                   "statement": "Life becomes mind.",
                   "claim_scope": "theoretical",
                   "generality": {"axes_tested": ["parameter_regime"],
                                  "level": "instance_specific"},
                   "lifecycle_state": "provisional-claim"}],
    )
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert "claim-scope" in text and "theoretical" in text
    assert "generality" in text
    assert "lifecycle-state" in text and "provisional-claim" in text


def test_pass_if_text_renders_ops():
    assert _pass_if_text({"op": "in_range", "low": 0.1, "high": 0.5}) == "in [0.1, 0.5]"
    assert "≥" in _pass_if_text({"op": "at_least", "low": 3})
    assert "≤" in _pass_if_text({"op": "at_most", "high": 9})
    assert "= 5" in _pass_if_text({"op": "equals", "value": 5})


def test_threshold_provenance_chip():
    # #9 — kind pill renders; note goes in the tooltip; absent → ''.
    assert _threshold_provenance_chip({}) == ""
    assert _threshold_provenance_chip({"note": "x"}) == ""
    chip = _threshold_provenance_chip({"kind": "literature", "note": "Boesen 2024"})
    assert "literature" in chip and "threshold-provenance" in chip
    assert "Boesen 2024" in chip                # in the title tooltip


def test_render_threshold_sensitivity_view():
    assert _render_threshold_sensitivity(None) == ""
    assert _render_threshold_sensitivity([]) == ""
    html = _render_threshold_sensitivity([
        {"cutoff": 0.08, "result": "PASS"},
        {"cutoff": 0.12, "result": "FAIL"},
    ])
    assert "threshold-sensitivity" in html
    assert "±20%" in html
    assert "0.08" in html and "0.12" in html


def test_render_calibration_ladder():
    # #20 — table with rung cells + filled-count badge; absent → ''.
    assert _render_calibration_ladder({}) == ""
    html = _render_calibration_ladder({"calibration_ladder": [
        {"metric": "containment", "known_fail": "leaky-ctrl",
         "known_pass": "sealed-ctrl", "borderline": None, "stress": None},
    ]})
    assert "calibration-ladder" in html
    assert "containment" in html
    assert "leaky-ctrl" in html and "sealed-ctrl" in html
    assert "2/4" in html                        # filled-rung count


def test_measurement_integrity_section_provenance_and_ladder(_ws):
    _write_study(
        _ws, "s1", report={"title": "S1"},
        behavior_tests=[{
            "name": "growth-rate", "pass_if": {
                "op": "in_range", "low": 0.1, "high": 0.5,
                "provenance": {"kind": "calibration", "note": "fit to Taheri-Araghi"}}}],
        calibration_ladder=[{"metric": "growth", "known_fail": "starve-ctrl",
                             "known_pass": "rich-ctrl"}],
    )
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'id="measurement-integrity"' in text
    assert "Measurement integrity" in text
    assert "calibration" in text               # provenance kind
    assert "fit to Taheri-Araghi" in text      # note
    assert "growth-rate" in text               # band name
    assert 'id="calibration-ladder"' in text
    assert "starve-ctrl" in text


def test_measurement_integrity_omitted_when_absent(_ws):
    _write_study(_ws, "s1", report={"title": "S1"},
                 behavior_tests=[{"name": "x", "pass_if": {"op": "at_least", "low": 1}}])
    # A band without provenance and no calibration_ladder → section omitted
    # (unless rigor.threshold_sensitivity is importable AND returns rows; the
    # bare 'x' test has no recorded outcomes, so it stays guarded/None).
    render_single_study_report(_ws, "s1")
    text = (_ws / "reports" / "single-study-s1.html").read_text()
    assert 'id="measurement-integrity"' not in text


def test_measurement_integrity_sensitivity_via_stub(monkeypatch, _ws):
    # #9 — drive the sensitivity mini-view through a stubbed bridge so the
    # render is covered even when pbg-superpowers lacks threshold_sensitivity.
    import vivarium_workbench.lib.single_study_report_rigor as ssr
    monkeypatch.setattr(ssr, "_threshold_sensitivity",
                        lambda spec, name: [{"cutoff": 0.9, "result": "PASS"},
                                            {"cutoff": 1.1, "result": "FAIL"}])
    html = ssr._render_measurement_integrity({
        "behavior_tests": [{"name": "div-time", "pass_if": {"op": "at_least", "low": 1}}],
    })
    assert 'id="measurement-integrity"' in html
    assert "threshold-sensitivity" in html
    assert "div-time" in html


# ---------------------------------------------------------------------------
# Tier-C single-source fallbacks: a study with no compact ``report:`` block
# renders confidence / conclusion / caveat / metrics from the canonical
# top-level fields + run outcomes (field-redundancy review).
# ---------------------------------------------------------------------------


def test_collapsed_study_falls_back_to_canonical_fields(_ws):
    _write_study(
        _ws, "og-collapsed",
        title="The Collapsed Vent",
        confidence="Accepted",
        gate_status="passed",
        claim="Habitability is a bounded region of the operating space.",
        conclusion="Validated geochemical testbed for og-01.",
        limitations=["Heat-partition fraction calibrated to the observed vent temperature."],
        findings=[{"statement": "Outlet settles inside the Lost City window.", "status": "confirms"}],
        runs=[{"name": "r1", "status": "completed",
               "outcomes": {"vent-ph-in-range": {"result": "PASS", "observed": "9.37"}}}],
    )
    html = Path(render_single_study_report(str(_ws), "og-collapsed")).read_text()
    assert "Accepted" in html                                       # confidence <- study.confidence
    assert "Heat-partition fraction calibrated" in html             # caveat <- limitations[0]
    assert "Validated geochemical testbed for og-01" in html        # conclusion <- top-level conclusion
    assert "9.37" in html                                           # key_metrics derived from run outcomes
    assert "Outlet settles inside the Lost City window" in html     # main_insight <- first finding


def test_authored_report_block_still_wins(_ws):
    _write_study(
        _ws, "og-authored",
        title="Top Title",
        confidence="Accepted",
        conclusion="Top-level conclusion that must be overridden.",
        report={"confidence": "high",
                "caveat": "Authored caveat wins.",
                "conclusion": "Authored conclusion wins."},
    )
    html = Path(render_single_study_report(str(_ws), "og-authored")).read_text()
    assert "Authored caveat wins" in html
    assert "Authored conclusion wins" in html
    assert "Top-level conclusion that must be overridden" not in html
