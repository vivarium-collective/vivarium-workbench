// center-tabs.js — the central main window (.viv-main) as a TAB GROUP over
// page-mode surfaces.
//
// A view in `page` mode occupies the central window; several page-mode views now
// stack there as TABS (reusing the dock tab-strip look). When no view is in the
// center, the window shows the Vivarium placeholder with instructions on how to
// put one there — so an empty main window is never confusing.
//
// This is the center counterpart to VivPanelDock's per-side tab groups (a lane
// member {t:[...],active}); here the lane IS .viv-main. It drives the SPA's
// existing `.page.active` activation (via _switchPage) rather than reinventing
// page rendering. Drag-bridge to the side docks and perspective-as-layout build
// on top of this.
(function (global) {
  'use strict';

  var VivRailTabs = global.VivRailTabs;
  if (!VivRailTabs && typeof require !== 'undefined') {
    try { VivRailTabs = require('./rail-tabs.js'); } catch (e) { /* browser */ }
  }

  function wsName() { return (global._workspaceName) || 'default'; }
  // The center set is PER-PERSPECTIVE: each perspective owns which views are in its
  // main window, so switching perspectives swaps the center (and restores it on
  // return), just like the side views.
  var curPerspective = null;
  function perspKey() { return curPerspective || 'default'; }
  function KEY() { return 'viv.center.tabs.' + wsName() + '.' + perspKey(); }

  // Ordered list of surface ids open in the center + the active id.
  var state = { tabs: [], active: null };

  function load() {
    try {
      var raw = JSON.parse((global.localStorage && localStorage.getItem(KEY())) || 'null');
      if (raw && Array.isArray(raw.tabs)) {
        state = { tabs: raw.tabs.slice(), active: (raw.tabs.indexOf(raw.active) >= 0 ? raw.active : raw.tabs[0]) || null };
      }
    } catch (e) { /* private mode / bad JSON */ }
  }
  function save() { try { localStorage.setItem(KEY(), JSON.stringify(state)); } catch (e) { /* ignore */ } }

  function tabOf(id) { return (VivRailTabs && VivRailTabs.get) ? VivRailTabs.get(id) : null; }
  function labelFor(id) { var t = tabOf(id); return (t && (t.centerLabel || t.label)) || id; }

  // A center-capable surface: has a center page section and allows `page` mode.
  // Search (⌘K overlay, no page) is excluded.
  function isPageSurface(id) {
    if (!id) return false;
    var t = tabOf(id);
    if (t) {
      if (t.id === 'search') return false;
      var modes = t.allowedModes || [];
      if (modes.indexOf('page') < 0) return false;
    }
    return !!(document.getElementById('page-' + id) || (t && t.pageSel && document.querySelector(t.pageSel)));
  }

  function stripEl() { return document.getElementById('viv-center-tabs'); }

  function render() {
    var strip = stripEl(); if (!strip) return;
    var empty = state.tabs.length === 0;
    document.body.classList.toggle('viv-center-empty', empty);
    strip.innerHTML = '';
    if (empty) { strip.hidden = true; return; }
    strip.hidden = false;
    state.tabs.forEach(function (id) {
      var on = id === state.active;
      var tab = document.createElement('div');
      tab.className = 'viv-center-tab' + (on ? ' active' : '');
      tab.dataset.key = id;
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-selected', on ? 'true' : 'false');
      var lbl = document.createElement('button');
      lbl.type = 'button';
      lbl.className = 'viv-center-tab-label';
      lbl.textContent = labelFor(id);
      lbl.addEventListener('click', function () { if (!tab._vivDidDrag) activate(id); });
      tab.appendChild(lbl);
      var x = document.createElement('button');
      x.type = 'button';
      x.className = 'viv-center-tab-x';
      x.dataset.tabAct = 'close';   // excluded from the drag handle
      x.setAttribute('aria-label', 'Remove ' + labelFor(id) + ' from the main window');
      x.title = 'Remove from the main window';
      x.textContent = '\u00d7';
      x.addEventListener('click', function (e) { e.stopPropagation(); close(id); });
      tab.appendChild(x);
      // Drag the tab OUT of the main window → dock the view to a side, using the
      // real dock drag (ghost + drop zones), identical to a dock tab. A plain click
      // still activates; the × still closes.
      tab.addEventListener('pointerdown', function (ev) { startTabDrag(ev, id, tab); });
      strip.appendChild(tab);
    });
  }

  function showActiveOnly() {
    if (!state.active) {
      var content = document.getElementById('viv-content');
      if (content) {
        var act = content.querySelectorAll(':scope > .page.active');
        for (var i = 0; i < act.length; i++) act[i].classList.remove('active');
      }
      render();
      return;
    }
    render();
  }

  // Add a surface to the center and make it active (opening it in the main window).
  function add(id) {
    if (!isPageSurface(id)) return;
    if (state.tabs.indexOf(id) < 0) state.tabs.push(id);
    state.active = id; save();
    activate(id);
  }

  // Make an already-open center surface active (shows its page via the SPA).
  // keepViews: opening a view into the center never swaps the perspective's side
  // views (only a PERSPECTIVE click does that).
  function activate(id) {
    if (state.tabs.indexOf(id) < 0) { add(id); return; }
    state.active = id; save(); render();
    if (typeof global._switchPage === 'function') global._switchPage(id, { keepViews: true });
  }

  // Remove a surface from the center. Last one out → the placeholder.
  function close(id) {
    var i = state.tabs.indexOf(id); if (i < 0) return;
    state.tabs.splice(i, 1);
    if (state.active === id) state.active = state.tabs[i] || state.tabs[i - 1] || null;
    save();
    if (state.active) activate(state.active);
    else showActiveOnly();
  }

  // ── Drag a center tab OUT of the main window → dock it to a side ──────────────
  // The view is materialized as a real VivPanelDock panel (VivSurface.place dock),
  // removed from the center group, then its drag is begun via ctl.beginDrag so the
  // gesture continues with the real dock ghost + drop zones. A move under the
  // threshold is not a drag (the click activates instead).
  var DRAG_THRESH = 6;

  function startTabDrag(ev, id, tab) {
    if (ev.button !== undefined && ev.button !== 0) return;
    if (ev.target && ev.target.closest && ev.target.closest('[data-tab-act]')) return;  // the ×
    var x0 = ev.clientX, y0 = ev.clientY;
    tab._vivDidDrag = false;
    function mv(m) {
      if (Math.hypot(m.clientX - x0, m.clientY - y0) < DRAG_THRESH) return;
      cleanup();
      tab._vivDidDrag = true;
      setTimeout(function () { tab._vivDidDrag = false; }, 0);   // let the swallowed click pass
      dragOut(id, ev);
    }
    function upf() { cleanup(); }
    function cleanup() {
      document.removeEventListener('pointermove', mv);
      document.removeEventListener('pointerup', upf, true);
    }
    document.addEventListener('pointermove', mv);
    document.addEventListener('pointerup', upf, true);
  }

  function dragOut(id, downEv) {
    var VS = global.VivSurface;
    var ctl = null;
    try {
      if (VS && VS.place) VS.place(id, 'dock');
      if (VS && VS.controller) ctl = VS.controller(id);
    } catch (e) { /* dock engine optional */ }
    if (!ctl) { render(); return; }   // could not materialize a dock panel — leave it in the center
    var i = state.tabs.indexOf(id);
    if (i >= 0) {
      state.tabs.splice(i, 1);
      if (state.active === id) state.active = state.tabs[i] || state.tabs[i - 1] || null;
      save();
    }
    if (state.active) { render(); if (typeof global._switchPage === 'function') global._switchPage(state.active, { keepViews: true }); }
    else showActiveOnly();
    // Begin the real dock drag; contain any gesture/relayout error so a hiccup here
    // never leaves the view stranded (it is already docked + open).
    try { if (ctl.beginDrag) ctl.beginDrag(downEv); else if (ctl.open) ctl.open(); } catch (e) { if (ctl.open) { try { ctl.open(); } catch (e2) { /* ignore */ } } }
  }

  // A perspective's default center: a built-in perspective centers its own page;
  // a user-created ("p-…") perspective starts empty (the placeholder).
  function defaultCenterFor(pid) {
    if (pid && pid !== 'default' && isPageSurface(pid)) return { tabs: [pid], active: pid };
    return { tabs: [], active: null };
  }

  // Switch the center to a perspective: load that perspective's own center set
  // (or seed its default), render, and show its active page (or the placeholder).
  // Called by the SPA on a full perspective switch (not a keepViews view-open).
  function setPerspective(pid) {
    curPerspective = pid || 'default';
    var raw = null;
    try { raw = JSON.parse((global.localStorage && localStorage.getItem(KEY())) || 'null'); } catch (e) { /* ignore */ }
    state = null;
    if (raw && Array.isArray(raw.tabs) && raw.tabs.length) {
      var tabs = raw.tabs.filter(isPageSurface);
      if (tabs.length) {
        state = { tabs: tabs, active: tabs.indexOf(raw.active) >= 0 ? raw.active : tabs[0] };
      }
    }
    // Empty / missing / all-stale stored center → the perspective's default. A built-in
    // perspective ALWAYS re-centers its own page here, so it is never stranded on a
    // blank main window — e.g. after its tab was dragged out to a dock in a previous
    // session (a dock panel for a page surface is not rebuilt on load). A user-created
    // perspective legitimately defaults to empty (the placeholder).
    if (!state || !state.tabs.length) state = defaultCenterFor(curPerspective);
    save(); render();
    if (state.active && typeof global._switchPage === 'function') global._switchPage(state.active, { keepViews: true });
    else showActiveOnly();
  }

  // Hook from the SPA: when a page-mode surface becomes active, reflect it as the
  // active center tab (adding it if new). Never re-enters _switchPage.
  function onSwitch(id) {
    if (!isPageSurface(id)) return;
    if (state.tabs.indexOf(id) < 0) state.tabs.push(id);
    state.active = id; save(); render();
  }

  // Seed the center for the starting perspective: prefer the one the SPA set, else
  // infer it from whatever page is already active, else 'default'.
  function initFromDom() {
    var pid = global._currentPerspective;
    if (!pid) {
      var content = document.getElementById('viv-content');
      var act = content && content.querySelector(':scope > .page.active');
      if (act && act.id && act.id.indexOf('page-') === 0) pid = act.id.slice('page-'.length);
    }
    setPerspective(pid || 'default');
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initFromDom);
    else initFromDom();
  }

  global.VivCenterTabs = {
    add: add, activate: activate, close: close, onSwitch: onSwitch, render: render,
    setPerspective: setPerspective, perspective: function () { return curPerspective; },
    has: function (id) { return state.tabs.indexOf(id) >= 0; },
    tabs: function () { return state.tabs.slice(); },
    active: function () { return state.active; },
    _dragOut: dragOut,   // test seam: drag a center tab out to a dock
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = global.VivCenterTabs;
})(typeof window !== 'undefined' ? window : this);
