"""hub-url.js — pretty, shareable URLs for the published hub.

The module is browser JS; its pure core (``prettyPath``) is exercised here by running
it under node with injected inputs (node is available in CI and locally), and its
browser wiring — the address bar that tracks the open view — is checked by static
assertions on the file and the template, following this repo's convention for
frontend-logic tests (e.g. test_sims_sort_frontend.py).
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


def _hubslug(base: str):
    return json.loads(_run_node("VivHubUrl.hubSlugFromBase(%s)" % json.dumps(base)))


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


# --- hubSlugFromBase (pure) -------------------------------------------------

def test_hub_slug_from_subdomain_basepath():
    # basePath is the workspace's own origin; its subdomain label is the slug. This
    # is what lets a ?data=<subdomain> load (the switcher's form) prettify to /<slug>.
    assert _hubslug("https://viva-genesis.vivaworkbench.org") == "viva-genesis"
    assert _hubslug("https://viva-genesis.vivaworkbench.org/") == "viva-genesis"
    assert _hubslug("https://viva-genesis.vivaworkbench.org/api/x") == "viva-genesis"


def test_hub_slug_empty_for_non_hub_origin():
    # external CORS bundle, the github.io data mirror, empty → not a hub subdomain.
    assert _hubslug("https://vivarium-collective.github.io/viva-genesis/workbench") == ""
    assert _hubslug("https://external.example/bundle") == ""
    assert _hubslug("") == ""


# --- browser wiring (static assertions) -------------------------------------

def test_module_exports_for_node_and_browser():
    src = HUB_URL_JS.read_text()
    assert "module.exports" in src            # node/CommonJS (tested above)
    assert "prettyPath" in src                # the exported pure core
    assert "hubSlugFromBase" in src


def test_identifies_workspace_from_basepath():
    # The slug comes from the data origin (basePath), which is set once at boot and so
    # survives this module's own bar rewrite — and covers the ?data=<subdomain> form.
    src = HUB_URL_JS.read_text()
    assert "basePath" in src
    assert "hubSlugFromBase" in src


def test_workspace_picker_brands_from_basepath():
    # The header name/avatar must track the opened workspace even after the URL is
    # prettified (?ws=/?data= stripped), so the picker keys off basePath + subdomain.
    src = Path("vivarium_workbench/static/workspace-picker.js").read_text()
    assert "basePath" in src
    assert "subdomain" in src   # match the current workspace by its subdomain too


def test_canonicalizes_address_bar_only_in_snapshot_mode():
    src = HUB_URL_JS.read_text()
    assert "replaceState" in src
    # gated to the published hub so it never breaks the local server (no 404 router)
    assert '"snapshot"' in src or "'snapshot'" in src


def test_no_share_button_anymore():
    # The address bar tracks the view, so copying the URL is enough — the old
    # injected "Share" button (and its clipboard copy) is gone.
    src = HUB_URL_JS.read_text()
    assert "viv-share-link" not in src
    assert "clipboard" not in src
    assert "viv-share-link" not in TEMPLATE.read_text()   # and its CSS


def test_address_bar_tracks_open_item_live():
    # The open study/investigation lives in SPA state, not the URL, and changes with
    # no hashchange — so the bar is re-synced on an interval, reading that live state.
    src = HUB_URL_JS.read_text()
    assert "setInterval" in src           # keeps the bar in step as the view changes
    assert "StudyPanel" in src            # the dockable study panel (authoritative)
    assert "_studyDetailCurrent" in src   # the classic in-page open study
    assert "_currentIset" in src          # the open investigation


def test_template_loads_hub_url_js():
    tpl = TEMPLATE.read_text()
    assert 'assets/hub-url.js' in tpl


def test_walkthrough_boots_a_study_from_url():
    # ?study=<slug> on boot opens that study, mirroring the ?investigation= handler.
    wk = Path("vivarium_workbench/static/walkthrough.js").read_text()
    assert "get('study')" in wk or 'get("study")' in wk
    assert "_openStudyEmbedded" in wk


# --- vivaworkbench.org home affordances (avatar link + switcher dropdown) ----


def test_no_rail_hub_home_mark():
    # The standalone rail-top Vivarium-mark home button was removed.
    html = TEMPLATE.read_text(encoding="utf-8")
    assert 'id="viv-hub-home"' not in html
    assert ".viv-hub-home-mark" not in html
    src = HUB_URL_JS.read_text(encoding="utf-8")
    assert "_revealHubHome" not in src


def test_repo_avatar_opens_switcher_not_a_hard_hub_link():
    # The repo avatar is part of the switcher trigger: clicking it opens the
    # workspace dropdown (which carries the ↗ vivaworkbench.org directory link at
    # its top), the same as the name/caret. It must NOT be a hard <a href> to the
    # hub — in the collapsed rail the avatar is the only visible target, so a hard
    # link there (plus its stopPropagation) left the dropdown unreachable.
    html = TEMPLATE.read_text(encoding="utf-8")
    # No navigating anchor on the avatar, and no stopPropagation swallowing the
    # click before it reaches the trigger's open handler.
    assert 'viv-ws-avatar-home" href="https://vivaworkbench.org"' not in html
    # The avatar still lives inside the switcher trigger, as a non-navigating span.
    assert 'class="viv-ws-avatar-home"' in html
    avatar_block = html.split('class="viv-ws-avatar-home"')[1][:260]
    assert "href=" not in avatar_block.split(">")[0], "avatar wrapper must not be a link"
    assert "stopPropagation" not in avatar_block.split(">")[0]


def test_readonly_ribbon_present_and_snapshot_gated():
    # A persistent, dismissible read-only ribbon tells the visitor this is a
    # read-only snapshot, that it runs locally, and that they can publish their own.
    # Shown ONLY in snapshot mode (never in the live local workbench), and it
    # collapses to a small pill when dismissed.
    html = TEMPLATE.read_text(encoding="utf-8")
    assert "viv-ro-ribbon" in html, "the read-only ribbon element is present"
    assert "viv-ro-pill" in html, "the collapsed pill is present"
    assert "read-only" in html.lower()
    # Gated on body.snapshot so it never renders in the live local workbench.
    assert "body.snapshot .viv-ro-ribbon" in html
    # Carries BOTH actions, linking out to the hub (anchor on the element id so we
    # read the markup, not the earlier CSS rule of the same class name).
    ribbon = html.split('id="viv-ro-ribbon"', 1)[1][:800]
    assert "vivaworkbench.org" in ribbon
    assert "run" in ribbon.lower() and "publish" in ribbon.lower()
    # Dismissal persists per visitor (localStorage), so it does not nag on every page.
    assert "localStorage" in html.split('id="viv-ro-pill"', 1)[1][:1400]


def test_switcher_dropdown_has_hub_link():
    # The workspace-switcher dropdown carries a vivaworkbench.org link at its top.
    src = Path("vivarium_workbench/static/workspace-picker.js").read_text(encoding="utf-8")
    assert "viv-wsp-home" in src
    assert "https://vivaworkbench.org" in src
