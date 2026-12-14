"""Tests for vivarium_workbench.publish — narrative export / "publish".

Sub-project #2: narrative export.
See docs/superpowers/plans/2026-06-10-narrative-export-subproject-2.md.
"""
import json
import re
from pathlib import Path

import yaml
import pytest

from vivarium_workbench.lib import _root
from vivarium_workbench.lib.json_serialize import _json_default
from vivarium_workbench.lib.static_serving import STATIC_DIR
from vivarium_workbench.lib.study_spec import load_study_detail_spec
from vivarium_workbench.lib.system_info import build_workspace_home
from vivarium_workbench.lib.investigation_status import (
    build_iset_summary, study_run_slugs,
)
from vivarium_workbench.lib.report_views import build_iset_detail


def _iset_summary(ws):
    """Mirror the retired server._build_iset_summary_for_test shim."""
    run_slugs = study_run_slugs(ws)

    def study_has_runs(slug, spec):
        return slug in run_slugs or bool((spec or {}).get("runs"))

    return build_iset_summary(ws, study_has_runs=study_has_runs)


# ---------------------------------------------------------------------------
# Shared fixture — a minimal workspace with an investigation + two studies.
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_workspace(tmp_path, monkeypatch):
    """Workspace with one investigation and two studies for publish tests."""
    ws = tmp_path / "ws"
    (ws / "workspace.yaml").parent.mkdir(parents=True, exist_ok=True)
    (ws / "workspace.yaml").write_text(yaml.safe_dump({
        "name": "test-ws",
        "description": "A test workspace.",
    }))
    inv = ws / "investigations" / "main-inv"
    inv.mkdir(parents=True)
    (inv / "investigation.yaml").write_text(yaml.safe_dump({
        "name": "main-inv",
        "title": "Main Investigation",
        "studies": ["alpha", "beta"],
        "status": "in_progress",
    }))
    for slug in ("alpha", "beta"):
        sd = ws / "studies" / slug
        sd.mkdir(parents=True)
        (sd / "study.yaml").write_text(yaml.safe_dump({
            "name": slug,
            "schema_version": 3,
            "baseline": [{"name": "core", "composite": f"pkg.{slug}.Core"}],
            "variants": [],
            "objective": f"Objective for {slug}.",
            "status": "draft",
        }))
    _root.set_workspace_root(ws)
    return ws


# ---------------------------------------------------------------------------
# Task 3: build_bundle produces the correct layout + JSON parity
# ---------------------------------------------------------------------------

def test_build_bundle_structure_and_parity(tmp_workspace, tmp_path):
    """build_bundle writes the bundle layout and study JSON matches the API builder."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    summary = publish.build_bundle(tmp_workspace, out)

    # Bundle root files
    assert (out / "index.html").is_file(), "home shell missing"
    assert (out / "config.json").is_file(), "config.json missing"
    assert (out / "assets" / "data-source.js").is_file(), "data-source.js missing"
    assert (out / "api" / "workspace.json").is_file(), "workspace.json missing"

    # At least one study exported
    assert len(summary["studies"]) >= 1
    slug = summary["studies"][0]

    assert (out / "api" / "study" / f"{slug}.json").is_file(), f"study/{slug}.json missing"
    assert (out / "studies" / slug / "index.html").is_file(), f"study shell missing"

    # JSON parity: bundle file == API builder output
    bundle_json = json.loads((out / "api" / "study" / f"{slug}.json").read_text())
    api_json = json.loads(json.dumps(
        load_study_detail_spec(tmp_workspace, slug), default=_json_default))
    assert bundle_json == api_json, "study JSON parity failed"

    # config.json shape
    cfg = json.loads((out / "config.json").read_text())
    assert cfg["mode"] == "snapshot"
    assert "commit" in cfg


def test_build_bundle_investigation_json(tmp_workspace, tmp_path):
    """build_bundle writes api/investigation/<name>.json with the same data as _iset_detail_data."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    iset_file = out / "api" / "investigation" / "main-inv.json"
    assert iset_file.is_file(), "iset JSON missing"
    iset_data = json.loads(iset_file.read_text())
    assert "studies" in iset_data

    expected = json.loads(json.dumps(
        build_iset_detail(tmp_workspace, "main-inv"), default=_json_default))
    assert iset_data == expected, "iset JSON parity failed"


def test_build_bundle_pre_renders_investigation_report(tmp_workspace, tmp_path):
    """build_bundle pre-renders a report per investigation into reports/ so the
    static bundle's ↓ report button can open it with no server. Data + figures
    are inlined; the Model section additionally embeds the real bigraph-loom that
    ships in the SAME bundle (../bigraph-loom/ + ../api/composite-state/), which
    are static sibling files, not a live backend — so there is still no runtime
    fetch and no external URL."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)
    report = out / "reports" / "investigation-main-inv.html"
    assert report.is_file()
    html = report.read_text(encoding="utf-8")
    assert "Main Investigation" in html          # rendered from the real title
    assert "fetch(" not in html                  # no live backend calls
    assert 'src="http' not in html and 'href="http' not in html  # no external URLs
    # the published report embeds the sibling loom bundle (relative static refs)
    assert '"loom_embed"' in html
    # every /api/ reference is the static composite-state snapshot beside it,
    # never a live /api/ endpoint call
    import re
    for m in re.findall(r'[^"\\]{0,24}/api/[^"\\]{0,40}', html):
        assert "composite-state" in m, m


def test_build_bundle_workspace_json(tmp_workspace, tmp_path):
    """build_bundle writes api/workspace.json matching _workspace_home_data."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    ws_file = out / "api" / "workspace.json"
    assert ws_file.is_file()
    ws_data = json.loads(ws_file.read_text())
    expected = json.loads(json.dumps(
        build_workspace_home(tmp_workspace), default=_json_default))
    assert ws_data == expected, "workspace JSON parity failed"


def test_build_bundle_writes_sync_manifest(tmp_workspace, tmp_path):
    """build_bundle writes manifest.json at the bundle ROOT (the 'Run locally'
    handoff), matching lib.provenance_manifest.build_manifest — the same dict
    GET /api/source/manifest returns, so `vwb sync <bundle>/manifest.json` works."""
    from vivarium_workbench import publish
    from vivarium_workbench.lib.provenance_manifest import build_manifest

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    mfile = out / "manifest.json"
    assert mfile.is_file(), "manifest.json missing from bundle root"
    data = json.loads(mfile.read_text())
    # The keys vwb sync consumes (lib/sync_workspace.sync_from_manifest).
    for key in ("repo", "commit", "workspace", "lockfile"):
        assert key in data, f"manifest.json missing {key!r}"
    expected = json.loads(json.dumps(
        build_manifest(tmp_workspace), default=_json_default))
    assert data == expected, "manifest.json parity with build_manifest failed"


