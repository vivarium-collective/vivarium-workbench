// perspective-router.js — applies a PERSPECTIVE's VIEW-SET on navigation, and
// persists the user's view toggles back onto the perspective.
//
// It is the bridge between the pure store/resolver (perspective-views.js) and the
// live dock engine (panel-dock.js / VivPanelDock):
//   • onPerspective(id): on a perspective switch, RECONCILE the dockable VIEWS so
//     exactly this perspective's set is open — opening the wanted, closing the rest.
//     This is what makes each perspective full-window with its own views, instead
//     of panels carrying across every page and piling up (the old behavior).
//   • snapshot: when the user toggles / closes / drags a view WHILE in a
//     perspective, the open-set is written back onto that perspective (so an
//     adjustment is saved with it). Driven by panel-dock's 'viv:panel-layout'
//     event, guarded so our OWN reconcile never re-persists mid-apply.
//
// The reconcile core (plan) is pure and unit-tested; the DOM/panel wiring around
// it is verified against the live server.
(function (global) {
  'use strict';

  var PV = global.VivPerspectiveViews;
  if (!PV && typeof require !== 'undefined') {
    try { PV = require('./perspective-views.js'); } catch (e) { /* browser */ }
  }
  var VivRailTabs = global.VivRailTabs;
  if (!VivRailTabs && typeof require !== 'undefined') {
    try { VivRailTabs = require('./rail-tabs.js'); } catch (e) { /* browser */ }
  }

  // The full universe of surfaces that can live as a DOCK panel: the tool VIEWS plus
  // the workspace page surfaces (ex-perspective views) — a page view dragged out to a
  // dock must be reconciled on a perspective switch too, or it carries across. (Its
  // CENTER representation is owned separately by center-tabs, per perspective.)
  function universe() {
    var out = ((PV && PV.VIEWS) || []).slice();
    ((PV && PV.PERSPECTIVES) || []).forEach(function (id) { if (out.indexOf(id) < 0) out.push(id); });
    return out;
  }

  // ── Pure reconcile: given the wanted view ids and the currently-open view ids,
  // which to open and which to close (over the dockable universe). ───────────────
  function plan(wantIds, openIds, allIds) {
    wantIds = wantIds || []; openIds = openIds || [];
    var views = allIds || universe();
    var toOpen = [], toClose = [];
    views.forEach(function (id) {
      var shouldOpen = wantIds.indexOf(id) >= 0;
      var isOpen = openIds.indexOf(id) >= 0;
      if (shouldOpen && !isOpen) toOpen.push(id);
      else if (!shouldOpen && isOpen) toClose.push(id);
    });
    return { open: toOpen, close: toClose };
  }

  // ── Live wiring (browser only below here) ────────────────────────────────────
  var _applying = false;   // true while WE drive setOpen → suppress snapshotting
  var _ready = false;      // snapshots enabled only after the first authoritative apply
  var _snapT = null;

  function dock() { return global.VivPanelDock; }
  function doc() { return (typeof document !== 'undefined') ? document : null; }

  // The panel controller ({ isOpen, setOpen, panel }) for a view id, matched by the
  // registry's panelSel element (robust to key naming, e.g. chat↔'ai').
  function ctlForView(id, panels) {
    // Prefer the dock controller VivSurface tracks — it covers page-backed ex-perspective
    // views (dragged out to a dock) too, which have no panelSel to match. A surface that
    // lives in the CENTER has its controller cleared (toCenter), so it reads as not-docked.
    var VS = global.VivSurface;
    var sc = VS && VS.controller && VS.controller(id);
    if (sc && typeof sc.isOpen === 'function') return sc;
    var tab = VivRailTabs && VivRailTabs.get && VivRailTabs.get(id);
    var sel = tab && tab.panelSel;
    var d = doc();
    var el = (sel && d && d.querySelector) ? d.querySelector(sel) : null;
    if (!el || !panels) return null;
    for (var i = 0; i < panels.length; i++) {
      if (panels[i] && panels[i].panel === el) return panels[i];
    }
    return null;
  }

  function openViewsNow(panels) {
    var views = universe();
    return views.filter(function (id) {
      var c = ctlForView(id, panels);
      return !!(c && typeof c.isOpen === 'function' && c.isOpen());
    });
  }

  // Reconcile the open dockable panels to perspective `pid`'s resolved view-set.
  function apply(pid) {
    var D = dock();
    if (!PV || !D || typeof D.panels !== 'function' || !PV.isPerspective(pid)) return;
    var panels = D.panels();
    var want = PV.viewsFor(pid);
    var p = plan(want, openViewsNow(panels));
    if (!p.open.length && !p.close.length) return;
    _applying = true;
    try {
      p.close.forEach(function (id) { var c = ctlForView(id, panels); if (c && c.setOpen) c.setOpen(false); });
      p.open.forEach(function (id) { var c = ctlForView(id, panels); if (c && c.setOpen) c.setOpen(true); });
    } finally { _applying = false; }
  }

  // Write the currently-open views back onto the active perspective.
  function snapshot() {
    if (_applying) return;
    var pid = global._currentPerspective;
    if (!PV || !PV.isPerspective(pid)) return;
    var D = dock();
    if (!D || typeof D.panels !== 'function') return;
    PV.setViewsFor(pid, openViewsNow(D.panels()));
  }

  function onLayout() {
    if (_applying || !_ready) return;
    if (_snapT) { try { clearTimeout(_snapT); } catch (e) { /* ignore */ } }
    _snapT = setTimeout(snapshot, 80);
  }

  // Called from _switchPage at the end of every navigation.
  function onPerspective(pid) {
    if (!PV || !PV.isPerspective(pid)) return;
    global._currentPerspective = pid;
    _ready = false;            // suppress snapshots while the switch settles
    apply(pid);
    // Re-apply after a frame so late-registered panels (modules whose init runs
    // after this nav) still land on the perspective's set, THEN enable snapshots.
    var raf = global.requestAnimationFrame || function (f) { return setTimeout(f, 16); };
    raf(function () { apply(pid); _ready = true; });
  }

  if (global.addEventListener) global.addEventListener('viv:panel-layout', onLayout);

  var api = {
    onPerspective: onPerspective,
    plan: plan,
    _apply: apply, _snapshot: snapshot, _openViewsNow: openViewsNow,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivPerspectiveRouter = api;
})(typeof window !== 'undefined' ? window : globalThis);
