"""capability-dock.js hides the floating feedback pill only where it's in the way.

The SPA top window builds the "Give feedback" button eagerly (its investigation
feedback config is always active), so the capability pill (#viva-cap-dock) is
present on every page. On a PHONE that pill hovers over the bottom panel-switcher
bar (#viv-mobile-panelbar) on every tab — including ones with nothing to review —
which is the bug. On DESKTOP there is no bottom bar and the always-present
bottom-right pill has long been the shipped, known-good behavior.

So the gate is scoped to the MOBILE layout only:
  * Desktop (no bottom bar) -> ALWAYS show. This also makes the pill independent
    of how the study surface is hosted, which matters on the public hub
    (vivaworkbench.org) where studies render through a cross-origin ?data=
    snapshot / subdomain and the top-window study signals don't fire.
  * Mobile (bottom bar showing) -> show only on a review surface: the panel
    system's body.viv-study-open class, the bar's own `.active` study button, a
    visible investigation brief, or the legacy embedded study frame.

The mobile-layout signal is #viv-mobile-panelbar's *computed* display (it is
position:fixed, so offsetParent is unreliable; computed display captures both the
`@media (max-width:640px)` gate and the [hidden] attribute).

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


def test_gate_is_scoped_to_the_mobile_bottom_bar():
    # The gate only bites when the mobile panel bar is showing; desktop is ungated.
    assert "function mobileBarShowing(" in JS
    assert "viv-mobile-panelbar" in JS
    assert "getComputedStyle" in JS  # computed display, not offsetParent (bar is fixed)
    assert "!mobileBarShowing() || reviewableVisible()" in JS


def test_reviewable_surface_signals():
    assert "function reviewableVisible(" in JS
    # Authoritative study signal is the body class, not an iframe's offsetParent.
    assert 'classList.contains("viv-study-open")' in JS
    # The phone bar's own study-tab highlight (inline and in the "More" list).
    assert '.vpb-btn[data-key="study"].active' in JS
    assert '.vpm-item[data-key="study"].active' in JS
    # Plus the two inline review surfaces, visibility-tested via offsetParent.
    assert ".inv-brief" in JS
    assert "#study-detail-frame" in JS
    assert "offsetParent" in JS


def test_gate_sets_display_with_a_noop_guard():
    anchor = JS.index("function gate(")
    body = JS[anchor:anchor + 500]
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
// mobile = the phone bottom bar is showing; the rest are review-surface signals.
const W={mobile:false,studyOpen:false,studyBarActive:false,invBrief:false,embed:false};
function makeEl(){return {style:{},hidden:false,classList:{add(){},remove(){},contains(){return false},toggle(){}},appendChild(){},querySelector(){return null}};}
const dock=makeEl();
const bar=makeEl();
function surfEl(on){return {offsetParent:on?{}:null};}
let cbs=[];
global.MutationObserver=class{constructor(cb){cbs.push(cb)}observe(){}};
global.setTimeout=(f)=>f();
global.window={addEventListener(){},getComputedStyle:(el)=>({display:(el===bar&&W.mobile)?'flex':'none'})};
global.document={readyState:'complete',
  body:{classList:{contains:(c)=>c==='viv-study-open'&&W.studyOpen}},
  head:makeEl(),documentElement:makeEl(),addEventListener(){},createElement(){return makeEl();},
  getElementById:(id)=>id==='viva-cap-dock'?dock:(id==='viv-mobile-panelbar'?bar:null),
  querySelector:(s)=>{
    if(s==='#viva-cap-dock')return dock;
    if(s==='.inv-brief')return surfEl(W.invBrief);
    if(s==='#study-detail-frame')return surfEl(W.embed);
    if(s.indexOf('[data-key="study"].active')!==-1)return (W.mobile&&W.studyBarActive)?{}:null;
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


def test_desktop_always_shows_regardless_of_surface():
    # No mobile bar => desktop => pill always shown, even with nothing reviewable.
    out = _run_node(
        """
        out.push(['desktop-nothing', state()]);
        W.studyOpen=true; fire(); out.push(['desktop-study', state()]);
        W.studyOpen=false; fire(); out.push(['desktop-again-nothing', state()]);
        """
    )
    assert dict(out) == {
        "desktop-nothing": "SHOW",
        "desktop-study": "SHOW",
        "desktop-again-nothing": "SHOW",
    }


def test_mobile_hides_off_study_shows_on_study():
    # Mobile bar showing => gate bites: show only on a review surface.
    out = _run_node(
        """
        W.mobile=true;
        fire(); out.push(['mobile-other-tab', state()]);
        W.studyOpen=true; fire(); out.push(['mobile-study-open', state()]);
        W.studyOpen=false; fire(); out.push(['mobile-switched-away', state()]);
        W.studyBarActive=true; fire(); out.push(['mobile-study-bar-active', state()]);
        W.studyBarActive=false; fire(); out.push(['mobile-off-again', state()]);
        W.invBrief=true; fire(); out.push(['mobile-brief', state()]);
        W.invBrief=false; fire(); out.push(['mobile-embed-off', state()]);
        W.embed=true; fire(); out.push(['mobile-embed', state()]);
        """
    )
    assert dict(out) == {
        "mobile-other-tab": "HIDE",          # non-study tab -> no overlap with the bar
        "mobile-study-open": "SHOW",         # study sheet open (body.viv-study-open)
        "mobile-switched-away": "HIDE",      # hideSoft cleared the class
        "mobile-study-bar-active": "SHOW",   # bar highlights the study tab
        "mobile-off-again": "HIDE",
        "mobile-brief": "SHOW",              # investigation brief visible
        "mobile-embed-off": "HIDE",
        "mobile-embed": "SHOW",              # legacy embedded study panel
    }
