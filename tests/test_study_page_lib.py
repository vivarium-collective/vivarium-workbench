"""Tests for vivarium_workbench.lib.study_page.

Covers:
- build_study_detail_page: slug validation → 404, unknown slug → 404, valid → 200
- render_study_detail_html: real Jinja render against a minimal spec
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    """Workspace with one study under investigations/<slug>/spec.yaml.

    Uses the legacy v2 variants shape (one variant with source) which passes
    the spec validator — identical to the shape used by test_study_detail_page.py.
    """
    slug = "dnaa-01-binding"
    inv = tmp_path / "investigations" / slug
    inv.mkdir(parents=True)
    (inv / "spec.yaml").write_text(yaml.safe_dump({
        "name": slug,
        "title": "DnaA Binding Study",
        "baseline": "dnaa-binding-baseline",
        "status": "draft",
        "objective": "Test DnaA binding kinetics.",
        "question": "",
        "hypothesis": "",
        "comparisons": [],
        "conclusions": "",
        "variants": [
            {
                "name": "dnaa-binding-baseline",
                "source": "viva_basic_processes.composites.test.dummy",
                "document": "./composites/dnaa-binding-baseline.yaml",
            },
        ],
        "runs": [],
    }), encoding="utf-8")
    return tmp_path


class TestBuildStudyDetailPage:
    def test_invalid_slug_returns_404_not_found(self, ws: Path):
        from vivarium_workbench.lib.study_page import build_study_detail_page
        html, status = build_study_detail_page(ws, "../etc/passwd")
        assert status == 404
        assert "<h1>Not found</h1>" in html

    def test_invalid_slug_leading_dot(self, ws: Path):
        from vivarium_workbench.lib.study_page import build_study_detail_page
        html, status = build_study_detail_page(ws, ".hidden")
        assert status == 404
        assert "<h1>Not found</h1>" in html

    def test_invalid_slug_uppercase(self, ws: Path):
        from vivarium_workbench.lib.study_page import build_study_detail_page
        html, status = build_study_detail_page(ws, "BadSlug")
        assert status == 404
        assert "<h1>Not found</h1>" in html

    def test_unknown_slug_returns_404_study_not_found(self, ws: Path):
        from vivarium_workbench.lib.study_page import build_study_detail_page
        html, status = build_study_detail_page(ws, "does-not-exist")
        assert status == 404
        assert "<h1>Study not found</h1>" in html
        assert "<code>does-not-exist</code>" in html

    def test_invalid_spec_returns_error_card_not_empty(self, ws: Path, monkeypatch):
        """A study whose spec fails to load renders a 400 error card naming the
        problem, instead of letting InvestigationSpecError propagate to an empty
        HTTP response ("localhost didn't send any data")."""
        import vivarium_workbench.lib.study_spec as ss
        from vivarium_workbench.lib import study_page as sp
        from vivarium_workbench.lib.investigations import InvestigationSpecError

        def boom(ws_root, name):
            raise InvestigationSpecError(
                "'baseline' must be a non-empty list of composites"
            )

        monkeypatch.setattr(ss, "load_study_detail_spec", boom)
        html, status = sp.build_study_detail_page(ws, "dnaa-01-binding")
        assert status == 400
        assert html and "failed to load" in html
        assert "baseline" in html            # the offending field is named
        assert "dnaa-01-binding" in html     # and the study is identified

    def test_error_card_escapes_html_in_message(self, ws: Path, monkeypatch):
        """The loader message is HTML-escaped so it can't inject markup."""
        import vivarium_workbench.lib.study_spec as ss
        from vivarium_workbench.lib import study_page as sp
        from vivarium_workbench.lib.investigations import InvestigationSpecError

        monkeypatch.setattr(
            ss, "load_study_detail_spec",
            lambda ws_root, name: (_ for _ in ()).throw(
                InvestigationSpecError("<script>x</script>")
            ),
        )
        html, status = sp.build_study_detail_page(ws, "dnaa-01-binding")
        assert status == 400
        assert "<script>x</script>" not in html
        assert "&lt;script&gt;" in html

    def test_error_card_has_feedback_affordance(self, ws: Path, monkeypatch):
        """A reviewer must be able to give feedback even when the study can't
        render: the error card carries a form that POSTs to the agent inbox
        endpoint, with a comment box and a send button."""
        import vivarium_workbench.lib.study_spec as ss
        from vivarium_workbench.lib import study_page as sp
        from vivarium_workbench.lib.investigations import InvestigationSpecError

        monkeypatch.setattr(
            ss, "load_study_detail_spec",
            lambda ws_root, name: (_ for _ in ()).throw(
                InvestigationSpecError("variants[0] must declare 'source'")
            ),
        )
        html, status = sp.build_study_detail_page(ws, "dnaa-01-binding")
        assert status == 400
        # posts to the same endpoint the study-page widget uses
        assert "/api/feedback-to-agent" in html
        # a place to type the note and a control to send it
        assert "<textarea" in html
        assert "Send to agent" in html

    def test_error_card_feedback_carries_slug_and_error(self, ws: Path, monkeypatch):
        """The feedback payload the card builds is self-locating: it names the
        broken study (so the inbox file is named for it and the agent knows which
        study) and includes the structural error as context."""
        import json

        import vivarium_workbench.lib.study_spec as ss
        from vivarium_workbench.lib import study_page as sp
        from vivarium_workbench.lib.investigations import InvestigationSpecError

        monkeypatch.setattr(
            ss, "load_study_detail_spec",
            lambda ws_root, name: (_ for _ in ()).throw(
                InvestigationSpecError("variants[0] must declare 'source'")
            ),
        )
        html, status = sp.build_study_detail_page(ws, "dnaa-01-binding")
        assert status == 400
        # the slug and the error are embedded as JSON (safely encoded) so the
        # inline script can build the {meta, annotations} payload
        assert json.dumps("dnaa-01-binding") in html
        assert json.dumps("variants[0] must declare 'source'") in html

    def test_valid_study_returns_200(self, ws: Path):
        from vivarium_workbench.lib.study_page import build_study_detail_page
        html, status = build_study_detail_page(ws, "dnaa-01-binding")
        assert status == 200
        assert isinstance(html, str)
        assert len(html) > 100

    def test_valid_study_html_contains_study_name(self, ws: Path):
        from vivarium_workbench.lib.study_page import build_study_detail_page
        html, status = build_study_detail_page(ws, "dnaa-01-binding")
        assert status == 200
        # The template renders the study name somewhere on the page
        assert "dnaa-01-binding" in html or "DnaA Binding Study" in html

    def test_underscore_slug_is_valid(self, ws: Path, tmp_path: Path):
        """Slugs with underscores (e.g. generated study names) must be accepted."""
        from vivarium_workbench.lib.study_page import build_study_detail_page
        slug = "study-monod_kinetics-01"
        inv = tmp_path / "studies" / slug
        inv.mkdir(parents=True)
        (inv / "study.yaml").write_text(yaml.safe_dump({
            "name": slug,
            "baseline": "monod-kinetics",
            "status": "draft",
            "objective": "",
            "question": "",
            "hypothesis": "",
            "comparisons": [],
            "conclusions": "",
            "variants": [
                {
                    "name": "monod-kinetics",
                    "source": "some.module.composite",
                    "document": "./composites/monod-kinetics.yaml",
                },
            ],
            "runs": [],
        }), encoding="utf-8")
        html, status = build_study_detail_page(tmp_path, slug)
        assert status == 200