def test_build_bundle_summary_keys(tmp_workspace, tmp_path):
    """summary dict has investigations, studies, out keys."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    summary = publish.build_bundle(tmp_workspace, out)
    assert "investigations" in summary
    assert "studies" in summary
    assert "out" in summary
    assert "alpha" in summary["studies"]
    assert "beta" in summary["studies"]
    assert "main-inv" in summary["investigations"]


# ---------------------------------------------------------------------------
# Task 4: every asset URL in every shell resolves to a file in the bundle
# ---------------------------------------------------------------------------

def test_bundle_shell_asset_urls_resolve(tmp_workspace, tmp_path):
    """Every src/href asset URL in every shell (home + per-study) must resolve
    to an existing file in the bundle — no broken relative or root paths."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    shells = [out / "index.html"] + list(out.glob("studies/*/index.html"))
    assert shells, "no shells found"

    for shell in shells:
        html = shell.read_text()
        for m in re.finditer(r'(?:src|href)="(/[^"]+\.(?:js|css))"', html):
            url = m.group(1)
            rel = url.lstrip("/")
            candidate = out / rel
            assert candidate.is_file(), (
                f"{shell.relative_to(out)}: {url!r} does not resolve in bundle "
                f"(expected {candidate})"
            )
        # Snapshot config present in every shell
        assert 'mode: "snapshot"' in html or '"mode":"snapshot"' in html or \
               '"mode": "snapshot"' in html, f"{shell.name}: missing snapshot config"


# ---------------------------------------------------------------------------
# Source provenance: repo/commit/env surfaced in the read-only Source panel
# ---------------------------------------------------------------------------

def test_snapshot_provenance_shape(tmp_workspace, monkeypatch):
    """_snapshot_provenance returns the reproducibility facts, tolerating a
    non-git workspace (repo/commit empty, but generated_at + shape intact)."""
    from vivarium_workbench import publish

    prov = publish._snapshot_provenance(tmp_workspace)
    # Always-present keys, even in a bare (non-git) tmp workspace.
    for k in ("repo_slug", "repo_url", "commit", "commit_url", "branch",
              "lockfile", "generated_at"):
        assert k in prov, f"missing provenance key: {k}"
    assert prov["generated_at"], "build timestamp should always be set"


def test_snapshot_config_injects_provenance():
    """_set_snapshot_config threads a non-empty provenance dict into
    __DASH_CONFIG__, and drops empty fields."""
    from vivarium_workbench.publish import _set_snapshot_config

    html = 'x window.__DASH_CONFIG__ = { mode: "local-server" }; y'
    out = _set_snapshot_config(html, provenance={
        "repo_url": "https://github.com/acme/widget",
        "repo_slug": "acme/widget",
        "commit": "abc1234def",
        "commit_url": "https://github.com/acme/widget/commit/abc1234def",
        "branch": "main",
        "lockfile": "uv.lock@deadbeef",
        "generated_at": "2026-01-02 03:04 UTC",
        "empty_field": "",   # must be dropped
    })
    assert 'mode: "snapshot"' in out
    assert "provenance: {" in out          # injected as a JS object-literal key
    assert "acme/widget" in out
    assert "uv.lock@deadbeef" in out
    assert "empty_field" not in out


def test_snapshot_config_injects_the_compose_api_url_only_when_given():
    """composeApiUrl is what static/rerun-link.js links to; an empty one is left out, so no page offers a link."""
    from vivarium_workbench.publish import _set_snapshot_config

    html = 'x window.__DASH_CONFIG__ = { mode: "local-server" }; y'
    assert 'composeApiUrl: "https://compose.example"' in _set_snapshot_config(
        html, compose_api_url="https://compose.example")
    assert "composeApiUrl" not in _set_snapshot_config(html)


_HOSTILE = '</script><!--"\\  \x00 x'  # what could end the config script, or break its string, or its line


def _config_value(html, name):
    """The value the inlined config gives ``name``, parsed from its JSON text."""
    config = html.split("window.__DASH_CONFIG__ = ", 1)[1]
    start = config.index(f"{name}: ") + len(name) + 2
    return json.JSONDecoder().raw_decode(config, start)[0]


@pytest.mark.parametrize("name,keyword", [
    ("interactiveUrl", "interactive_url"),
    ("basePath", "base_path"),
    ("inputsDownloadBase", "inputs_download_base"),
    ("composeApiUrl", "compose_api_url"),
])
def test_no_config_value_can_end_the_script_it_is_inlined_in(name, keyword):
    """Every value is written into a <script>, so none may hold a `<` (a `</script>` would end the element), and each
    must still read back exactly as given."""
    from vivarium_workbench.publish import _set_snapshot_config

    out = _set_snapshot_config('x window.__DASH_CONFIG__ = { mode: "local-server" }; y', **{keyword: _HOSTILE})
    assert "<" not in out
    assert _config_value(out, name) == _HOSTILE


def test_no_provenance_value_can_end_the_script_it_is_inlined_in():
    """The branch name comes from git, which allows a `<` in one."""
    from vivarium_workbench.publish import _set_snapshot_config

    out = _set_snapshot_config(
        'x window.__DASH_CONFIG__ = { mode: "local-server" }; y', provenance={"branch": _HOSTILE, "commit": "abc"})
    assert "<" not in out
    assert _config_value(out, "provenance") == {"branch": _HOSTILE, "commit": "abc"}


def test_running_the_module_exits_with_the_status_main_returns(tmp_path):
    """`python -m vivarium_workbench.publish` hands main()'s status on, as the console script does: a named backend that
    is not a URL is exit status 2 there, and must not be 0 here."""
    import os
    import subprocess
    import sys

    from vivarium_workbench.lib.backend_config import BACKEND_BASE_ENV

    done = subprocess.run(
        [sys.executable, "-m", "vivarium_workbench.publish", "--workspace", str(tmp_path), "--out", str(tmp_path / "out")],
        env={**os.environ, BACKEND_BASE_ENV: "not a url"}, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 2, done.stderr
    assert "ERROR" in done.stderr


def test_the_cli_gives_the_named_backend_to_the_build(tmp_path, monkeypatch, capsys):
    """The compose-api a Re-run link opens is the backend named for this process (VIVARIUM_WORKBENCH_BACKEND_BASE_URL),
    normalized (no trailing slash); none named gives the build none; a name that is not a URL stops the publish with an
    error and exit status 2, as every entry that reads the named backend does, never a traceback."""
    from vivarium_workbench import publish
    from vivarium_workbench.lib.backend_config import BACKEND_BASE_ENV

    seen = []
    monkeypatch.setattr(publish, "build_bundle", lambda *a, **kw: seen.append(kw) or {})
    out = str(tmp_path / "out")

    monkeypatch.setenv(BACKEND_BASE_ENV, "https://compose.example/")
    publish.main(["--workspace", str(tmp_path), "--out", out])
    monkeypatch.delenv(BACKEND_BASE_ENV)
    publish.main(["--workspace", str(tmp_path), "--out", out])
    assert [kw["compose_api_url"] for kw in seen] == ["https://compose.example", ""]

    monkeypatch.setenv(BACKEND_BASE_ENV, "not a url")
    assert publish.main(["--workspace", str(tmp_path), "--out", out]) == 2
    err = capsys.readouterr().err
    assert "ERROR:" in err and BACKEND_BASE_ENV in err
    assert len(seen) == 2


def test_bundle_home_shell_carries_provenance(tmp_workspace, tmp_path):
    """The published home shell's __DASH_CONFIG__ carries a provenance block so
    the read-only Source panel can show repo/commit/reproduce info."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)
    html = (out / "index.html").read_text(encoding="utf-8")
    # provenance object is injected (generated_at is always present).
    assert "provenance: {" in html, "home shell missing provenance in __DASH_CONFIG__"
    assert "generated_at" in html


# ---------------------------------------------------------------------------
# Read-only viewer (full surface): Task 1 — composite-state + loom dist
# ---------------------------------------------------------------------------

def test_bundle_exports_composite_state_and_loom(tmp_workspace, tmp_path):
    """build_bundle writes api/composite-state/<id>.json for each composite and
    copies bigraph-loom dist to bundle/bigraph-loom/ (when the vendored bundle is built)."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    comps = json.loads((out / "api" / "composites.json").read_text())["composites"]
    if comps:
        cid = comps[0]["id"]
        assert (out / "api" / "composite-state" / f"{cid}.json").is_file(), \
            f"api/composite-state/{cid}.json missing"

    # bigraph-loom dist is optional — skipped when the vendored bundle isn't built
    from vivarium_workbench.loom_assets import asset_dir as _loom_asset_dir
    if _loom_asset_dir().is_dir():
        assert (out / "bigraph-loom" / "index.html").is_file(), \
            "bundle/bigraph-loom/index.html missing"


def test_bundle_survives_nonfinite_composite_state(tmp_workspace, tmp_path, monkeypatch):
    """A composite whose resolved state carries a non-finite float (inf/nan)
    must NOT crash the whole bundle build — strict JSON rejects inf/nan, so the
    composite degrades to has_wiring=False (Explore hidden), exactly like an
    unresolvable composite, while finite composites still export their state."""
    from vivarium_workbench import publish

    monkeypatch.setattr(
        "vivarium_workbench.lib.composite_lookup.composites_data",
        lambda ws: {"composites": [
            {"id": "good", "name": "Good"},
            {"id": "bad", "name": "Bad"},
        ]})

    def _resolve(ws, cid):
        if cid == "bad":
            return {"state": {"rate": float("inf")}}  # non-finite -> strict JSON rejects
        return {"state": {"rate": 1.0}}

    monkeypatch.setattr(
        "vivarium_workbench.lib.composite_resolve.resolve_composite", _resolve)

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)  # must not raise

    by_id = {c["id"]: c for c in
             json.loads((out / "api" / "composites.json").read_text())["composites"]}
    assert by_id["good"]["has_wiring"] is True
    assert by_id["bad"]["has_wiring"] is False
    assert (out / "api" / "composite-state" / "good.json").is_file()
    assert not (out / "api" / "composite-state" / "bad.json").exists()


def test_bundle_uses_committed_composite_state_override(tmp_workspace, tmp_path, monkeypatch):
    """A composite whose generator can't resolve at publish time (e.g. the full
    baseline, which needs the on-disk ParCa cache) still becomes navigable when a
    pre-resolved state JSON is committed under reports/composite-state/<id>.json:
    the committed file is used verbatim and has_wiring=True."""
    from vivarium_workbench import publish

    monkeypatch.setattr(
        "vivarium_workbench.lib.composite_lookup.composites_data",
        lambda ws: {"composites": [
            {"id": "heavy.composite", "name": "Heavy"},
        ]})

    def _resolve(ws, cid):
        raise RuntimeError("needs on-disk cache")  # live resolution fails

    monkeypatch.setattr(
        "vivarium_workbench.lib.composite_resolve.resolve_composite", _resolve)

    committed_dir = tmp_workspace / "reports" / "composite-state"
    committed_dir.mkdir(parents=True, exist_ok=True)
    committed = {"state": {"step": {"_type": "step", "inputs": {}, "outputs": {}}}}
    (committed_dir / "heavy.composite.json").write_text(json.dumps(committed))

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    exported = out / "api" / "composite-state" / "heavy.composite.json"
    assert exported.is_file(), "committed override not exported"
    assert json.loads(exported.read_text()) == committed, "committed override not used verbatim"
    by_id = {c["id"]: c for c in
             json.loads((out / "api" / "composites.json").read_text())["composites"]}
    assert by_id["heavy.composite"]["has_wiring"] is True, "override should mark composite navigable"


# ---------------------------------------------------------------------------
# Task 1 (read-only viewer): export the five read resources
# ---------------------------------------------------------------------------

def test_bundle_exports_full_read_surface(tmp_workspace, tmp_path):
    """build_bundle writes api/{investigation-summaries,catalog,composites,registry}.json
    and api/inputs/<inv>.json per investigation; investigation-summaries parity."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    assert (out / "api" / "investigation-summaries.json").is_file(), "investigation-summaries.json missing"
    assert (out / "api" / "catalog.json").is_file(), "catalog.json missing"
    assert (out / "api" / "composites.json").is_file(), "composites.json missing"
    assert (out / "api" / "registry.json").is_file(), "registry.json missing"

    # inputs per investigation
    isets = json.loads((out / "api" / "investigation-summaries.json").read_text())["investigations"]
    if isets:
        inv = isets[0]["name"]
        assert (out / "api" / "inputs" / f"{inv}.json").is_file(), \
            f"inputs/{inv}.json missing"

    # parity for investigation-summaries
    assert json.loads((out / "api" / "investigation-summaries.json").read_text()) == \
        json.loads(json.dumps(
            {"investigations": _iset_summary(tmp_workspace)},
            default=_json_default,
        )), "investigation-summaries.json parity failed"


def test_bundle_exports_kept_tab_reads(tmp_workspace, tmp_path):
    """build_bundle writes the three new files needed by kept tabs in the viewer:
    api/inputs/_global.json, api/data-sources.json, api/investigations.json."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    # Global inputs — no investigation slug (empty-slug Sources page)
    global_json = out / "api" / "inputs" / "_global.json"
    assert global_json.is_file(), "api/inputs/_global.json missing"
    global_data = json.loads(global_json.read_text())
    assert "global" in global_data, "api/inputs/_global.json missing 'global' key"

    # Repo-wide data sources (workspace.yaml provider hook)
    ds_json = out / "api" / "data-sources.json"
    assert ds_json.is_file(), "api/data-sources.json missing"
    ds_data = json.loads(ds_json.read_text())
    assert "sources" in ds_data, "api/data-sources.json missing 'sources' key"

    # Flat investigations list with DAG (studies left-rail)
    inv_json = out / "api" / "investigations.json"
    assert inv_json.is_file(), "api/investigations.json missing"
    inv_data = json.loads(inv_json.read_text())
    assert "investigations" in inv_data, "api/investigations.json missing 'investigations' key"
    # The workspace has studies alpha + beta; both must appear
    names = {r["name"] for r in inv_data["investigations"]}
    assert "alpha" in names, "api/investigations.json missing study 'alpha'"
    assert "beta" in names, "api/investigations.json missing study 'beta'"


def test_bundle_exports_study_native_gallery(tmp_workspace, tmp_path):
    """build_bundle writes api/study-native-gallery/<slug>.json for every study
    so the snapshot Visualizations tab never 404s _loadNativeGallery(). A study
    with no completed run must still get a file with the empty-state shape
    ({"run_id": null, "panels": {}}) rather than a missing file."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    gallery_dir = out / "api" / "study-native-gallery"
    assert gallery_dir.is_dir(), "api/study-native-gallery/ missing"
    for slug in ("alpha", "beta"):
        f = gallery_dir / f"{slug}.json"
        assert f.is_file(), f"api/study-native-gallery/{slug}.json missing"
        data = json.loads(f.read_text())
        assert "panels" in data and isinstance(data["panels"], dict), \
            f"study-native-gallery/{slug}.json missing dict 'panels'"
        assert "run_id" in data, \
            f"study-native-gallery/{slug}.json missing 'run_id'"


# ---------------------------------------------------------------------------
# Task 3 (read-only viewer): snapshot read-only mode
# ---------------------------------------------------------------------------

def test_snapshot_readonly_css_exists_and_has_key_rules():
    """snapshot-readonly.css must exist as a static asset and contain the
    key hiding rules for authoring controls (js-authoring, write bars).
    Simulations DB + Visualizations tabs are read-only enabled (full-surface plan),
    and the Branch/GitHub TAB is now read-only enabled too — its page shows the
    reproducibility card + the "Run on your computer" sync command — so the rail
    link is no longer hidden (only the live push/PR authoring section is)."""
    css_path = STATIC_DIR / "snapshot-readonly.css"
    assert css_path.is_file(), "snapshot-readonly.css not found in static assets"
    text = css_path.read_text()
    for selector in [
        'body.snapshot',
        '.js-authoring',
        '#ce-begin-study-bar',
        '#investigation-run-unblocked',
    ]:
        assert selector in text, f"snapshot-readonly.css missing selector: {selector!r}"
    # The Branch rail link must NOT be hidden in snapshot anymore — every
    # published workbench should surface the Branch tab (git authoring stays
    # suppressed via the #page-github .github-settings rule, not by hiding the tab).
    assert 'a.menu-link[data-page="github"]' not in text, (
        'snapshot-readonly.css still hides the Branch rail link; published '
        'workbenches must show the Branch tab'
    )
    # The live GitHub authoring section is still suppressed in snapshot.
    assert '#page-github .github-settings' in text


def test_snapshot_css_bundled_in_home_shell(tmp_workspace, tmp_path):
    """build_bundle copies snapshot-readonly.css to assets/ and the
    home shell's href resolves to an existing file in the bundle."""
    from vivarium_workbench import publish
    import re

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    assert (out / "assets" / "snapshot-readonly.css").is_file(), \
        "snapshot-readonly.css not in bundle assets/"

    html = (out / "index.html").read_text()
    assert "snapshot-readonly.css" in html, \
        "index.html does not reference snapshot-readonly.css"

    # Every CSS href must resolve in the bundle
    for m in re.finditer(r'href="(/[^"]+\.css)"', html):
        url = m.group(1)
        rel = url.lstrip("/")
        assert (out / rel).is_file(), \
            f"index.html: {url!r} does not resolve in bundle"


def test_walkthrough_composite_popout_is_snapshot_aware():
    """In snapshot (read-only) mode the composite-state lookup must target the
    STATIC baked file — <base>/api/composite-state/<id>.json via DataSource.apiUrl
    — not the live query form (/api/composite-state?ref=<id>) at the bare origin,
    which 404s on a GitHub Pages project subpath. Live mode keeps the ?ref= query.

    The composite-state URL logic was extracted out of walkthrough.js into
    composite-card.js (`_compositeBuildStateUrl`); the base-path handling moved
    from cfg.basePath/cfg.mode to the `snapshot` body class + DataSource.apiUrl,
    and the old has_wiring pop-out suppression was dropped in the loom refactor.
    This test follows the behavior to its new home rather than the old strings.
    """
    text = (STATIC_DIR / "composite-card.js").read_text()
    # Snapshot branch builds the static .json state path...
    assert "'/api/composite-state/' + encodeURIComponent(id) + '.json'" in text, \
        "composite-state lookup missing snapshot static .json path"
    # ...gated on read-only snapshot mode (the body class), not the live query there.
    assert "classList.contains('snapshot')" in text, \
        "composite-state lookup not gated on snapshot mode"
    # Live mode still uses the ?ref= query form.
    assert "'/api/composite-state?ref=' + encodeURIComponent(id)" in text, \
        "live composite-state lookup missing ?ref= query form"
    # Base path resolves through DataSource.apiUrl (the GitHub Pages subpath).
    assert "DataSource.apiUrl" in text, \
        "composite-state URL not routed through DataSource.apiUrl for base path"


def test_walkthrough_has_snapshot_body_class_and_switchpage_gating():
    """walkthrough.js must set body.snapshot at DOMContentLoaded and gate
    the github/studies tabs in _switchPage.
    Simulations and Visualizations tabs are now read-only enabled (full-surface plan)
    so their _switchPage redirects were removed."""
    text = (STATIC_DIR / "walkthrough.js").read_text()
    assert 'document.body.classList.add("snapshot")' in text, \
        "walkthrough.js missing body.snapshot class init"
    assert '_switchPage' in text
    # _switchPage guard: still redirects github → investigations
    assert '"github"' in text or "'github'" in text
    # The snapshot gating must redirect, not break
    assert 'investigations' in text


# ---------------------------------------------------------------------------
# --base-path: subpath hosting for GitHub Pages project sites
# ---------------------------------------------------------------------------

def test_build_bundle_with_base_path(tmp_workspace, tmp_path):
    """build_bundle(base_path='/v2ecoli/dashboard') prefixes /assets/ and
    /bigraph-loom/ URLs in all shells and injects basePath into __DASH_CONFIG__."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    base = "/v2ecoli/dashboard"
    publish.build_bundle(tmp_workspace, out, base_path=base)

    for shell in [out / "index.html"] + list(out.glob("studies/*/index.html")):
        html = shell.read_text()

        # All JS/CSS asset refs must be prefixed
        assert f'{base}/assets/' in html, \
            f"{shell.name}: missing prefixed /assets/ URL"
        # Bare /assets/ must NOT appear (every one should be prefixed)
        for m in re.finditer(r'(?:src|href)="(/assets/[^"]+)"', html):
            raise AssertionError(
                f"{shell.name}: unprefixed /assets/ URL: {m.group(1)!r}"
            )

        # __DASH_CONFIG__ must carry basePath
        assert f'basePath: "{base}"' in html, \
            f"{shell.name}: __DASH_CONFIG__ missing basePath"
        assert 'mode: "snapshot"' in html, \
            f"{shell.name}: __DASH_CONFIG__ missing mode: snapshot"

    # Home shell specifically: loom iframe src must be prefixed
    home_html = (out / "index.html").read_text()
    assert f'{base}/bigraph-loom/' in home_html, \
        "index.html: bigraph-loom iframe src not prefixed with base path"


