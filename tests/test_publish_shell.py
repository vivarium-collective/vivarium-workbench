"""Tests for the hub shell build (publish.build_shell / --shell).

The hub shell is the single always-latest frontend for the vivaworkbench.org
hub: the static assets + a workspace-agnostic index.html whose __DASH_CONFIG__
is chosen from the URL (?ws=/?data=/?api=) at runtime. It carries no workspace
data.
"""
from __future__ import annotations

from pathlib import Path

from vivarium_workbench import publish


def test_build_shell_emits_index_and_assets(tmp_path: Path):
    out = tmp_path / "hub"
    summary = publish.build_shell(out)

    index = out / "index.html"
    assert index.is_file(), "hub shell must write index.html"
    assert (out / "assets" / "data-source.js").is_file(), "must copy the frontend assets"
    assert summary["shell"] == str(index)

    # No workspace data is shipped with the shell — the data comes from the URL.
    assert not (out / "api").exists()
    assert not (out / "studies").exists()
    assert not (out / "snapshot.json").exists()


def test_shell_config_is_url_driven_not_baked(tmp_path: Path):
    out = tmp_path / "hub"
    publish.build_shell(out)
    html = (out / "index.html").read_text(encoding="utf-8")

    # The hub shell chooses its data source from the URL at runtime …
    assert "URLSearchParams" in html
    assert ".vivaworkbench.org" in html
    assert 'mode: "snapshot"' in html
    assert "apiBase" in html  # the ?api= (local-live) branch is scaffolded

    # … so the plain baked "local-server" config line must NOT be the sole config
    # (that line only appears in the non-hub else-branch, which is not rendered here).
    assert 'window.__DASH_CONFIG__ = { mode: "local-server" };' not in html


def test_non_hub_render_keeps_exact_local_server_line(tmp_path: Path):
    """The per-workspace bundle path depends on _set_snapshot_config finding the
    exact `{ mode: "local-server" };` line to rewrite — the hub_shell template
    branch must not disturb it when hub_shell is False (the default)."""
    html = publish._render_home_html(tmp_path, hub_shell=False)
    assert 'window.__DASH_CONFIG__ = { mode: "local-server" };' in html
    # And the hub-only runtime switch must be absent in the default render.
    assert "URLSearchParams" not in html or ".vivaworkbench.org" not in html