class TestRenderStudyDetailHtml:
    def test_render_produces_html_with_tab_scaffold(self, ws: Path):
        """The real Jinja render includes the 5-tab study-layout scaffold."""
        from vivarium_workbench.lib.study_page import render_study_detail_html
        from vivarium_workbench.lib.study_spec import load_study_detail_spec
        spec = load_study_detail_spec(ws, "dnaa-01-binding")
        assert spec is not None
        html = render_study_detail_html(ws, "dnaa-01-binding", spec)
        # The 5-tab study-layout reorg: Overview/Model/Simulations/Audit/Decide map
        # to these data-kinds (the prior 11 spine tabs were consolidated into them).
        for kind in ("overview", "compose", "simulate", "audit", "conclusions"):
            assert f'data-kind="{kind}"' in html, f"tab {kind!r} missing from render"

    def test_render_includes_study_name_in_js(self, ws: Path):
        """The rendered page sets window._studyName (fetch-seam pattern)."""
        from vivarium_workbench.lib.study_page import render_study_detail_html
        from vivarium_workbench.lib.study_spec import load_study_detail_spec
        spec = load_study_detail_spec(ws, "dnaa-01-binding")
        assert spec is not None
        html = render_study_detail_html(ws, "dnaa-01-binding", spec)
        assert "window._studyName" in html

    def test_builder_delegates_to_render_via_monkeypatch(self, ws: Path, monkeypatch):
        """build_study_detail_page delegates to render_study_detail_html."""
        import vivarium_workbench.lib.study_page as sp
        called = []

        def fake_render(ws_root, name, spec, *, base_path="", asset_version=""):
            called.append((ws_root, name, base_path))
            return "<html>STUB</html>"

        monkeypatch.setattr(sp, "render_study_detail_html", fake_render)
        html, status = sp.build_study_detail_page(ws, "dnaa-01-binding")
        assert status == 200
        assert html == "<html>STUB</html>"
        assert called == [(ws, "dnaa-01-binding", "")]

    def test_builder_forwards_base_path_to_render(self, ws: Path, monkeypatch):
        """build_study_detail_page(..., base_path=...) reaches render_study_detail_html."""
        import vivarium_workbench.lib.study_page as sp
        called = []

        def fake_render(ws_root, name, spec, *, base_path="", asset_version=""):
            called.append(base_path)
            return "<html>STUB</html>"

        monkeypatch.setattr(sp, "render_study_detail_html", fake_render)
        html, status = sp.build_study_detail_page(ws, "dnaa-01-binding", base_path="/workbench")
        assert status == 200
        assert called == ["/workbench"]


