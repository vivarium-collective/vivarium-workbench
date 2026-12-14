"""Unit tests for the Analyses-tab backend: saved-visualization discovery
and the parsimony viewer-asset resolver.

Tests focus on the pure helpers (_build_saved_visualizations,
_parsimony_viewer_dir) so no live HTTP server is required. Mirrors the
test_ptools_launch.py style.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from vivarium_workbench.lib.saved_visualizations import (
    build_saved_visualizations as _build_saved_visualizations,
    contributed_viewer_bundle_dir as _contributed_viewer_bundle_dir,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def ws_with_saved_viz(tmp_path):
    """A workspace containing one study with a saved 3D pack (+ meta + mesh)
    and a second study with a PTools TSV export.
    """
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: testws\n")

    # Study 1: a saved parsimony 3D pack with sidecar + mesh.
    viz3d = ws / "studies" / "cell-3d" / "viz" / "3d"
    viz3d.mkdir(parents=True)
    (ws / "studies" / "cell-3d" / "study.yaml").write_text("name: cell-3d\n")
    (viz3d / "scene.pack.json").write_text(json.dumps({"placements": [], "ingredients": {}}))
    (viz3d / "scene.meta.json").write_text(json.dumps({
        "ingredients": {
            "ribosome": {"count": 100},
            "polymerase": {"count": 23},
        }
    }))
    (viz3d / "meshes").mkdir()
    (viz3d / "meshes" / "ribosome.lod0.obj").write_text("o ribosome\n")

    # Study 2: PTools TSV export, no 3D pack.
    ptools = ws / "studies" / "metabo" / "ptools"
    ptools.mkdir(parents=True)
    (ws / "studies" / "metabo" / "study.yaml").write_text("name: metabo\n")
    (ptools / "flux__p1.tsv").write_text("gene\tt1\nA\t1.0\n")
    (ptools / "expr__p1.tsv").write_text("gene\tt1\nB\t2.0\n")

    return ws


# ---------------------------------------------------------------------------
# _build_saved_visualizations
# ---------------------------------------------------------------------------

def test_discovers_saved_3d_pack(ws_with_saved_viz):
    data = _build_saved_visualizations(ws_with_saved_viz)
    saved = data["saved"]
    assert len(saved) == 1
    entry = saved[0]
    assert entry["study"] == "cell-3d"
    assert entry["name"] == "scene"
    assert entry["pack_url"] == "/studies/cell-3d/viz/3d/scene.pack.json"
    assert entry["meta_url"] == "/studies/cell-3d/viz/3d/scene.meta.json"
    # n_placed summed from the meta ingredient counts.
    assert entry["n_placed"] == 123
    assert isinstance(entry["created"], int)


def test_empty_workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: empty\n")
    data = _build_saved_visualizations(ws)
    assert data["saved"] == []


def test_pack_without_meta_sidecar(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: t\n")
    viz3d = ws / "studies" / "s" / "viz" / "3d"
    viz3d.mkdir(parents=True)
    (ws / "studies" / "s" / "study.yaml").write_text("name: s\n")
    (viz3d / "x.pack.json").write_text("{}")
    data = _build_saved_visualizations(ws)
    assert len(data["saved"]) == 1
    assert data["saved"][0]["meta_url"] is None
    assert data["saved"][0]["n_placed"] is None


def test_hosted_only_viewer_url_becomes_its_own_entry(tmp_path):
    """A viz_viewer_urls key with no local pack is a pure-hosted 3D view and
    appears as its own saved entry — so a workspace whose only 3D views are
    hosted is not an empty picker.
    """
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text(
        "name: t\n"
        "ui:\n"
        "  viz_viewer_urls:\n"
        "    ecoli-3d: https://cdn.example/ecoli-3d/index.html\n"
    )
    data = _build_saved_visualizations(ws)
    assert len(data["saved"]) == 1
    entry = data["saved"][0]
    assert entry["name"] == "ecoli-3d"
    assert entry["study"] == "ecoli-3d"
    assert entry["viewer_url"] == "https://cdn.example/ecoli-3d/index.html"
    assert entry["hosted"] is True
    assert entry["pack_url"] is None


def test_viewer_url_matching_local_pack_decorates_not_duplicates(tmp_path):
    """A viz_viewer_urls key matching a local pack's name decorates that pack
    (adds viewer_url) rather than creating a second, hosted entry.
    """
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text(
        "name: t\n"
        "ui:\n"
        "  viz_viewer_urls:\n"
        "    scene: https://cdn.example/scene/index.html\n"
    )
    viz3d = ws / "studies" / "s" / "viz" / "3d"
    viz3d.mkdir(parents=True)
    (ws / "studies" / "s" / "study.yaml").write_text("name: s\n")
    (viz3d / "scene.pack.json").write_text("{}")
    data = _build_saved_visualizations(ws)
    assert len(data["saved"]) == 1  # decorated, not duplicated
    entry = data["saved"][0]
    assert entry["pack_url"] == "/studies/s/viz/3d/scene.pack.json"
    assert entry["viewer_url"] == "https://cdn.example/scene/index.html"
    assert "hosted" not in entry


# ---------------------------------------------------------------------------
# contributed_viewer_bundle_dir (generic — no package-specific knowledge)
# ---------------------------------------------------------------------------

def test_contributed_viewer_bundle_dir_is_dir_or_none():
    """Never raises; returns a real bundle dir (``<package>/<subdir>/``) or None
    when the package is absent / ships no such dir. A bogus package → None; a
    bogus module name → None."""
    assert _contributed_viewer_bundle_dir("no_such_package_xyz") is None
    assert _contributed_viewer_bundle_dir("../etc") is None  # rejected name
    d = _contributed_viewer_bundle_dir("viva_parsimony")  # may or may not be installed
    if d is not None:
        assert d.is_dir()
        assert (d / "viewer.js").is_file()