def test_build_bundle_base_path_normalization(tmp_workspace, tmp_path):
    """base_path is normalized: trailing slash stripped, leading slash added."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    # Trailing slash should be stripped; no leading slash should be added
    publish.build_bundle(tmp_workspace, out, base_path="v2ecoli/dashboard/")

    home_html = (out / "index.html").read_text()
    # Canonical form: leading slash, no trailing slash
    assert 'basePath: "/v2ecoli/dashboard"' in home_html, \
        "base_path normalization failed"
    assert "/v2ecoli/dashboard/assets/" in home_html, \
        "assets not prefixed after normalization"


def test_build_bundle_default_base_path_unchanged(tmp_workspace, tmp_path):
    """Default base_path='' leaves root-absolute URLs untouched."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    home_html = (out / "index.html").read_text()

    # basePath must NOT be injected into __DASH_CONFIG__ by default. Match the
    # injected KEY literal (`basePath: "…"`, publish._snapshot_config), not the
    # bare word — the template legitimately READS `__DASH_CONFIG__.basePath` to
    # derive window.__BASE_PATH__, which must not trip this check.
    assert 'basePath:' not in home_html, \
        "basePath injected into __DASH_CONFIG__ by default (should only appear when set)"

    # Asset URLs must be root-absolute (not double-prefixed or missing)
    assert 'src="/assets/' in home_html or 'href="/assets/' in home_html, \
        "index.html: root-absolute /assets/ URLs missing with empty base_path"


