"""Live "Recent runs" panel in the published read-only dashboard.

The panel is ADDITIVE + FAIL-SOFT: when the bundle is hosted as a claude.ai
artifact that declares the runner's `db`, data-source.js (onRecentRuns) reads the
runner's requests/ collection live and recent-runs.js shows the panel on the
workspace-home (Investigations) view. With no db it never appears.

Covered here:
  - static guards over data-source.js / recent-runs.js / the template (no browser),
  - the pure doc→row mapping + fail-soft behaviour via the node JS suite,
  - publish emits the recentRuns config + capabilities.json ONLY with
    --with-runner-db; a plain publish is unchanged.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import vivarium_workbench
from vivarium_workbench.lib.smoke import scaffold_workspace

ROOT = Path(vivarium_workbench.__file__).resolve().parent.parent
STATIC = Path(vivarium_workbench.__file__).parent / "static"
TEMPLATES = Path(vivarium_workbench.__file__).parent / "templates"


def _static(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# Static guards (no browser)
# --------------------------------------------------------------------------- #

def test_data_source_recent_runs_seam_is_fail_soft():
    ds = _static("data-source.js")
    # the pure mapper + the public reader seam exist
    assert "function recentRunRow(" in ds
    assert "recentRunRow: recentRunRow" in ds
    assert "onRecentRuns:" in ds
    assert "loadRecentRuns()" in ds
    # gated on the publish-injected config (plain bundle never enables it)
    assert "cfg().recentRuns" in ds
    # the artifact-db handle is resolved the way the runner page does, fail-soft
    assert 'c.use("db")' in ds
    anchor = ds.index("async function _artifactDb(")
    body = ds[anchor:anchor + 400]
    assert "return null" in body  # no claude / use() throws → null, never throws


def test_recent_runs_module_is_gated_and_read_only():
    js = _static("recent-runs.js")
    # self-disables when the seam / config is absent
    assert "recentRunsConfig()" in js
    assert 'getElementById("recent-runs-panel")' in js
    assert "DS.onRecentRuns(render)" in js
    # READ-ONLY: it must never write a request (no .set/.update/.delete on a doc)
    for forbidden in (".set(", ".update(", ".delete(", ".doc("):
        assert forbidden not in js, f"recent-runs.js must be read-only, found {forbidden}"


def test_home_template_mounts_the_panel_and_loads_the_module():
    tpl = (TEMPLATES / "index.html.j2").read_text(encoding="utf-8")
    assert 'id="recent-runs-panel"' in tpl
    assert 'id="recent-runs-body"' in tpl
    assert "assets/recent-runs.js" in tpl
    # mounted inside the workspace-home (Investigations) view
    i_page = tpl.index('id="page-investigations"')
    i_panel = tpl.index('id="recent-runs-panel"')
    i_tabs = tpl.index('id="iset-toolbar"')
    assert i_page < i_panel < i_tabs


def test_recent_runs_chip_styles_present():
    css = _static("style.css")
    for cls in (".rr-chip.rr-queued", ".rr-chip.rr-running", ".rr-chip.rr-done", ".rr-chip.rr-failed"):
        assert cls in css
    assert ':root[data-theme="dark"] .rr-chip.rr-done' in css


# --------------------------------------------------------------------------- #
# Pure logic + fail-soft behaviour (node JS suite)
# --------------------------------------------------------------------------- #

def test_recent_runs_data_source_node_logic():
    node = shutil.which("node")
    if not node:  # pragma: no cover - CI always has node for the JS suite
        import pytest
        pytest.skip("node not available")
    subprocess.run([node, str(ROOT / "tests/js/test_recent_runs.js")], check=True)


# --------------------------------------------------------------------------- #
# Publish side: config + db declaration only with --with-runner-db
# --------------------------------------------------------------------------- #

def _home_config(out: Path) -> str:
    html = (out / "index.html").read_text(encoding="utf-8")
    marker = "window.__DASH_CONFIG__ = { mode: \"snapshot\""
    i = html.index(marker)
    return html[i:i + 600]


def test_plain_publish_has_no_recent_runs_wiring(tmp_path: Path):
    from vivarium_workbench.publish import build_bundle

    ws = scaffold_workspace(tmp_path, name="rr-plain")
    out = tmp_path / "bundle"
    build_bundle(ws, out)

    assert not (out / "capabilities.json").exists(), "plain publish must not ship a db declaration"
    assert "recentRuns" not in _home_config(out), "plain publish must not inject recentRuns config"


def test_with_runner_db_publish_emits_config_and_declaration(tmp_path: Path):
    from vivarium_workbench.publish import build_bundle

    ws = scaffold_workspace(tmp_path, name="rr-db")
    out = tmp_path / "bundle"
    build_bundle(ws, out, with_runner_db=True)

    # recentRuns config injected into the home page snapshot config
    cfg = _home_config(out)
    assert '"recentRuns"' in cfg or "recentRuns" in cfg
    assert '"collection"' in cfg and "requests" in cfg

    # the artifact-db declaration is shipped at the bundle root
    caps_path = out / "capabilities.json"
    assert caps_path.is_file(), "capabilities.json must be shipped for the hosted artifact's db"
    caps = json.loads(caps_path.read_text(encoding="utf-8"))
    rules = {r["path"]: r for r in caps["db"]["rules"]}
    # the dashboard reads requests/ (view); same rules the runner page ships so a shared db works
    assert rules["requests"]["read"] == "view"


def test_with_runner_db_cli_flag_wired(tmp_path: Path):
    """The --with-runner-db flag reaches build_bundle via the publish CLI."""
    from vivarium_workbench import publish as pub

    ws = scaffold_workspace(tmp_path, name="rr-cli")
    out = tmp_path / "bundle"
    rc = pub.main(["--workspace", str(ws), "--out", str(out), "--with-runner-db"])
    assert rc in (None, 0)
    assert (out / "capabilities.json").is_file()
    assert "recentRuns" in _home_config(out)
