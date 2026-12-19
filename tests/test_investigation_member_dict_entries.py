"""The Investigate view must tolerate dict-form member entries.

An investigation's ``studies:`` list may carry dict entries (a membership
descriptor like ``{study: <slug>, visibility: archived, ...}``) alongside bare
slug strings. The shared helper ``investigation_member_slugs`` returns entries
*un-normalized* (by contract), so every reader that resolves a member to a
study directory must normalize via ``member_slug`` first — otherwise the dict
reaches ``WorkspacePaths.study_dir`` → ``plain_name`` and raises a 400, which
500s ``/api/investigation-summaries`` and 400s ``/api/investigation/<slug>``,
collapsing the whole Investigate page.

Covers the two view-critical builders:
- ``investigation_status.build_iset_summary`` (the summaries list)
- ``report_views.build_iset_detail`` (the detail payload)
"""

from __future__ import annotations

from pathlib import Path

import yaml

from vivarium_workbench.lib import investigation_graph_views, report_views
from vivarium_workbench.lib.investigation_status import build_iset_summary


def _never_has_runs(*_a, **_k) -> bool:
    return False


def _make_ws(tmp_path: Path) -> Path:
    """A workspace with two real studies and an investigation whose member
    list mixes a bare slug with dict-form entries (the membership schema)."""
    ws = tmp_path
    (ws / "workspace.yaml").write_text("name: t\n", encoding="utf-8")
    for slug in ("alpha", "gamma-deadend"):
        d = ws / "studies" / slug
        d.mkdir(parents=True)
        (d / "study.yaml").write_text(
            f"schema_version: 4\nname: {slug}\nbaseline:\n"
            "  - name: b\n    process: process-bigraph.composite.Composite\n",
            encoding="utf-8",
        )
    inv = ws / "investigations" / "membrane-transport"
    inv.mkdir(parents=True)
    (inv / "investigation.yaml").write_text(
        yaml.safe_dump({
            "name": "membrane-transport",
            "title": "Membrane Transport",
            "studies": [
                "alpha",
                {"study": "gamma-deadend", "visibility": "archived",
                 "archive_reason": "dead end"},
            ],
        }),
        encoding="utf-8",
    )
    return ws


def test_build_iset_summary_tolerates_dict_study_entries(tmp_path):
    ws = _make_ws(tmp_path)
    out = build_iset_summary(ws, study_has_runs=_never_has_runs)
    inv = next(i for i in out if i.get("name") == "membrane-transport")
    assert "error" not in inv
    # Both members are counted, with the dict entry normalized to its slug.
    assert inv["studies"] == ["alpha", "gamma-deadend"]
    assert inv["n_studies"] == 2


def test_build_iset_detail_tolerates_dict_study_entries(tmp_path):
    ws = _make_ws(tmp_path)
    out = report_views.build_iset_detail(ws, "membrane-transport")
    assert out is not None
    names = [s["name"] for s in out["studies"]]
    assert names == ["alpha", "gamma-deadend"]
    # Resolved (not "missing") — the dict entry's slug reached the resolver.
    assert all(s.get("status") != "missing" for s in out["studies"])


def test_build_investigation_graph_tolerates_dict_study_entries(tmp_path):
    ws = _make_ws(tmp_path)
    out, status = investigation_graph_views.build_investigation_graph(
        ws, "membrane-transport")
    assert status == 200
    assert "error" not in out
    # Both members reach the graph, the dict entry normalized to its slug.
    node_slugs = {n.get("slug") or n.get("name") for n in out.get("studies", [])}
    assert {"alpha", "gamma-deadend"} <= node_slugs
