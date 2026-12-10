"""hub-url.js — pretty, shareable URLs for the published hub.

The module is browser JS; its pure core (``prettyPath``/``shareHref``) is exercised
here by running it under node with injected inputs (node is available in CI and
locally), and its browser wiring is checked by static assertions on the file and
the template, following this repo's convention for frontend-logic tests
(e.g. test_sims_sort_frontend.py).
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path("vivarium_workbench/static")
HUB_URL_JS = STATIC / "hub-url.js"
TEMPLATE = Path("vivarium_workbench/templates/index.html.j2")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def _run_node(call_src: str) -> str:
    """Load hub-url.js under node (CommonJS export) and evaluate ``call_src``,
    which must produce the value to JSON-print."""
    harness = (
        "const m = require(%s);\n"
        "const out = (function(VivHubUrl){ return (%s); })(m);\n"
        "process.stdout.write(JSON.stringify(out === undefined ? null : out));\n"
        % (json.dumps(str(HUB_URL_JS.resolve())), call_src)
    )
    res = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30
    )
    assert res.returncode == 0, f"node failed:\n{res.stderr}"
    return res.stdout.strip()


def _pretty(params: dict, hash_: str = "", section_in_path: bool = False):
    return json.loads(
        _run_node(
            "VivHubUrl.prettyPath(%s, %s, %s)"
            % (json.dumps(params), json.dumps(hash_), json.dumps(bool(section_in_path)))
        )
    )


def _share(loc: dict):
    return json.loads(_run_node("VivHubUrl.shareHref(%s)" % json.dumps(loc)))


# --- prettyPath (pure) ------------------------------------------------------

def test_workspace_only():
    assert _pretty({"ws": "viva-genesis"}) == "/viva-genesis"


def test_no_ws_returns_null():
    # external ?data= bundle or the local server: nothing to prettify.
    assert _pretty({"data": "https://viva-genesis.vivaworkbench.org"}) is None
    assert _pretty({}) is None


def test_branch_section_in_path():
    # The Branch page is the #github hash route; its pretty form is /<ws>/branches.
    assert _pretty({"ws": "viva-genesis"}, "#github", True) == "/viva-genesis/branches"


def test_section_kept_as_hash_when_not_in_path():
    # replaceState keeps the hash for safe in-app routing — path is just /<ws>.
    assert _pretty({"ws": "viva-genesis"}, "#github", False) == "/viva-genesis"


def test_known_sections_map_to_clean_names():
    assert _pretty({"ws": "w"}, "#studies", True) == "/w/studies"
    assert _pretty({"ws": "w"}, "#modules", True) == "/w/modules"
    # canonical clean names, not the alias the 404 router also accepts
    assert _pretty({"ws": "w"}, "#market", True) == "/w/market"


def test_unknown_section_falls_back_to_workspace():
    assert _pretty({"ws": "w"}, "#totally-unknown", True) == "/w"


def test_investigation_wins_over_section():
    assert (
        _pretty({"ws": "w", "investigation": "inv-1"}, "#studies", True)
        == "/w/investigations/inv-1"
    )


def test_study_in_path_regardless_of_section_flag():
    # A study is a boot param (not a hash section), so it belongs in the path for
    # BOTH the address bar (section_in_path False) and the shared permalink (True),
    # or it would be lost when the ?study= search param is stripped.
    assert _pretty({"ws": "w", "study": "s1"}, "", False) == "/w/studies/s1"
    assert _pretty({"ws": "w", "study": "s1"}, "#studies", True) == "/w/studies/s1"


def test_investigation_wins_over_study():
    assert (
        _pretty({"ws": "w", "investigation": "inv-1", "study": "s1"})
        == "/w/investigations/inv-1"
    )


def test_values_are_url_encoded():
    assert _pretty({"ws": "a b/c"}) == "/a%20b%2Fc"


# --- shareHref (pure) -------------------------------------------------------

def test_share_href_builds_pretty_permalink():
    loc = {
        "origin": "https://vivaworkbench.org",
        "pathname": "/app/",
        "search": "?ws=viva-genesis",
        "hash": "#github",
        "href": "https://vivaworkbench.org/app/?ws=viva-genesis#github",
    }
    assert _share(loc) == "https://vivaworkbench.org/viva-genesis/branches"


def test_share_href_falls_back_to_href_without_ws():
    loc = {
        "origin": "https://vivaworkbench.org",
        "pathname": "/app/",
        "search": "?data=https%3A%2F%2Fexternal.example%2Fbundle",
        "hash": "",
        "href": "https://vivaworkbench.org/app/?data=https%3A%2F%2Fexternal.example%2Fbundle",
    }
    assert _share(loc) == loc["href"]


# --- browser wiring (static assertions) -------------------------------------

def test_module_exports_for_node_and_browser():
    src = HUB_URL_JS.read_text()
    assert "module.exports" in src            # node/CommonJS (tested above)
    assert "prettyPath" in src and "shareHref" in src


def test_canonicalizes_address_bar_only_in_snapshot_mode():
    src = HUB_URL_JS.read_text()
    assert "replaceState" in src
    # gated to the published hub so it never breaks the local server (no 404 router)
    assert '"snapshot"' in src or "'snapshot'" in src


def test_mounts_share_button_on_workspace_header():
    src = HUB_URL_JS.read_text()
    assert "viv-wsp-trigger" in src           # anchor: the workspace-name header
    assert "viv-share-link" in src            # the injected button
    assert "clipboard" in src                 # copies the link


def test_template_loads_hub_url_js():
    tpl = TEMPLATE.read_text()
    assert 'assets/hub-url.js' in tpl


def test_share_reads_current_open_item_from_spa_state():
    # In-app navigation to a study/investigation doesn't put it in the URL, so the
    # Share button reads the SPA's open-item state to emit the direct link.
    src = HUB_URL_JS.read_text()
    assert "_studyDetailCurrent" in src   # the open study
    assert "_currentIset" in src          # the open investigation


def test_walkthrough_boots_a_study_from_url():
    # ?study=<slug> on boot opens that study, mirroring the ?investigation= handler.
    wk = Path("vivarium_workbench/static/walkthrough.js").read_text()
    assert "get('study')" in wk or 'get("study")' in wk
    assert "_openStudyEmbedded" in wk
