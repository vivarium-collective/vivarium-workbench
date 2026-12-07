"""Task 7: the core Explore/Visualizations tab is gone — its views are the standalone,
opt-in viewer plugins (viewers / simularium / saved-visualizations)."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

PKG = Path(__file__).resolve().parent.parent / "vivarium_workbench"
TPL = (PKG / "templates" / "index.html.j2").read_text(encoding="utf-8")
JS = (PKG / "static" / "walkthrough.js").read_text(encoding="utf-8")


def test_no_explore_rail_link_or_page():
    assert 'data-page="visualizations"' not in TPL
    assert 'id="page-visualizations"' not in TPL
    assert 'id="analyses-gallery"' not in TPL


def test_walkthrough_has_no_explore_page_nav():
    # The Explore PAGE loader/card renderer and its nav whitelist entries are gone.
    for sym in ("_loadAnalysesPage", "_renderToolCard", "analyses-gallery"):
        assert sym not in JS, sym
    assert "'visualizations'" not in JS
    # _showExplore is the Investigations browse/workspace surface toggle, not the
    # Explore tab, so it stays (covered by test_investigation_workspace.py).


def test_viewer_plugins_are_the_replacement_surface():
    """Enabling the standalone viewer plugins puts their panels in the manifest — the
    Explore-tab replacement surface. (They are opt-in, so they must be enabled first.)"""
    from vivarium_workbench.plugins import load_plugins

    app = FastAPI()
    load_plugins(app, None, env={
        "VIVARIUM_WORKBENCH_PLUGINS": "viewers,simularium,saved-visualizations"})
    manifest = TestClient(app).get("/api/plugins/manifest").json()
    by_name = {p["name"]: p for p in manifest}
    for name in ("viewers", "simularium", "saved-visualizations"):
        assert name in by_name, manifest
        assert by_name[name].get("panels"), by_name.get(name)