def test_data_source_js_has_base_helper():
    """data-source.js must expose a _base() helper that reads cfg().basePath."""
    text = (STATIC_DIR / "data-source.js").read_text()
    # _base helper exists
    assert '_base()' in text, "data-source.js missing _base() helper invocation"
    assert 'basePath' in text, "data-source.js missing basePath reference"
    # Snapshot URLs must be prefixed with _base()
    assert '_base() + "/api/' in text or '_base() +' in text, \
        "data-source.js snapshot URLs not prefixed with _base()"


def test_walkthrough_js_loom_stateurl_prefixed_with_base_path():
    """walkthrough.js must prefix the loom iframe src and stateUrl with
    __DASH_CONFIG__.basePath in snapshot mode."""
    text = (STATIC_DIR / "walkthrough.js").read_text()
    # basePath is read from __DASH_CONFIG__
    assert '__DASH_CONFIG__' in text and 'basePath' in text, \
        "walkthrough.js missing __DASH_CONFIG__.basePath reference"
    # stateUrl must be prefixed
    assert '_snapshotBase' in text or 'basePath' in text, \
        "walkthrough.js missing base-path prefix for loom stateUrl"


# ---------------------------------------------------------------------------
# Task 5: golden on a real workspace (v2e-invest), skipif absent
# ---------------------------------------------------------------------------

_V2E_INVEST = Path("/Users/eranagmon/code/v2e-invest")


@pytest.mark.skipif(not _V2E_INVEST.is_dir(), reason="v2e-invest not present")
def test_golden_v2e_invest(tmp_path):
    """Export the real v2e-invest workspace; assert real content + JSON parity +
    asset resolution + commit sha.  v2e-invest must stay UNTOUCHED."""
    from vivarium_workbench import publish

    # Confirm read-only: record the workspace git status BEFORE
    import subprocess
    pre = subprocess.run(
        ["git", "-C", str(_V2E_INVEST), "status", "--porcelain"],
        capture_output=True, text=True,
    )
    pre_dirty = pre.stdout.strip()

    out = tmp_path / "bundle"
    summary = publish.build_bundle(_V2E_INVEST, out)

    # Confirm v2e-invest is still clean
    post = subprocess.run(
        ["git", "-C", str(_V2E_INVEST), "status", "--porcelain"],
        capture_output=True, text=True,
    )
    assert post.stdout.strip() == pre_dirty, "v2e-invest was modified!"

    # At least one investigation + one study exported
    assert len(summary["investigations"]) >= 1, "no investigations exported"
    assert len(summary["studies"]) >= 1, "no studies exported"

    # JSON parity for the first study
    slug = summary["studies"][0]
    bundle_json = json.loads((out / "api" / "study" / f"{slug}.json").read_text())

    api_json = json.loads(json.dumps(
        load_study_detail_spec(_V2E_INVEST, slug), default=_json_default))

    assert bundle_json == api_json, "JSON parity failed for real study"

    # All shell asset URLs resolve
    shells = [out / "index.html"] + list(out.glob("studies/*/index.html"))
    for shell in shells:
        html = shell.read_text()
        for m in re.finditer(r'(?:src|href)="(/[^"]+\.(?:js|css))"', html):
            url = m.group(1)
            rel = url.lstrip("/")
            assert (out / rel).is_file(), f"{shell.name}: {url!r} missing in bundle"

    # config.json has a real commit sha
    cfg = json.loads((out / "config.json").read_text())
    assert cfg["mode"] == "snapshot"
    commit = cfg.get("commit")
    assert commit and len(commit) >= 7, f"config.commit is not a sha: {commit!r}"

    # Task 4 (read-only viewer): new API resources present + snapshot-readonly.css
    assert (out / "api" / "investigation-summaries.json").is_file(), "investigation-summaries.json missing"
    assert (out / "api" / "catalog.json").is_file(), "catalog.json missing"
    assert (out / "api" / "composites.json").is_file(), "composites.json missing"
    assert (out / "api" / "registry.json").is_file(), "registry.json missing"
    assert (out / "assets" / "snapshot-readonly.css").is_file(), \
        "snapshot-readonly.css not in bundle"

    # inputs/<inv>.json present for each investigation
    isets = json.loads((out / "api" / "investigation-summaries.json").read_text())["investigations"]
    assert len(isets) >= 1, "investigation-summaries.json is empty for v2e-invest"
    for inv in isets:
        inv_name = inv["name"]
        assert (out / "api" / "inputs" / f"{inv_name}.json").is_file(), \
            f"api/inputs/{inv_name}.json missing"

    # investigation-summaries parity
    expected_isets = json.loads(json.dumps(
        {"investigations": _iset_summary(_V2E_INVEST)},
        default=_json_default,
    ))
    assert json.loads((out / "api" / "investigation-summaries.json").read_text()) == expected_isets, \
        "investigation-summaries.json parity failed for v2e-invest"

    # ── Full-surface golden (Tasks 1-5) ─────────────────────────────────────────
    # Simulations DB + Visualizations/Analyses exports
    assert (out / "api" / "simulations.json").is_file(), "api/simulations.json missing"
    sims_data = json.loads((out / "api" / "simulations.json").read_text())
    assert "simulations" in sims_data, "api/simulations.json missing 'simulations' key"

    assert (out / "api" / "visualization-classes.json").is_file(), \
        "api/visualization-classes.json missing"
    viz_data = json.loads((out / "api" / "visualization-classes.json").read_text())
    assert "classes" in viz_data, "api/visualization-classes.json missing 'classes' key"

    # Composite-state dir exists (may be empty if no composites resolvable)
    assert (out / "api" / "composite-state").is_dir(), \
        "api/composite-state/ dir missing"

    # No read-only banner (removed — read-only is shown by the grey avatar dot).
    home_html = (out / "index.html").read_text()
    assert "snapshot-banner" not in home_html, "the read-only snapshot banner should be gone"
    assert "snapshot-repo-label" in home_html, "index.html missing #snapshot-repo-label"

    # Repo switcher hidden by CSS in snapshot mode
    css_text = (out / "assets" / "snapshot-readonly.css").read_text()
    assert "#viv-workspace-switcher" in css_text, \
        "snapshot-readonly.css missing switcher hide rule"
    assert "#snapshot-repo-label" in css_text, \
        "snapshot-readonly.css missing repo-label show rule"


