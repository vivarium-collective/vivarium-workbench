"""The Investigate view must tolerate dict-form member entries.

An investigation's ``studies:`` list may carry dict entries (a membership
descriptor like ``{study: <slug>, visibility: active|archived, ...}``) alongside
bare slug strings. The shared helper ``investigation_member_slugs`` returns
entries *un-normalized* (by contract), so every reader that resolves a member to
a study directory must normalize first — otherwise the dict reaches
``WorkspacePaths.study_dir`` → ``plain_name`` and raises a 400, which 500s
``/api/investigation-summaries`` and 400s ``/api/investigation/<slug>``,
collapsing the whole Investigate page.

The view builders normalize via ``membership_visibility.visible_member_slugs``,
which is also the single source of truth for the per-investigation archive
filter: a dict entry with ``visibility: archived`` is hidden from the active
listings and graph by default (``include_archived=False``), while active bare
strings and active dict entries are shown. These tests pin both halves at once:

- a bare slug and an *active* dict entry both resolve and appear (normalization);
- an *archived* dict entry is dropped by default (archive filter);

across the three view-critical builders:
- ``investigation_status.build_iset_summary`` (the summaries list, always
  active-only)
- ``report_views.build_iset_detail`` (the detail payload)
- ``investigation_graph_views.build_investigation_graph`` (the graph)
"""

from __future__ import annotations

from pathlib import Path

import yaml

from vivarium_workbench.lib import investigation_graph_views, report_views
from vivarium_workbench.lib.investigation_status import build_iset_summary


def _never_has_runs(*_a, **_k) -> bool:
    return False


def _make_ws(tmp_path: Path) -> Path:
    """A workspace with three real studies and an investigation whose member
    list mixes a bare slug, an active dict entry, and an archived dict entry
    (the membership-visibility schema)."""
    ws = tmp_path
    (ws / "workspace.yaml").write_text("name: t\n", encoding="utf-8")
    for slug in ("alpha", "beta", "gamma-deadend"):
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
                {"study": "beta", "visibility": "active"},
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
    # Bare slug + active dict entry are counted (dict normalized to its slug);
    # the archived dict entry is dropped — the summary is always active-only.
    assert inv["studies"] == ["alpha", "beta"]
    assert inv["n_studies"] == 2


def test_build_iset_detail_tolerates_dict_study_entries(tmp_path):
    ws = _make_ws(tmp_path)
    out = report_views.build_iset_detail(ws, "membrane-transport")
    assert out is not None
    names = [s["name"] for s in out["studies"]]
    # Archived hidden by default; the active dict entry resolved (not "missing"),
    # so its slug reached the resolver.
    assert names == ["alpha", "beta"]
    assert all(s.get("status") != "missing" for s in out["studies"])


def test_build_iset_detail_include_archived_reveals_archived(tmp_path):
    ws = _make_ws(tmp_path)
    out = report_views.build_iset_detail(
        ws, "membrane-transport", include_archived=True)
    assert out is not None
    names = [s["name"] for s in out["studies"]]
    # With include_archived the archived dict entry is revealed and resolves,
    # proving the dict reaches the resolver without a 400.
    assert set(names) == {"alpha", "beta", "gamma-deadend"}
    assert all(s.get("status") != "missing" for s in out["studies"])


def test_build_investigation_graph_tolerates_dict_study_entries(tmp_path):
    ws = _make_ws(tmp_path)
    out, status = investigation_graph_views.build_investigation_graph(
        ws, "membrane-transport")
    assert status == 200
    assert "error" not in out
    node_slugs = {n.get("slug") or n.get("name") for n in out.get("studies", [])}
    # Bare slug + active dict entry reach the graph (dict normalized); the
    # archived dict entry is hidden by default.
    assert {"alpha", "beta"} <= node_slugs
    assert "gamma-deadend" not in node_slugs
