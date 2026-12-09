"""Tests for the plugins-registry doc generator (vivarium_workbench.gen_plugins_registry).

The "Known plugins" table in ``docs/plugins-registry.md`` is generated from the
curated plugin catalog (``viva_superpowers.catalog.load_plugins()``) rather than
hand-maintained, so adding/removing a plugin is one edit in the catalog repo.

``test_committed_doc_is_fresh`` is the CI freshness gate (mirrors
``test_generate_ts_is_current``): if the catalog changed without regenerating
the doc, it fails with the regenerate command.
"""
from __future__ import annotations

import pytest

from vivarium_workbench import gen_plugins_registry as gpr


_SAMPLE = [
    {
        "name": "knowledge-layer",
        "display_name": "Knowledge Layer",
        "description": "MIRA knowledge store.",
        "repo": "https://github.com/vivarium-collective/viva-knowledge-layer",
        "adds": ["MIRA knowledge store", "Graph / Spec / Canvas panels"],
        "requires": [],
        "status": "active",
    },
    {
        "name": "parsimony-3d",
        "display_name": "Parsimony 3D Viewer",
        "description": "3D gallery.",
        "repo": "https://github.com/vivarium-collective/viva-parsimony",
        "adds": ["Parsimony 3D gallery rail page"],
        "requires": ["3d_pack"],
        "status": "active",
    },
]


def test_render_table_has_header_and_one_row_per_plugin():
    table = gpr.render_known_plugins_table(_SAMPLE)
    assert "| Plugin | Repo | Adds | Requires | Status |" in table
    # One data row per plugin, slug in backticks.
    assert "| `knowledge-layer` |" in table
    assert "| `parsimony-3d` |" in table
    assert table.count("\n|") >= 4  # header + separator + 2 rows


def test_render_table_links_repo_by_owner_slug():
    table = gpr.render_known_plugins_table(_SAMPLE)
    assert (
        "[vivarium-collective/viva-knowledge-layer]"
        "(https://github.com/vivarium-collective/viva-knowledge-layer)"
    ) in table


def test_render_table_joins_adds_and_shows_requires():
    table = gpr.render_known_plugins_table(_SAMPLE)
    assert "MIRA knowledge store; Graph / Spec / Canvas panels" in table
    # requires capabilities rendered as code; empty requires shows an em dash.
    assert "`3d_pack`" in table
    # the knowledge-layer row (empty requires) carries the em dash
    kl_row = [ln for ln in table.splitlines() if "`knowledge-layer`" in ln][0]
    assert "—" in kl_row


def test_render_table_escapes_pipes():
    rows = [{"name": "x", "repo": "https://github.com/o/r", "adds": ["a | b"],
             "requires": [], "status": "active"}]
    table = gpr.render_known_plugins_table(rows)
    assert "a \\| b" in table


def test_build_doc_replaces_only_marked_block():
    text = (
        "# Title\n\n"
        "intro\n\n"
        "<!-- BEGIN:known-plugins -->\nOLD CONTENT\n<!-- END:known-plugins -->\n\n"
        "trailer\n"
    )
    out = gpr.build_doc(text, _SAMPLE)
    assert "OLD CONTENT" not in out
    assert "intro" in out and "trailer" in out
    assert gpr.GEN_NOTE in out
    assert "| `knowledge-layer` |" in out
    # markers preserved
    assert "<!-- BEGIN:known-plugins -->" in out and "<!-- END:known-plugins -->" in out


def test_build_doc_is_idempotent():
    text = (
        "<!-- BEGIN:known-plugins -->\n\n<!-- END:known-plugins -->\n"
    )
    once = gpr.build_doc(text, _SAMPLE)
    twice = gpr.build_doc(once, _SAMPLE)
    assert once == twice


def test_committed_doc_is_fresh():
    """CI freshness gate: the committed docs/plugins-registry.md 'Known plugins'
    table must match a fresh generation from the live catalog. If this fails,
    run:  python -m vivarium_workbench.gen_plugins_registry
    """
    rc = gpr.generate(check=True)
    assert rc == 0, (
        "docs/plugins-registry.md is stale — regenerate with "
        "`python -m vivarium_workbench.gen_plugins_registry`"
    )


def test_committed_doc_lists_every_catalog_plugin():
    from viva_superpowers.catalog import load_plugins

    text = gpr.DOC_PATH.read_text(encoding="utf-8")
    for p in load_plugins():
        assert f"| `{p['name']}` |" in text
