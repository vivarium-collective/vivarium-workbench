"""The Study-view Section registry — ONE source of truth for the sections a study is
shown in, across every surface: the workbench SPA tabs, the published read-only
bundle, the Claude-artifact browsers, and the MCP connector tools.

Before this, each surface hand-wrote its own tab taxonomy and they drifted — the SPA
pillar is ``audit``, the connector serves it as ``study_audit``, a published browser
labelled it "Tests". A section is declared ONCE here with:

- ``id``        — stable identifier
- ``label``     — the canonical display name (``Tests``/``Figures`` win over the SPA's
                  insider ``Audit``/``Visualizations``; ``legacy_label`` records the old one)
- ``spa_kind``  — the live SPA pillar ``data-kind`` that renders it (the link to
                  ``templates/study-detail.html``)
- ``mcp_tool``  — the connector tool that serves its data (``also_tool`` = a secondary)
- ``actions``   — verbs that live *inside* a section, not as peer tabs (rerun, compare)

so a consumer derives its view from this list instead of re-deriving a parallel one.
The drift guards in ``tests/test_study_sections.py`` keep every ``spa_kind`` honest
against the live SPA and every ``mcp_tool`` honest against the connector.
"""
from __future__ import annotations

from typing import Any

STUDY_SECTIONS: list[dict[str, Any]] = [
    {
        "id": "overview",
        "label": "Overview",
        "spa_kind": "overview",
        "mcp_tool": "study_detail",
        "summary": "The question, hypothesis, phase, and the run-derived verdict + key metrics.",
    },
    {
        "id": "model",
        "label": "Model",
        "spa_kind": "compose",
        "mcp_tool": "study_detail",
        "also_tool": "component_card",
        "summary": "The baseline composite and its parameters; each process's ports/config as JSON Schema.",
    },
    {
        "id": "figures",
        "label": "Figures",
        "legacy_label": "Visualizations",
        "spa_kind": "visualize",
        "mcp_tool": "study_figures",
        "summary": "The study's charts and figures (title, caption, interpretation).",
    },
    {
        "id": "tests",
        "label": "Tests",
        "legacy_label": "Audit",
        "spa_kind": "audit",
        "mcp_tool": "study_audit",
        "also_tool": "study_detail",
        "summary": "Graded acceptance tests + the assurance layer (rigor, L0-L5 reproducibility, test-sufficiency).",
    },
    {
        "id": "simulations",
        "label": "Simulations",
        "spa_kind": "simulate",
        "mcp_tool": "study_results",
        "actions": ["rerun", "compare"],
        "summary": "The study's runs and their observable series; rerun + compare are actions, not sections.",
    },
    {
        "id": "conclusions",
        "label": "Conclusions",
        "spa_kind": "conclusions",
        "mcp_tool": "study_detail",
        "summary": "The authored conclusions prose and per-conclusion verdicts.",
    },
]


def study_sections() -> list[dict[str, Any]]:
    """The canonical Study-view section list (a fresh copy, safe to mutate)."""
    return [dict(section) for section in STUDY_SECTIONS]


def spa_kinds() -> list[str]:
    """The SPA pillar ``data-kind``s the registry maps to, in display order."""
    return [section["spa_kind"] for section in STUDY_SECTIONS]


def section_labels() -> dict[str, str]:
    """``{spa_kind: canonical_label}`` — what the SPA renders each pillar's label FROM.

    The study-detail template injects this into the pillar buttons so the tab text is
    *derived* from the registry (rename a label here, the UI follows) instead of being
    a hand-kept parallel copy."""
    return {section["spa_kind"]: section["label"] for section in STUDY_SECTIONS}