class TestRenderStudyDetailHtmlBasePath:
    """base_path threading: subpath-hosting asset/API refs (regression coverage
    for the /workbench k8s deployment where study-detail.html's hardcoded
    root-absolute refs 404'd behind the ALB — see .todo/plans/1-fix-study-detail-interactivity.md)."""

    def test_default_base_path_normalizes_to_assets_prefix(self, ws: Path):
        """No base_path (root hosting): refs still resolve via /assets/<name>
        (normalized from /style.css etc.) — /assets/<name> and /<name> resolve
        identically via lib.static_serving.resolve_asset's strip-retry, so this
        is a safe, non-breaking change even without a base_path."""
        from vivarium_workbench.lib.study_page import render_study_detail_html
        from vivarium_workbench.lib.study_spec import load_study_detail_spec
        spec = load_study_detail_spec(ws, "dnaa-01-binding")
        assert spec is not None
        html = render_study_detail_html(ws, "dnaa-01-binding", spec)
        assert 'href="/assets/style.css"' in html
        assert 'src="/assets/data-source.js"' in html
        assert 'src="/assets/configure-run.js"' in html
        assert 'src="/assets/study-detail.js"' in html
        assert 'href="/api/study-analysis-zip?study=dnaa-01-binding"' in html

    def test_base_path_prefixes_asset_and_api_refs(self, ws: Path):
        from vivarium_workbench.lib.study_page import render_study_detail_html
        from vivarium_workbench.lib.study_spec import load_study_detail_spec
        spec = load_study_detail_spec(ws, "dnaa-01-binding")
        assert spec is not None
        html = render_study_detail_html(ws, "dnaa-01-binding", spec, base_path="/workbench")
        assert 'href="/workbench/assets/style.css"' in html
        assert 'src="/workbench/assets/data-source.js"' in html
        assert 'src="/workbench/assets/configure-run.js"' in html
        assert 'src="/workbench/assets/study-detail.js"' in html
        assert 'href="/workbench/api/study-analysis-zip?study=dnaa-01-binding"' in html

    def test_base_path_injects_dash_config_and_shim(self, ws: Path):
        from vivarium_workbench.lib.study_page import render_study_detail_html
        from vivarium_workbench.lib.study_spec import load_study_detail_spec
        spec = load_study_detail_spec(ws, "dnaa-01-binding")
        assert spec is not None
        html = render_study_detail_html(ws, "dnaa-01-binding", spec, base_path="/workbench")
        assert 'basePath: "/workbench"' in html
        assert "window.__BASE_PATH__" in html  # runtime fetch/XHR/EventSource shim

    def test_build_study_detail_page_threads_base_path(self, ws: Path):
        from vivarium_workbench.lib.study_page import build_study_detail_page
        html, status = build_study_detail_page(ws, "dnaa-01-binding", base_path="/workbench")
        assert status == 200
        assert 'href="/workbench/assets/style.css"' in html

    def test_base_path_prefixes_reports_embed_urls(self):
        """Root-absolute ``/reports/…`` embed_visualizations URLs (iframe src +
        'Open in new tab' href) are base-path-prefixed so they resolve to the
        dashboard under the prefix — not the ALB root, which in the sms-api
        co-tenant deploy is PTools (the 'Not Found' misroute)."""
        from vivarium_workbench.lib.report import _apply_live_base_path
        fig = "/reports/figures/showcase-2/mass_composition_interactive.html"
        html = (
            f'<a href="{fig}" target="_blank">Open</a>'
            f'<iframe src="{fig}"></iframe>'
            '<a href="/api/x">api</a>'
            '<script src="https://cdn.plot.ly/plotly.min.js"></script>'
        )
        out = _apply_live_base_path(html, "/workbench")
        assert out.count(f'/workbench{fig}') == 2          # href + iframe src
        assert f'"{fig}"' not in out                       # no un-prefixed leak
        assert 'href="/api/x"' in out                      # /api/ left for the runtime shim
        assert 'src="https://cdn.plot.ly/plotly.min.js"' in out  # external untouched
        # empty base_path (local root hosting) is a no-op
        assert _apply_live_base_path(html, "") == html


def test_pillar_labels_derive_from_the_section_registry(ws: Path):
    """The study-detail pillar labels render FROM the Section registry (P2), so the
    tab taxonomy has one source of truth — Audit->Tests, Visualizations->Figures."""
    from vivarium_workbench.lib.study_page import render_study_detail_html
    from viva_core.study_sections import section_labels
    from vivarium_workbench.lib.study_spec import load_study_detail_spec

    spec = load_study_detail_spec(ws, "dnaa-01-binding")
    assert spec is not None
    html = render_study_detail_html(ws, "dnaa-01-binding", spec)
    labels = section_labels()
    assert labels["audit"] == "Tests" and labels["visualize"] == "Figures"
    # the canonical labels render as the pillar buttons
    assert '<span class="pillar-label">Tests</span>' in html
    assert '<span class="pillar-label">Figures</span>' in html
    # the legacy names no longer appear AS pillar labels
    assert '<span class="pillar-label">Audit</span>' not in html
    assert '<span class="pillar-label">Visualizations</span>' not in html
