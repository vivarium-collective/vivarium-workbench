"""Task 7: the core Explore/Visualizations tab is gone — its views are viewers-bridge panels."""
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


def test_viewers_bridge_is_the_replacement_surface_when_enabled():
    """Explore's views now come from the opt-in viewers-bridge, rendered as one flat rail row
    per contributed viewer (``viewer_rows``). Enable it via the env allowlist."""
    from vivarium_workbench.plugins import load_plugins

    app = FastAPI()
    load_plugins(app, None, env={"VIVARIUM_WORKBENCH_PLUGINS": "viewers-bridge"})
    manifest = TestClient(app).get("/api/plugins/manifest").json()
    bridge = [p for p in manifest if p["name"] == "viewers-bridge"]
    assert bridge, manifest
    assert bridge[0].get("viewer_rows") is True, bridge[0]
