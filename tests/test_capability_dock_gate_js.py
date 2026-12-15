"""capability-dock.js hides the floating feedback pill off a review surface.

The SPA top window builds the "Give feedback" button eagerly (its investigation
feedback config is always active), so the capability pill (#viva-cap-dock) would
otherwise hover over every page — including the mobile bottom nav — where there
is nothing to review.

The study is a VivSurface/VivPanelDock (a dock on desktop, a full-screen sheet on
phones), so iframe geometry can't distinguish "viewing the study" from "the study
is loaded but off-screen". The reliable signal is the panel system's own
`body.viv-study-open` class (VivPanelDock.setOpen toggles it; switching away on the
phone bar calls StudyPanel.hideSoft -> ctl.close -> setOpen(false), which clears
it). The investigation brief is plain inline content in an active page, so
offsetParent is a fine visibility test for it.

Static assertions over the source PLUS a functional check of the gate decision run
under node with a stubbed DOM, following this repo's convention (cf.
test_hub_url_js.py).
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS_PATH = Path("vivarium_workbench/static/capability-dock.js")
JS = JS_PATH.read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def test_gate_keys_on_the_panel_system_state_not_iframe_geometry():
    # The authoritative study signal is the body class, not an iframe's offsetParent.
    assert 'classList.contains("viv-study-open")' in JS
    assert "function reviewableVisible(" in JS
    # Plus the two inline review surfaces, visibility-tested via offsetParent.
    assert ".inv-brief" in JS
    assert "#study-detail-frame" in JS
    assert "offsetParent" in JS


def test_gate_hides_the_dock_when_nothing_reviewable():
    anchor = JS.index("function gate(")
    body = JS[anchor:anchor + 400]
    assert "viva-cap-dock" in body
    assert '"none"' in body and '""' in body
    assert "d.style.display !== want" in body  # no-op guard against a mutation loop


def test_regate_on_body_class_changes_and_navigation():
    # The study-open signal is a <body> class toggle — watch body's own class.
    assert 'attributeFilter: ["class"]' in JS
    assert 'addEventListener("click", schedule, true)' in JS
    assert 'addEventListener("hashchange", schedule)' in JS


def _run_node(body: str) -> str:
    harness = r"""
const fs=require('fs');
const src=fs.readFileSync(%s,'utf8');
const W={studyOpen:false,invBrief:false,embed:false};
function makeEl(){return {style:{},classList:{add(){},remove(){},contains(){return false},toggle(){}},appendChild(){},querySelector(){return null}};}
const dock=makeEl();
function surfEl(on){return {offsetParent:on?{}:null};}
let cbs=[];
global.MutationObserver=class{constructor(cb){cbs.push(cb)}observe(){}};
global.setTimeout=(f)=>f();
global.window={addEventListener(){}};
global.document={readyState:'complete',
  body:{classList:{contains:(c)=>c==='viv-study-open'&&W.studyOpen}},
  head:makeEl(),documentElement:makeEl(),addEventListener(){},createElement(){return makeEl();},
  getElementById:(id)=>id==='viva-cap-dock'?dock:null,
  querySelector:(s)=>{if(s==='#viva-cap-dock')return dock;if(s==='.inv-brief')return surfEl(W.invBrief);if(s==='#study-detail-frame')return surfEl(W.embed);return null;}};
eval(src);
function fire(){cbs.forEach(cb=>cb());}
function state(){return dock.style.display==='none'?'HIDE':'SHOW';}
const out=[];
%s
process.stdout.write(JSON.stringify(out));
""" % (json.dumps(str(JS_PATH.resolve())), body)
    res = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, f"node failed:\n{res.stderr}"
    return json.loads(res.stdout)


def test_gate_decision_tracks_study_open_and_brief():
    out = _run_node(
        """
        out.push(['nothing', state()]);
        W.studyOpen=true; fire(); out.push(['study-open', state()]);
        W.studyOpen=false; fire(); out.push(['study-closed', state()]);
        W.invBrief=true; fire(); out.push(['brief-open', state()]);
        W.invBrief=false; fire(); out.push(['brief-closed', state()]);
        W.embed=true; fire(); out.push(['embed-open', state()]);
        W.embed=false; fire(); out.push(['all-closed', state()]);
        """
    )
    got = dict(out)
    assert got == {
        "nothing": "HIDE",
        "study-open": "SHOW",      # Study tab (desktop dock / phone sheet)
        "study-closed": "HIDE",    # switched away -> hideSoft cleared the class
        "brief-open": "SHOW",      # investigation brief visible
        "brief-closed": "HIDE",
        "embed-open": "SHOW",      # legacy embedded study panel
        "all-closed": "HIDE",
    }
