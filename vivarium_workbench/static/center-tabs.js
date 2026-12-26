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
  function labelFor(id) {
    var t = tabOf(id);
    if (t && (t.centerLabel || t.label)) return t.centerLabel || t.label;
    // Plugin/extension surfaces aren't in the static rail-tabs list; their title
    // lives on the VivSurface descriptor (register({ label: spec.title })).
    try {
      var VS = global.VivSurface;
      var s = VS && VS.get && VS.get(id);
      if (s && (s.centerLabel || s.label)) return s.centerLabel || s.label;
    } catch (e) { /* ignore */ }
    return id;
  }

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

  // ── The center as a dock zone ────────────────────────────────────────────────
  // A PANEL surface (Study/Graph/Chat/…) can be docked into the main window via the
  // engine (VivPanelDock, side 'center'). Those live in the same center strip as the
  // perspective's PAGE surfaces, so the strip is unified: page tabs + center-panel tabs.
  // The engine keys panels by dockKey (chat: key 'ai', id 'chat'); map back to the id.
  function idForKey(key) {
    var T = (VivRailTabs && VivRailTabs.TABS) || [];
    for (var i = 0; i < T.length; i++) if ((T[i].dockKey || T[i].id) === key) return T[i].id;
    return key;
  }
  function centerPanelIds() {
    var D = global.VivPanelDock;
    if (!D || !D.centerKeys) return [];
    try { return D.centerKeys().map(idForKey); } catch (e) { return []; }
  }
  function isCenterPanel(id) { return centerPanelIds().indexOf(id) >= 0; }
  // Every tab in the strip: the perspective's page surfaces first, then any panel docked
  // into the center (order the engine reports), de-duplicated.
  function allIds() {
    var out = state.tabs.slice();
    centerPanelIds().forEach(function (id) { if (out.indexOf(id) < 0) out.push(id); });
    return out;
  }
  function ctlFor(id) {
    var VS = global.VivSurface;
    try { return (VS && VS.controller) ? VS.controller(id) : null; } catch (e) { return null; }
  }

  function stripEl() { return document.getElementById('viv-center-tabs'); }

  // ── Promote a center PAGE's header actions up into the tab strip (right-aligned),
  // so the strip reads as that window's menu bar — the move the Study dock makes when
  // it promotes its actions into its titlebar. Pages opt in via buildPromoted():
  //  • Investigations lift their REAL controls (Back / + Study / Edit / Shortcuts /
  //    Run), which carry rich handlers, and are returned home before any strip wipe.
  //  • The Process/Composite page gets a SYNTHETIC Back (its only promotable action),
  //    since its focus card re-renders — a synthetic button can't be stranded.
  // Returns { left:[...], right:[...] } for the active page, or null. `left` nodes
  // sit at the far LEFT of the strip (a Back control, browser-style); `right` nodes
  // right-align as the window's action cluster.
  function buildPromoted() {
    var pid = state.active;
    if (pid === 'investigations') {
      // Only while an investigation WORKSPACE is open (its detail is shown) — not
      // merely when _currentIset is set (that stays set on the browse list).
      var ws = document.getElementById('iset-workspace');
      if (!(ws && ws.offsetParent !== null)) return null;
      var back = document.getElementById('ws-back');
      var nav = document.querySelector('.inv-header-nav');
      if (!back || !nav) return null;
      // Back on the left; the + Study / Edit / Shortcuts / Run cluster on the right.
      return { left: [back], right: [nav] };
    }
    if (pid === 'study') {
      // Study as a center PAGE tab: lift its REAL action buttons (Back / Edit /
      // Shortcuts / Run / Archive — relocated by study-panel into the dock panel's
      // own, now-hidden, titlebar) up into the strip, so the strip is its menu bar,
      // matching the investigation promotion. Only while a single study is open
      // (syncArchiveBtn drives their display then); the iframe keeps just its status
      // badges. Back on the left, the rest right-aligned.
      var sopen = !!(global.StudyPanel && global.StudyPanel.current && global.StudyPanel.current());
      if (!sopen) return null;
      var sback = document.getElementById('viv-study-back');
      if (!sback) return null;
      // Back + prev/next (shown only when the study has an investigation) on the
      // left, browser-style; Edit / Shortcuts / Run / Archive right-aligned.
      var sleft = [sback].concat(
        ['viv-study-prev', 'viv-study-next']
          .map(function (id) { return document.getElementById(id); })
          .filter(function (el2) { return el2 && el2.style.display !== 'none'; }));
      var sright = ['viv-study-edit', 'viv-study-shortcuts', 'viv-study-run', 'viv-study-archive']
        .map(function (id) { return document.getElementById(id); })
        .filter(function (el2) { return el2 && el2.style.display !== 'none'; });
      return { left: sleft, right: sright };
    }
    if (pid === 'modules') {
      var page = document.getElementById('page-modules');
      if (!(page && page.classList && page.classList.contains('registry-focus'))) return null;
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'viv-center-back';
      btn.innerHTML = '<span aria-hidden="true">\u25c2</span> Back';
      btn.title = 'Back to the full registry';
      btn.addEventListener('click', function () { if (global._registryBrowseAll) global._registryBrowseAll(); });
      return { left: [btn], right: [] };
    }
    return null;
  }
  // Return the investigation's real controls to the in-page bar (only if one is
  // currently in a promoted slot), then remove both slots — synthetic nodes go too.
  function demoteActions() {
    var lslot = document.getElementById('viv-center-actions-left');
    var rslot = document.getElementById('viv-center-actions');
    if (!lslot && !rslot) return;
    var back = document.getElementById('ws-back');
    if (back && back.closest && back.closest('.viv-center-actions')) {   // class matches either slot
      var bar = document.querySelector('.inv-header-bar');
      var nav = document.querySelector('.inv-header-nav');
      var title = document.getElementById('ws-title');
      if (bar) {
        if (title) bar.insertBefore(back, title); else bar.insertBefore(back, bar.firstChild);
        if (nav) bar.appendChild(nav);
      }
    }
    // Return promoted STUDY buttons to the dock panel's titlebar (their home, set by
    // study-panel's relocateStudyActions) before the strip is wiped, else the wipe
    // destroys them.
    var sback = document.getElementById('viv-study-back');
    if (sback && sback.closest && sback.closest('.viv-center-actions')) {
      var tb = document.querySelector('#viv-study-panel .vp-titlebar') || document.getElementById('viv-study-panel');
      if (tb) {
        var sa = tb.querySelector ? (tb.querySelector('.vp-tb-pop') || tb.querySelector('.vp-tb-close')) : null;
        ['viv-study-back', 'viv-study-prev', 'viv-study-next', 'viv-study-edit', 'viv-study-shortcuts', 'viv-study-run', 'viv-study-archive']
          .forEach(function (id) { var e2 = document.getElementById(id); if (e2) tb.insertBefore(e2, sa); });
      }
    }
    if (lslot && lslot.parentNode) lslot.parentNode.removeChild(lslot);
    if (rslot && rslot.parentNode) rslot.parentNode.removeChild(rslot);
  }
  function promoteActions() {
    var built = buildPromoted(); if (!built) return;
    var strip = stripEl(); if (!strip) return;
    var left = built.left || [], right = built.right || [];
    if (left.length) {
      var ls = document.createElement('div');
      ls.id = 'viv-center-actions-left';
      ls.className = 'viv-center-actions viv-center-actions-left';
      left.forEach(function (n) { ls.appendChild(n); });
      strip.insertBefore(ls, strip.firstChild);   // far left, before the tabs
    }
    if (right.length) {
      var rs = document.createElement('div');
      rs.id = 'viv-center-actions';
      rs.className = 'viv-center-actions';
      right.forEach(function (n) { rs.appendChild(n); });
      strip.appendChild(rs);
    }
  }
  // Public: re-sync promotion WITHOUT a full strip re-render (e.g. when an
  // investigation or a composite card opens/closes); render() splits this around its
  // innerHTML wipe.
  function syncPromoted() { demoteActions(); promoteActions(); }

  function render() {
    var strip = stripEl(); if (!strip) return;
    demoteActions();   // return any promoted buttons HOME before the strip is wiped
    var ids = allIds();
    var empty = ids.length === 0;
    document.body.classList.toggle('viv-center-empty', empty);
    // Single source of truth for center visibility: a PANEL tab shows the center stack;
    // a PAGE tab (or the empty placeholder) hides it so the page/placeholder shows.
    var activePanel = !!(state.active && isCenterPanel(state.active) && !isPageSurface(state.active));
    document.body.classList.toggle('viv-center-page-active', !activePanel);
    if (global.VivPanelDock && global.VivPanelDock.setCenterVisible) global.VivPanelDock.setCenterVisible(activePanel);
    strip.innerHTML = '';
    if (empty) { strip.hidden = true; return; }
    strip.hidden = false;
    ids.forEach(function (id) {
      var on = id === state.active;
      var panel = isCenterPanel(id) && !isPageSurface(id);   // a page may be dual-rep; prefer page handling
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
      // Drag the tab OUT of the main window → dock the view to a side, using the real
      // dock drag (ghost + drop zones). A page uses the page→dock bridge (startTabDrag);
      // a center-docked panel is already an engine panel, so begin its native drag.
      if (panel) tab.addEventListener('pointerdown', function (ev) { startPanelTabDrag(ev, id, tab); });
      else tab.addEventListener('pointerdown', function (ev) { startTabDrag(ev, id, tab); });
      strip.appendChild(tab);
    });
    promoteActions();   // lift the active page's actions into the strip (if any)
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

  function engineKeyFor(id) { var t = tabOf(id); return (t && t.dockKey) || id; }

  // Make a center tab active. Two kinds share the strip:
  //  • a PANEL docked into the center → show the center stack with that panel active;
  //  • a PAGE surface → show its page (SPA .page.active) and hide the center stack.
  // keepViews: opening a view into the center never swaps the perspective's side views
  // (only a PERSPECTIVE click does that).
  function activate(id) {
    var D = global.VivPanelDock;
    if (isCenterPanel(id) && !isPageSurface(id)) {
      state.active = id; save();
      if (D && D.activateCenter) D.activateCenter(engineKeyFor(id));
      render();   // render() syncs center visibility (stack shown for a panel tab)
      return;
    }
    if (state.tabs.indexOf(id) < 0) { add(id); return; }
    state.active = id; save();
    render();   // render() syncs center visibility (stack hidden for a page tab)
    if (typeof global._switchPage === 'function') global._switchPage(id, { keepViews: true });
  }

  // Remove a surface from the center. Last one out → the placeholder.
  function close(id) {
    // A center-docked PANEL: close it in the engine (it leaves the center stack). The
    // layout event then re-renders; pick a remaining tab (or the placeholder) here.
    if (isCenterPanel(id) && !isPageSurface(id)) {
      var c = ctlFor(id); if (c && c.close) { try { c.close(); } catch (e) { /* ignore */ } }
      var ids = allIds().filter(function (x) { return x !== id; });
      if (state.active === id) state.active = ids[ids.length - 1] || null;
      save();
      if (state.active) activate(state.active);
      else showActiveOnly();   // render() (via showActiveOnly) hides the stack + shows the placeholder
      return;
    }
    var i = state.tabs.indexOf(id); if (i < 0) return;
    state.tabs.splice(i, 1);
    if (state.active === id) state.active = state.tabs[i] || state.tabs[i - 1] || allIds()[0] || null;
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

  // Drag a center-docked PANEL's tab out of the main window. The panel is already an
  // engine panel, so just begin its native dock drag (ghost + drop zones) — dropping it
  // on a side moves it there; the layout event re-renders the strip without it.
  function startPanelTabDrag(ev, id, tab) {
    if (ev.button !== undefined && ev.button !== 0) return;
    if (ev.target && ev.target.closest && ev.target.closest('[data-tab-act]')) return;
    var x0 = ev.clientX, y0 = ev.clientY;
    tab._vivDidDrag = false;
    function mv(m) {
      if (Math.hypot(m.clientX - x0, m.clientY - y0) < DRAG_THRESH) return;
      cleanup();
      tab._vivDidDrag = true;
      setTimeout(function () { tab._vivDidDrag = false; }, 0);
      var c = ctlFor(id);
      if (c && c.beginDrag) { try { c.beginDrag(ev); } catch (e) { /* ignore */ } }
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
  // The declared "secondary" page surfaces merged into perspective `pid` as extra
  // center tabs. secondaryOf is a parent perspective id, or a LIST of them (e.g.
  // Catalog is secondaryOf both 'resources' and 'modules' → each opens with its own
  // page + a Catalog tab).
  function secondariesFor(pid) {
    var out = [];
    var T = (VivRailTabs && VivRailTabs.TABS) || [];
    T.forEach(function (t) {
      var sec = t.secondaryOf;
      var isSec = Array.isArray(sec) ? (sec.indexOf(pid) >= 0) : (sec === pid);
      if (isSec && isPageSurface(t.id)) out.push(t.id);
    });
    return out;
  }

  function defaultCenterFor(pid) {
    if (pid && pid !== 'default' && isPageSurface(pid)) {
      var tabs = [pid];
      secondariesFor(pid).forEach(function (id) { if (tabs.indexOf(id) < 0) tabs.push(id); });
      return { tabs: tabs, active: pid };
    }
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
      // A BUILT-IN perspective's center must contain its OWN page. If the persisted
      // set lost it — e.g. an earlier investigation-open hijack saved [investigations]
      // over the Resources center, so Resources opened showing only the Investigation —
      // treat the stored center as stale and fall through to the perspective's default
      // (Resources + Catalog) instead of restoring a center built around the wrong page.
      var ownPage = (curPerspective && curPerspective !== 'default' && isPageSurface(curPerspective))
        ? curPerspective : null;
      if (ownPage && tabs.indexOf(ownPage) < 0) tabs = [];
      // Fold in any declared secondary pages (e.g. Catalog) missing from a center
      // saved before the pairing existed — consistent with always re-centering a
      // built-in perspective's own page on load. Skip one the user docked OUT this
      // session (a live dock controller outside the center), so we never resurrect
      // it as a duplicate center tab — the same guard onSwitch() uses.
      if (ownPage && tabs.length) {
        secondariesFor(ownPage).forEach(function (id) {
          if (tabs.indexOf(id) >= 0) return;
          if (ctlFor(id) && !isCenterPanel(id)) return;
          tabs.push(id);
        });
      }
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
    // If this page surface currently lives OUTSIDE the center — the user dragged its
    // tab out to a side dock — activating its page (e.g. opening an investigation while
    // the Investigation view is docked right) must NOT resurrect a center tab for it:
    // its content already shows in the dock, and re-adding it spawned a duplicate center
    // tab and promoted its actions into the center menu bar. ctlFor(id) is its live dock
    // controller; isCenterPanel(id) is false for a side dock (true only for the center).
    if (state.tabs.indexOf(id) < 0 && ctlFor(id) && !isCenterPanel(id)) return;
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

  // A panel docked INTO the center (an explicit user intent — the engine fires
  // viv:center-dock ONLY from dockTo('center')) becomes the active center tab. Kept
  // SEPARATE from the generic layout event so reconcile/restore never steal focus from
  // the page or panel the user is actually looking at (which showed a page as "blank").
  function onCenterDock(ev) {
    var key = ev && ev.detail && ev.detail.key;
    var id = key ? idForKey(key) : null;
    if (id) activate(id);
  }
  // A generic layout change only RECONCILES the strip: re-render to drop a panel that left
  // the center (dragged out / closed), and if the active tab is gone, fall back to a
  // remaining one (or the placeholder). It never promotes a newly-appeared panel.
  function onLayout() {
    var ids = allIds();
    if (state.active && ids.indexOf(state.active) < 0) {
      state.active = ids[ids.length - 1] || null;
      if (state.active) { activate(state.active); return; }
    }
    render();
  }

  if (typeof document !== 'undefined') {
    var _boot = function () {
      initFromDom();
      if (global.addEventListener) {
        global.addEventListener('viv:center-dock', onCenterDock);
        global.addEventListener('viv:panel-layout', onLayout);
      }
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', _boot);
    else _boot();
  }

  global.VivCenterTabs = {
    add: add, activate: activate, close: close, onSwitch: onSwitch, render: render,
    setPerspective: setPerspective, perspective: function () { return curPerspective; },
    syncPromoted: syncPromoted,   // re-sync promoted actions when an investigation opens/closes
    has: function (id) { return state.tabs.indexOf(id) >= 0; },
    tabs: function () { return state.tabs.slice(); },
    active: function () { return state.active; },
    _dragOut: dragOut,   // test seam: drag a center tab out to a dock
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = global.VivCenterTabs;
})(typeof window !== 'undefined' ? window : this);