# ---------------------------------------------------------------------------
# Snapshot embed staging — figures referenced by study-detail embed_visualizations
# must be COPIED into the bundle and base-path-prefixed, or the iframes 404.
# ---------------------------------------------------------------------------

def test_stage_embed_visualizations_copies_and_prefixes(tmp_path):
    from vivarium_workbench.publish import _stage_embed_visualizations

    ws = tmp_path / "ws"
    fig = ws / "reports" / "figures" / "my-study"
    fig.mkdir(parents=True)
    (fig / "1-fig+plus.html").write_text("<html>fig</html>")  # literal '+' in name

    out = tmp_path / "bundle"
    out.mkdir()

    spec = {
        "embed_visualizations": [
            {"name": "1-fig+plus", "url": "/reports/figures/my-study/1-fig+plus.html"},
            {"name": "missing", "url": "/reports/figures/my-study/absent.html"},
            {"name": "api", "url": "/api/study/x.json"},
            {"name": "ext", "url": "https://example.com/x.html"},
        ]
    }
    _stage_embed_visualizations(spec, ws, out, "/v2ecoli/dashboard")

    # present file: copied into the bundle at the same rel path + url prefixed
    staged = out / "reports" / "figures" / "my-study" / "1-fig+plus.html"
    assert staged.is_file()
    assert staged.read_text() == "<html>fig</html>"
    assert spec["embed_visualizations"][0]["url"] == \
        "/v2ecoli/dashboard/reports/figures/my-study/1-fig+plus.html"
    # missing source: left as-is (no crash), api/external: untouched
    assert spec["embed_visualizations"][1]["url"] == "/reports/figures/my-study/absent.html"
    assert spec["embed_visualizations"][2]["url"] == "/api/study/x.json"
    assert spec["embed_visualizations"][3]["url"] == "https://example.com/x.html"


def test_stage_embed_visualizations_normalizes_workspace_relative(tmp_path):
    """A workspace-RELATIVE embed url (no leading slash) must be normalized to
    root-absolute so the file is staged AND base-path-prefixed — otherwise it
    falls through the root-absolute guard unstaged and 404s in the bundle."""
    from vivarium_workbench.publish import _stage_embed_visualizations

    ws = tmp_path / "ws"
    fig = ws / "workspace" / "reports" / "figures" / "s"
    fig.mkdir(parents=True)
    (fig / "rel.html").write_text("<html>rel</html>")

    out = tmp_path / "bundle"
    out.mkdir()

    spec = {"embed_visualizations": [
        {"name": "rel", "url": "workspace/reports/figures/s/rel.html"},  # no leading slash
    ]}
    _stage_embed_visualizations(spec, ws, out, "/viva-tb-multiscale/workbench")

    staged = out / "workspace" / "reports" / "figures" / "s" / "rel.html"
    assert staged.is_file()
    assert staged.read_text() == "<html>rel</html>"
    assert spec["embed_visualizations"][0]["url"] == \
        "/viva-tb-multiscale/workbench/workspace/reports/figures/s/rel.html"


def test_stage_embed_visualizations_no_base_path(tmp_path):
    """With no base path (root hosting), files still copy but URLs stay root-absolute."""
    from vivarium_workbench.publish import _stage_embed_visualizations
    ws = tmp_path / "ws"
    fig = ws / "reports" / "figures" / "s"
    fig.mkdir(parents=True)
    (fig / "f.html").write_text("x")
    out = tmp_path / "b"; out.mkdir()
    spec = {"embed_visualizations": [{"url": "/reports/figures/s/f.html"}]}
    _stage_embed_visualizations(spec, ws, out, "")
    assert (out / "reports" / "figures" / "s" / "f.html").is_file()
    assert spec["embed_visualizations"][0]["url"] == "/reports/figures/s/f.html"


def test_build_bundle_shell_embeds_are_staged_and_prefixed(tmp_workspace, tmp_path):
    """End-to-end: a reports/figures/<study>/ figure must be copied into the
    bundle AND its URL base-path-prefixed in BOTH the study JSON and the
    server-rendered per-study shell (the <iframe src>). Regression for the
    study-detail 'Embedded visualizations' 404 under a hosting base path."""
    from vivarium_workbench import publish

    fig = tmp_workspace / "reports" / "figures" / "alpha"
    fig.mkdir(parents=True)
    (fig / "f1.html").write_text("<html><body>fig one</body></html>")

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out, base_path="/v2ecoli/dashboard")

    # file copied into the bundle at the same workspace-relative path
    assert (out / "reports" / "figures" / "alpha" / "f1.html").is_file()
    # study JSON URL prefixed
    j = json.loads((out / "api" / "study" / "alpha.json").read_text())
    urls = [e["url"] for e in j.get("embed_visualizations", [])]
    assert "/v2ecoli/dashboard/reports/figures/alpha/f1.html" in urls
    # per-study SHELL iframe src prefixed (not root-absolute /reports/...)
    shell = (out / "studies" / "alpha" / "index.html").read_text()
    assert 'src="/v2ecoli/dashboard/reports/figures/alpha/f1.html"' in shell
    assert 'src="/reports/figures/alpha/f1.html"' not in shell


def test_stage_report_cards_copies_and_prefixes(tmp_path):
    """A study's report_card_urls source HTML must be copied into the bundle at
    its workspace-relative path AND its URL base-path-prefixed in place.
    Regression for report-card studies showing no visualizations in the
    published snapshot (the /workspace/... card URLs 404'd — never staged)."""
    from vivarium_workbench import publish

    ws_root = tmp_path / "ws"
    rel = "workspace/investigations/inv/studies/s/viz/report_card/standard.html"
    src = ws_root / rel
    src.parent.mkdir(parents=True)
    src.write_text("<html><body>card</body></html>")

    out = tmp_path / "bundle"
    out.mkdir()
    spec = {"report_card_urls": {
        "standard": {"url": "/" + rel, "verdict": "drift"},
        # non-local / api URLs are skipped, not copied
        "external": {"url": "/api/whatever", "verdict": "ungraded"},
    }}
    publish._stage_report_cards(spec, ws_root, out, base_path="/v2ecoli")

    assert (out / rel).is_file()                      # copied into the bundle
    assert spec["report_card_urls"]["standard"]["url"] == "/v2ecoli/" + rel
    assert spec["report_card_urls"]["external"]["url"] == "/api/whatever"  # untouched


# ---------------------------------------------------------------------------
# Analyses-tab saved-visualizations export (parsimony 3D gallery)
# ---------------------------------------------------------------------------

