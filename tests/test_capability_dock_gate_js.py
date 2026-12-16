"""capability-dock.js shows the floating feedback pill only where reviewing belongs.

The SPA top window builds the "Give feedback" button eagerly (its investigation
feedback config is always active), so the capability pill (#viva-cap-dock) is
present on every page. The rule:

  * Desktop -> ALWAYS show (no bottom bar; the bottom-right pill is the
    long-shipped behavior). This also makes it independent of how the study
    surface is hosted, which matters on the public hub (vivaworkbench.org) where
    studies render through a cross-origin ?data= snapshot / subdomain and the
    top-window study signals don't fire.
  * Phone -> show on exactly two surfaces and nothing else: an open
    investigation's brief, and a study. Elsewhere (Discover, the Studies list, a
    bare workspace page, Code, …) it is hidden so it never covers the bottom nav.

"Which surface is shown" is read from the panel system's own body classes:
  * body.viv-study-open            -> a study is shown.
  * .inv-brief exists              -> an investigation is loaded (walkthrough.js
                                      renders the brief into its host only then).
  * body.viv-<key>-open (studies / code / cycle / …) -> another panel sheet is
    COVERING the brief, so the brief is not the shown surface.

And when the pill IS shown on a phone it is lifted above the fixed bottom bar
(body.viv-has-panelbar, 56px + the iOS home-indicator inset) so it never blocks
the nav tabs.

Mobile-layout signal: window.matchMedia("(max-width: 640px)") — the single
authoritative phone breakpoint in responsive.css.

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


def test_gate_is_scoped_to_the_phone_breakpoint():
    assert "function isMobileLayout(" in JS
    assert 'matchMedia("(max-width: 640px)")' in JS
    assert "!isMobileLayout() || reviewSurface()" in JS


def test_review_surface_is_investigation_or_study():
    assert "function reviewSurface(" in JS
    anchor = JS.index("function reviewSurface(")
    body = JS[anchor:JS.index("function gate(", anchor)]
    assert 'classList.contains("viv-study-open")' in body     # a study is shown
    assert '.inv-brief' in body                               # investigation loaded
    assert "anyPanelOpen()" in body                           # …and not covered


def test_other_panel_open_covers_the_brief():
    # A single-token viv-<key>-open body class means a panel sheet is open.
    assert "function anyPanelOpen(" in JS
    assert r"viv-[a-z0-9]+-open" in JS


def test_pill_is_lifted_above_the_mobile_bottom_bar():
    assert "body.viv-has-panelbar #viva-cap-dock" in JS
    assert "env(safe-area-inset-bottom)" in JS


def test_gate_sets_display_with_a_noop_guard():
    anchor = JS.index("function gate(")
    body = JS[anchor:anchor + 500]
    assert "viva-cap-dock" in body
    assert '"none"' in body and '""' in body
    assert "d.style.display !== want" in body  # no-op guard against a mutation loop


def test_regate_on_body_class_changes_and_navigation():
    assert 'attributeFilter: ["class"]' in JS
    assert 'addEventListener("click", schedule, true)' in JS
    assert 'addEventListener("hashchange", schedule)' in JS


def _run_node(body: str) -> str:
    harness = r"""
const fs=require('fs');
const src=fs.readFileSync(%s,'utf8');
// mobile=phone breakpoint; studyOpen=study sheet; otherPanel=a covering panel; invBrief=investigation loaded.
const W={mobile:false,studyOpen:false,otherPanel:false,invBrief:false};
function tokens(){var t=[];if(W.studyOpen)t.push('viv-study-open');if(W.otherPanel)t.push('viv-studies-open');return t;}
function makeEl(){return {style:{},hidden:false,classList:{add(){},remove(){},contains(){return false},toggle(){}},appendChild(){},querySelector(){return null}};}
const dock=makeEl();
const body={classList:{contains:(c)=>tokens().indexOf(c)!==-1,add(){},remove(){},toggle(){}}};
Object.defineProperty(body,'className',{get:()=>tokens().join(' ')});
let cbs=[];
global.MutationObserver=class{constructor(cb){cbs.push(cb)}observe(){}};
global.setTimeout=(f)=>f();
global.window={addEventListener(){},matchMedia:(q)=>({matches:W.mobile,addEventListener(){},addListener(){}})};
global.document={readyState:'complete',body:body,
  head:makeEl(),documentElement:makeEl(),addEventListener(){},createElement(){return makeEl();},
  getElementById:(id)=>id==='viva-cap-dock'?dock:null,
  querySelector:(s)=>{
    if(s==='#viva-cap-dock')return dock;
    if(s==='.inv-brief')return W.invBrief?{}:null;
    return null;}};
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


def test_desktop_always_shows():
    out = _run_node(
        """
        out.push(['desktop-bare', state()]);
        W.invBrief=true; fire(); out.push(['desktop-inv', state()]);
        W.studyOpen=true; fire(); out.push(['desktop-study', state()]);
        """
    )
    assert dict(out) == {
        "desktop-bare": "SHOW",
        "desktop-inv": "SHOW",
        "desktop-study": "SHOW",
    }


def test_phone_shows_on_investigation_or_study_only():
    out = _run_node(
        """
        W.mobile=true;
        fire(); out.push(['phone-bare', state()]);
        W.invBrief=true; fire(); out.push(['phone-investigation', state()]);
        W.otherPanel=true; fire(); out.push(['phone-panel-over-inv', state()]);
        W.otherPanel=false; W.studyOpen=true; fire(); out.push(['phone-study', state()]);
        W.studyOpen=false; W.invBrief=false; fire(); out.push(['phone-bare-again', state()]);
        """
    )
    assert dict(out) == {
        "phone-bare": "HIDE",            # Discover / Studies list / bare page
        "phone-investigation": "SHOW",   # investigation brief loaded, nothing covering it
        "phone-panel-over-inv": "HIDE",  # a panel sheet covers the brief
        "phone-study": "SHOW",           # study surface
        "phone-bare-again": "HIDE",
    }
