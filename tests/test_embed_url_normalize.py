"""Embed-visualization URL normalization + dedupe.

Hub bug (viva-tb-multiscale, 2026-12): a study.yaml-declared embed carried a
workspace-RELATIVE url (``workspace/reports/figures/<slug>/x.html`` — no leading
slash). On the study page (``…/studies/<slug>/``) that resolved to the nested
``…/studies/<slug>/workspace/reports/…`` → 404, and the publisher's base-path
staging skipped it (it only prefixes root-absolute urls). Meanwhile
``discover_viz_html_files`` auto-surfaced the SAME file as the root-absolute
``/workspace/reports/figures/<slug>/x.html`` — so the study shell rendered the
figure twice, one iframe broken.

Fix: ``normalize_embed_url`` root-absolute-izes relative embed urls, and
``load_study_detail_spec`` dedupes entries that resolve to the same file.
"""
from vivarium_workbench.lib import study_spec
from vivarium_workbench.lib.study_spec import normalize_embed_url


def test_normalize_embed_url_prefixes_workspace_relative():
    # Relative (the bug form) → root-absolute.
    assert normalize_embed_url("workspace/reports/figures/s/x.html") == \
        "/workspace/reports/figures/s/x.html"
    assert normalize_embed_url("reports/figures/s/x.html") == "/reports/figures/s/x.html"


def test_normalize_embed_url_leaves_absolute_forms_untouched():
    for u in (
        "/reports/figures/s/x.html",          # already root-absolute
        "https://example.com/x.html",
        "http://example.com/x.html",
        "//cdn.example.com/x.html",           # protocol-relative
        "data:text/html,<p>hi</p>",
        "#frag",
        "mailto:a@b.c",
    ):
        assert normalize_embed_url(u) == u


def test_normalize_embed_url_handles_non_strings():
    assert normalize_embed_url(None) is None
    assert normalize_embed_url("") == ""
    assert normalize_embed_url(42) == 42


def test_load_study_detail_spec_normalizes_and_dedupes_embeds(tmp_path):
    """A declared relative embed + its auto-discovered root-absolute twin collapse
    to ONE root-absolute entry (not a broken relative iframe plus a working one)."""
    ws = tmp_path
    (ws / "studies" / "demo").mkdir(parents=True)
    # discover_viz_html_files (source 2, no runs.db gate) auto-surfaces this file
    # as the root-absolute "/reports/figures/demo/fig.html".
    fig = ws / "reports" / "figures" / "demo"
    fig.mkdir(parents=True)
    (fig / "fig.html").write_text("<html>fig</html>", encoding="utf-8")
    (ws / "studies" / "demo" / "study.yaml").write_text(
        "schema_version: 4\nname: demo\nquestion: q\n"
        "conditions:\n  baseline:\n    composite: x.y.z\n"
        "embed_visualizations:\n"
        "- {name: fig, url: reports/figures/demo/fig.html}\n"  # RELATIVE (bug form)
        "status: planned\n",
        encoding="utf-8",
    )

    spec = study_spec.load_study_detail_spec(str(ws), "demo")
    embeds = spec.get("embed_visualizations") or []
    urls = [e.get("url") for e in embeds if isinstance(e, dict)]

    assert urls, "expected at least one embed"
    assert all(isinstance(u, str) and u.startswith("/") for u in urls), urls
    assert urls.count("/reports/figures/demo/fig.html") == 1, urls
    assert len(urls) == 1, f"declared + auto twin should dedupe to one: {urls}"