def _viewer_bundle_available() -> bool:
    # The generic contributed-viewer bundle (viva_parsimony ships viewer/).
    from vivarium_workbench.lib.saved_visualizations import contributed_viewer_bundle_dir
    return contributed_viewer_bundle_dir("viva_parsimony") is not None


@pytest.fixture
def ws_with_saved_pack(tmp_workspace):
    """Add a stub study with a saved 3D pack (+ meta + meshes) to the shared
    workspace, and declare the local viewer bundle (ui.viz_viewer_bundle) so the
    publish bakes it in. The pack's mesh LOD urls are workspace-rooted-relative
    (as the packer writes them)."""
    wy = tmp_workspace / "workspace.yaml"
    cfg = yaml.safe_load(wy.read_text()) if wy.exists() else {}
    cfg.setdefault("ui", {})["viz_viewer_bundle"] = "viva_parsimony"
    wy.write_text(yaml.safe_dump(cfg))
    sd = tmp_workspace / "studies" / "x" / "viz" / "3d"
    sd.mkdir(parents=True)
    # A stub study.yaml (no variants/composite) — exists only to host viz assets.
    (tmp_workspace / "studies" / "x" / "study.yaml").write_text(
        yaml.safe_dump({"name": "x", "description": "3d stub"})
    )
    pack = {
        "format": "parsimony.pack.v1",
        "ingredients": [{
            "id": 0, "name": "thing",
            "shape": {"kind": "mesh", "lods": [
                {"url": "studies/x/viz/3d/meshes/thing.lod0.obj", "voxel_size": 16.0},
                {"url": "studies/x/viz/3d/meshes/thing.lod1.obj", "voxel_size": 8.0},
            ]},
        }],
        "placements": [],
    }
    (sd / "scene.pack.json").write_text(json.dumps(pack))
    (sd / "scene.meta.json").write_text(json.dumps(
        {"ingredients": {"thing": {"display_name": "Thing", "count": 5}}}
    ))
    (sd / "meshes").mkdir()
    (sd / "meshes" / "thing.lod0.obj").write_text("o thing0\n")
    (sd / "meshes" / "thing.lod1.obj").write_text("o thing1\n")
    return tmp_workspace


@pytest.mark.skipif(not _viewer_bundle_available(),
                    reason="viva_parsimony viewer bundle not installed")
def test_build_bundle_exports_saved_visualizations(ws_with_saved_pack, tmp_path):
    """build_bundle with a base path writes the saved-visualizations API JSON,
    bakes the declared contributed-viewer bundle, copies the pack + meta + meshes
    preserving the studies/<name>/viz/3d path, and rewrites the copied pack's
    mesh urls to be base-path-prefixed (so the viewer's resolveMeshUrl, which
    prepends '/', resolves them under the hosting base path)."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(ws_with_saved_pack, out, base_path="/v2ecoli/dashboard/")

    # api/saved-visualizations.json lists the stub study's pack.
    sv = json.loads((out / "api" / "saved-visualizations.json").read_text())
    saved = sv["saved"]
    assert any(e["study"] == "x" for e in saved)
    entry = next(e for e in saved if e["study"] == "x")
    # pack_url/meta_url stay workspace-rooted-absolute; the frontend prefixes base.
    assert entry["pack_url"] == "/studies/x/viz/3d/scene.pack.json"
    assert entry["meta_url"] == "/studies/x/viz/3d/scene.meta.json"
    # the declared viewer bundle package is carried on the entry
    assert entry["viewer_bundle_package"] == "viva_parsimony"

    # Contributed viewer bundle baked in generically (no parsimony-named path).
    assert (out / "contributed-viewer" / "viva_parsimony" / "index.html").is_file()
    assert (out / "contributed-viewer" / "viva_parsimony" / "viewer.js").is_file()

    # Pack + meta + meshes copied preserving the studies/<name>/viz/3d path.
    dst_pack = out / "studies" / "x" / "viz" / "3d" / "scene.pack.json"
    assert dst_pack.is_file()
    assert (out / "studies" / "x" / "viz" / "3d" / "scene.meta.json").is_file()
    assert (out / "studies" / "x" / "viz" / "3d" / "meshes" / "thing.lod0.obj").is_file()

    # Copied pack's mesh urls are base-path-prefixed (no leading slash → the
    # viewer's resolveMeshUrl prepends '/' → /v2ecoli/dashboard/studies/...obj).
    pdata = json.loads(dst_pack.read_text())
    lods = pdata["ingredients"][0]["shape"]["lods"]
    assert lods[0]["url"] == "v2ecoli/dashboard/studies/x/viz/3d/meshes/thing.lod0.obj"
    assert lods[1]["url"] == "v2ecoli/dashboard/studies/x/viz/3d/meshes/thing.lod1.obj"
    assert not lods[0]["url"].startswith("/")


@pytest.mark.skipif(not _viewer_bundle_available(),
                    reason="viva_parsimony viewer bundle not installed")
def test_build_bundle_saved_viz_root_hosting(ws_with_saved_pack, tmp_path):
    """With an empty base path (root hosting) the copied pack's mesh urls stay
    workspace-rooted-relative (resolveMeshUrl → /studies/...obj at the root)."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(ws_with_saved_pack, out, base_path="")

    dst_pack = out / "studies" / "x" / "viz" / "3d" / "scene.pack.json"
    pdata = json.loads(dst_pack.read_text())
    assert pdata["ingredients"][0]["shape"]["lods"][0]["url"] == \
        "studies/x/viz/3d/meshes/thing.lod0.obj"


# ---------------------------------------------------------------------------
# Notebook export — publish hook (follow-up to the notebook_export feature)
# ---------------------------------------------------------------------------

def test_build_bundle_exports_investigation_notebooks(tmp_workspace, tmp_path):
    """build_bundle ships a runnable notebook + .py per investigation and a
    manifest, without mutating the (parity-checked) iset payloads."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    summary = publish.build_bundle(tmp_workspace, out)

    for inv_name in summary["investigations"]:
        ipynb = out / "investigation-notebooks" / f"{inv_name}.ipynb"
        py = out / "investigation-notebooks" / f"{inv_name}.py"
        assert ipynb.is_file(), f"missing {ipynb}"
        assert py.is_file(), f"missing {py}"
        nb = json.loads(ipynb.read_text())
        assert nb["nbformat"] == 4 and nb["cells"]

    # the manifest lists every exported notebook with bundle-relative urls
    manifest = json.loads((out / "api" / "investigation-notebooks.json").read_text())
    by_slug = {n["slug"]: n for n in manifest["notebooks"]}
    assert set(summary["investigations"]) <= set(by_slug)
    for inv_name in summary["investigations"]:
        assert by_slug[inv_name]["ipynb"] == f"investigation-notebooks/{inv_name}.ipynb"
        assert by_slug[inv_name]["py"] == f"investigation-notebooks/{inv_name}.py"

    # the published iset JSON stays byte-parity with the live builder (no mutation)
    iset = json.loads((out / "api" / "investigation" / "main-inv.json").read_text())
    assert "notebook" not in iset


# ---------------------------------------------------------------------------
# Built-in chat is live-server only: the published (snapshot) bundle must hide it
# ---------------------------------------------------------------------------

def test_snapshot_bundle_hides_the_ai_panel_and_its_toggle(tmp_workspace, tmp_path):
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)
    html = (out / "index.html").read_text()
    css = (out / "assets" / "snapshot-readonly.css").read_text()

    # The elements the hide rules target really exist in the shell (so the rules aren't
    # vacuous), the chat is no longer a page, and the chat assets ship with the bundle.
    for needle in ('id="viv-ai-panel"', 'id="viv-ai-toggle"', 'id="viv-ai-card"'):
        assert needle in html, f"shell lost {needle}"
    assert 'id="page-chat"' not in html and 'data-page="chat"' not in html
    for asset in ("chat.css", "chat-core.js", "ai-models.js", "chat.js", "ai-login.js"):
        assert (out / "assets" / asset).is_file(), f"bundle missing assets/{asset}"
    for sel in ("body.snapshot #viv-ai-toggle", "body.snapshot #viv-ai-panel"):
        assert sel in css, f"snapshot-readonly.css missing {sel!r}"
    # chat.css must load BEFORE snapshot-readonly.css so the hide rules win.
    assert html.index("chat.css") < html.index("snapshot-readonly.css")


def test_chat_is_not_a_routable_page_in_walkthrough():
    js = (STATIC_DIR / "walkthrough.js").read_text()
    pairs = re.findall(r"\?\s*\[([^\]]*)\]\s*:\s*\[([^\]]*)\];", js)
    assert len(pairs) == 2, "focus-mode + hash-route validPages arrays changed shape"
    for snapshot_pages, live_pages in pairs:
        assert "'chat'" not in snapshot_pages and "'chat'" not in live_pages
    assert "_loadChat" not in js


# ---------------------------------------------------------------------------
# Regression + hardening: per-study shells must render, and a shell that
# CANNOT render must fail the whole publish (not silently 404 in the snapshot).
# ---------------------------------------------------------------------------

def test_study_shell_renders_with_string_outcome(tmp_path):
    """A behavior test whose latest outcome is a plain string (not a dict) must
    not break the per-study shell. Regression: study-detail.html did
    `_out.items()` on a str → UndefinedError → shell silently skipped → 404.
    """
    from vivarium_workbench import publish
    from vivarium_workbench.lib import _root

    ws = tmp_path / "ws"
    (ws / "studies" / "gamma").mkdir(parents=True)
    (ws / "workspace.yaml").write_text(yaml.safe_dump({"name": "t", "description": "d"}))
    (ws / "studies" / "gamma" / "study.yaml").write_text(yaml.safe_dump({
        "name": "gamma",
        "schema_version": 3,
        "baseline": [{"name": "core", "composite": "pkg.gamma.Core"}],
        "variants": [],
        "objective": "Objective.",
        "status": "draft",
        "behavior_tests": [{"name": "bt_str", "description": "a test"}],
        # latest_outcomes derives from the last run's outcomes; a STRING value
        # for the behavior test is the bug trigger.
        "runs": [{"name": "r1", "outcomes": {"bt_str": "converged cleanly"}}],
    }))
    _root.set_workspace_root(ws)

    out = tmp_path / "bundle"
    publish.build_bundle(ws, out)
    shell = out / "studies" / "gamma" / "index.html"
    assert shell.is_file(), "per-study shell missing (string-outcome regression)"
    assert "converged cleanly" in shell.read_text(encoding="utf-8")


def test_build_bundle_degrades_when_a_shell_cannot_render(
        tmp_workspace, tmp_path, monkeypatch):
    """If a per-study shell fails to render, build_bundle must NOT abort the whole
    publish. The failed study gets a self-contained fallback placeholder shell (so
    the snapshot never 404s on it) and the rest of the dashboard ships intact.
    """
    from vivarium_workbench import publish
    from vivarium_workbench.lib import study_page

    real = study_page.render_study_detail_html

    def boom(ws_root, name, spec, **kw):
        if name == "alpha":
            raise ValueError("synthetic render failure")
        return real(ws_root, name, spec, **kw)

    monkeypatch.setattr(study_page, "render_study_detail_html", boom)

    out = tmp_path / "bundle"
    # The build succeeds despite the failed study ...
    publish.build_bundle(tmp_workspace, out)
    # ... and the failed study still has a shell (a visible placeholder, not a 404).
    shell = out / "studies" / "alpha" / "index.html"
    assert shell.is_file(), "a fallback shell must exist so the SPA does not 404"
    html = shell.read_text(encoding="utf-8")
    assert "could not be rendered" in html and "alpha" in html


def test_study_shell_renders_launch_card_for_module_embed(tmp_path):
    """An embed marked `mode: launch` (a deeper Explore module like the Corpus
    Explorer) renders as a full-size launch card, NOT a cramped inline iframe."""
    from vivarium_workbench import publish
    from vivarium_workbench.lib import _root

    ws = tmp_path / "ws"
    (ws / "studies" / "delta").mkdir(parents=True)
    (ws / "workspace.yaml").write_text(yaml.safe_dump({"name": "t", "description": "d"}))
    (ws / "studies" / "delta" / "study.yaml").write_text(yaml.safe_dump({
        "name": "delta", "schema_version": 3,
        "baseline": [{"name": "core", "composite": "pkg.delta.Core"}],
        "variants": [], "objective": "o", "status": "draft",
        "embed_visualizations": [
            {"name": "Corpus Explorer", "url": "https://example.com/explorer.html",
             "mode": "launch", "description": "deep interactive module"},
        ],
    }))
    _root.set_workspace_root(ws)

    out = tmp_path / "bundle"
    publish.build_bundle(ws, out)
    shell = (out / "studies" / "delta" / "index.html").read_text(encoding="utf-8")
    assert "explore-module-launch" in shell, "module embed should render a launch card"
    # ...and not an iframe pointing at the module URL.
    assert '<iframe src="https://example.com/explorer.html"' not in shell


def test_render_home_inlines_workspace_avatar(tmp_path):
    """publish's index render inlines a workspace-relative `avatar:` as a data URI
    (so the rail profile picture survives in the static bundle) and links the name."""
    from vivarium_workbench import publish
    ws = tmp_path / "ws"
    (ws / "workspace").mkdir(parents=True)
    (ws / "workspace" / "icon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><rect width="8" height="8"/></svg>')
    (ws / "workspace.yaml").write_text(
        "schema_version: 2\nname: demo\navatar: workspace/icon.svg\nhomepage: https://example.org/demo\n")
    html = publish._render_home_html(ws)
    assert "data:image/svg" in html, "workspace avatar should be inlined as a data URI"
    assert "viv-ws-avatar-img" in html, "avatar <img> should render when an avatar is set"
    assert "https://example.org/demo" in html, "workspace name should link to its homepage"


def test_build_bundle_bakes_argument_overlay(tmp_workspace, tmp_path):
    """build_bundle writes api/argument-overlay/<inv>.json so the published
    read-only bundle's Narrative/Claims/Plan/Decisions tabs resolve in snapshot
    mode (data-source.loadArgumentOverlay -> /api/argument-overlay/<slug>.json)."""
    from vivarium_workbench import publish
    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)
    f = out / "api" / "argument-overlay" / "main-inv.json"
    assert f.is_file(), "argument-overlay/main-inv.json not baked"
    body = json.loads(f.read_text())
    # the stable shape the frontend reads (content depends on the derivation layer)
    assert {"investigation", "claims", "edges", "narrative", "gaps", "gates",
            "decisions", "available"} <= set(body)


def test_build_bundle_stages_native_gallery_only_figures(
    tmp_workspace, tmp_path, monkeypatch
):
    """Regression: an investigation whose figures come ONLY from the native
    gallery (committed viz/*.html, run viz.json HTML) must still get its figures
    STAGED in the published bundle — as the extracted browsable gallery, so the
    card's `↓ figures` / "Open in browser" works offline.

    `build_figures_zip` pulls from more sources than `build_investigation_figures`
    (which sees only declared study.visualizations[] image files). Gating the
    staging on the declared view (n_composites / files) wrongly skipped
    investigations like eukaryogenesis / multicellularity, whose figures are all
    native-gallery HTML. The real gate is `if blob`.

    De-dup (vs. the old behavior): the pre-built figures.zip is NOT also stored
    in the bundle — the figure files are staged once (extracted gallery) plus a
    files.json manifest, and the snapshot download is rebuilt client-side.
    """
    import io
    import json
    import zipfile

    from vivarium_workbench import publish
    from vivarium_workbench.lib import investigation_figures as figs

    # A REAL gallery zip (index.html + one figure file): the publish extracts it.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("index.html", "<html>gallery</html>")
        z.writestr("fig-1/panel.png", b"\x89PNG\r\n\x1a\n native-gallery")
    gallery_zip = buf.getvalue()

    # The declared-only collector sees nothing (no declared image files, no
    # composite-level figures) — exactly the native-gallery-only case.
    monkeypatch.setattr(
        figs, "build_investigation_figures",
        lambda ws, inv: {"files": [], "n_composites": 0},
    )
    # But the zip builder produces a real archive from the native gallery.
    monkeypatch.setattr(figs, "build_figures_zip", lambda ws, inv: gallery_zip)

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)

    fig_dir = out / "figures" / "main-inv"
    assert (fig_dir / "index.html").is_file(), "gallery index.html must be staged"
    assert (fig_dir / "fig-1" / "panel.png").is_file(), "figure files must be extracted"
    assert not (fig_dir / "figures.zip").exists(), (
        "the pre-built figures.zip must NOT be duplicated in the bundle "
        "(de-dup: the download is rebuilt client-side from files.json)"
    )
    manifest = json.loads((fig_dir / "files.json").read_text())
    assert "fig-1/panel.png" in manifest
    assert "index.html" not in manifest


def test_build_bundle_bakes_needs_attention(tmp_workspace, tmp_path):
    """build_bundle writes api/needs-attention/<inv>.json so the published
    read-only "Needs attention" tab resolves offline (data-source.loadNeedsAttention
    -> /api/needs-attention/<slug>.json) instead of hanging on "Scanning…". The
    live tab hits the query-param route /api/needs-attention?investigation=<slug>,
    which has no .json in a bundle."""
    from vivarium_workbench import publish
    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)
    f = out / "api" / "needs-attention" / "main-inv.json"
    assert f.is_file(), "needs-attention/main-inv.json not baked"
    body = json.loads(f.read_text())
    assert body.get("investigation") == "main-inv"
    assert "items" in body and "summary" in body
    assert "total" in body["summary"]


def test_build_bundle_bakes_study_completeness(tmp_workspace, tmp_path):
    """build_bundle bakes api/study-completeness/<inv>.json so the published
    investigation page can render the "incomplete studies" banner."""
    from vivarium_workbench import publish
    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)
    f = out / "api" / "study-completeness" / "main-inv.json"
    assert f.is_file(), "study-completeness/main-inv.json not baked"
    body = json.loads(f.read_text())
    assert body.get("investigation") == "main-inv"
    assert "findings" in body and isinstance(body["findings"], list)


def test_build_bundle_strict_refuses_on_completeness_finding(tmp_workspace, tmp_path, monkeypatch):
    """--strict turns a study-completeness finding into a publish-blocking error:
    the build raises (CLI exits non-zero) instead of shipping a warning banner.
    Without --strict the same workspace publishes with a warning."""
    from vivarium_workbench import publish
    from vivarium_workbench.lib import study_completeness as sc

    finding = {"investigation": "main-inv", "study": "alpha",
               "check": "declared_composite_unresolved", "level": "warning",
               "field_path": "baseline[].composite", "message": "does not resolve"}
    monkeypatch.setattr(sc, "collect", lambda ws, **k: {
        "findings": [finding], "total": 1,
        "by_check": {"declared_composite_unresolved": 1},
        "by_investigation": {"main-inv": [finding]},
    })

    # non-strict: succeeds, and still bakes the finding for the banner
    out1 = tmp_path / "warn"
    publish.build_bundle(tmp_workspace, out1)
    baked = json.loads((out1 / "api" / "study-completeness" / "main-inv.json").read_text())
    assert baked["findings"] and baked["findings"][0]["study"] == "alpha"

    # strict: refuses (raises)
    out2 = tmp_path / "strict"
    with pytest.raises(RuntimeError, match="study-completeness gate"):
        publish.build_bundle(tmp_workspace, out2, strict=True)


# ---------------------------------------------------------------------------
# --relative: page-relative bundle paths (works under any prefix)
# ---------------------------------------------------------------------------

# Roots whose root-absolute references break a bundle served below the domain
# root — the ones --relative must rewrite. Mirrors publish._RELATIVE_ROOTS.
_ROOT_ABS_REF = re.compile(r'''["'(]/(assets|api|bigraph-loom|studies|figures|reports)/''')


def test_relative_bundle_has_no_root_absolute_refs(tmp_workspace, tmp_path):
    """With relative=True, no emitted HTML page keeps a root-absolute reference
    to a bundle root (/assets/, /api/, …) — so the bundle resolves under any
    path prefix, not just the domain root."""
    from vivarium_workbench import publish

    out = tmp_path / "relbundle"
    publish.build_bundle(tmp_workspace, out, relative=True)

    pages = list(out.rglob("*.html"))
    assert pages, "no HTML pages in the bundle"
    for page in pages:
        html = page.read_text()
        m = _ROOT_ABS_REF.search(html)
        assert m is None, (
            f"{page.relative_to(out)}: root-absolute ref {m.group(0)!r} survived "
            f"--relative (would 404 under a path prefix)"
        )


def test_relative_bundle_nested_page_uses_parent_prefix(tmp_workspace, tmp_path):
    """A nested page (studies/<slug>/index.html, depth 2) references its assets
    with a ../../ prefix, and its data-source basePath is the same relative
    prefix — not the root-absolute /. ."""
    from vivarium_workbench import publish

    out = tmp_path / "relbundle"
    publish.build_bundle(tmp_workspace, out, relative=True)

    nested = sorted(out.glob("studies/*/index.html"))
    assert nested, "no per-study shells to check"
    html = nested[0].read_text()
    assert "../../assets/" in html, "nested page did not get a ../../-relative asset ref"
    assert 'basePath: "../.."' in html, "nested page basePath is not the page-relative prefix"


def test_relative_bundle_home_basepath_is_relative(tmp_workspace, tmp_path):
    """The home page (depth 0) gets a relative basePath of '.' — never the
    root-absolute '/.' the --base-path . form emits."""
    from vivarium_workbench import publish

    out = tmp_path / "relbundle"
    publish.build_bundle(tmp_workspace, out, relative=True)

    home = (out / "index.html").read_text()
    assert 'basePath: "."' in home, "home basePath is not relative '.'"
    assert 'basePath: "/."' not in home, "home basePath left as root-absolute '/.'"
    assert "./assets/" in home, "home did not get a ./-relative asset ref"


def test_non_relative_bundle_keeps_absolute_paths(tmp_workspace, tmp_path):
    """Regression: WITHOUT relative=True the default build still emits
    root-absolute asset paths (domain-root hosting, unchanged)."""
    from vivarium_workbench import publish

    out = tmp_path / "absbundle"
    publish.build_bundle(tmp_workspace, out)

    home = (out / "index.html").read_text()
    assert _ROOT_ABS_REF.search(home), "default build no longer emits root-absolute refs"
    # and --relative is genuinely additive: the default never relativizes basePath
    assert 'basePath: "."' not in home


def test_relative_cannot_combine_with_base_path(tmp_workspace, tmp_path):
    """relative=True with a non-empty base_path is rejected (conflicting hosting
    models: any-prefix vs one fixed prefix)."""
    from vivarium_workbench import publish

    out = tmp_path / "bad"
    with pytest.raises(ValueError, match="cannot be combined"):
        publish.build_bundle(tmp_workspace, out, base_path="/foo", relative=True)


# ---------------------------------------------------------------------------
# Rail: Branch tab + switch-only chip (design 2026-12-08)
# ---------------------------------------------------------------------------

def test_rail_has_branch_tab(tmp_workspace, tmp_path):
    """The left rail carries a Branch nav link that routes to the existing
    Source/Branch page (#page-github)."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)
    html = (out / "index.html").read_text(encoding="utf-8")
    # A NAV ANCHOR (not the #page-github <section>) that routes to the Branch page…
    assert re.search(
        r'<a[^>]+href="#github"[^>]+viv-rail-link', html
    ), "no Branch rail-link anchor pointing at #github"
    # …carrying the label "Branch".
    assert re.search(
        r'viv-rail-link-label">\s*Branch\s*<', html
    ), "no rail link labeled 'Branch'"


def test_chip_has_no_source_button(tmp_workspace, tmp_path):
    """The workspace-switcher chip is switch-only: no ↗ Source button, but it
    keeps the read-only branch label and the Branch page still exists."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(tmp_workspace, out)
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "viv-wsp-source-btn" not in html, "the ↗ Source button entry point is still present"
    assert "viv-wsp-trigger-branch" in html, "read-only branch label was dropped"
    assert 'id="page-github"' in html, "the Branch page itself must stay"


def test_stage_within_limit_skips_oversized(tmp_path):
    """A figures artifact over the publish cap is skipped (not written), so one
    oversized study can't fail the gh-pages push; a normal one is written."""
    from vivarium_workbench.publish import _stage_within_limit, _SAFE_MAX_FILE_BYTES

    small = tmp_path / "studies" / "ok" / "index.html"
    assert _stage_within_limit(small, "<html>fits</html>", "small gallery") is True
    assert small.read_text() == "<html>fits</html>"

    big = tmp_path / "studies" / "huge" / "index.html"
    oversized = "x" * (_SAFE_MAX_FILE_BYTES + 1)
    assert _stage_within_limit(big, oversized, "huge gallery") is False
    assert not big.exists()  # skipped, not a half-written/oversized file

    # bytes payload (zip) path works too
    zdst = tmp_path / "studies" / "z.zip"
    assert _stage_within_limit(zdst, b"PK\x03\x04tiny", "zip") is True
    assert zdst.read_bytes() == b"PK\x03\x04tiny"
