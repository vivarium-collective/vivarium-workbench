// rail-placement.js — per-tab placement: render a built-in tab as a center Page, a
// docked Panel, or a popped-out Window, overriding its default.
//
// The controller is an OVERRIDE LAYER over today's layout: apply() transforms only the
// tabs whose stored mode differs from their registry default, leaving every other tab
// to the existing per-module VivPanelDock wiring (studies-panel.js, chat.js, …). So an
// empty store reproduces today's rail exactly (zero-change default), and default tabs
// are never double-wired.
//
// setMode() persists then reloads: VivPanelDock.make() has no un-make, so rather than a
// fragile live teardown we re-run apply() on a fresh DOM after a reload. State persists
// in viv.rail.placement.<ws>, so the reload is seamless.
//
// Mode realization:
//   page   — the tab's content is a center .page[data-page]; the rail entry navigates.
//            (If the tab has only a panel, the panel element is relocated into a page
//             wrapper and its dock chrome stripped.)
//   dock   — the tab's content element is wrapped by VivPanelDock.make(), docked; the
//            rail entry is a toggle.
//   window — same wrapping, then VivPanelDock.popout(id) (the existing pop-out path).
(function (global) {
  'use strict';

  var VivRailTabs = global.VivRailTabs;
  if (!VivRailTabs && typeof require !== 'undefined') {
    try { VivRailTabs = require('./rail-tabs.js'); } catch (e) { /* browser */ }
  }

  var KEY = function (ws) { return 'viv.rail.placement.' + (ws || 'default'); };
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  function lsDel(k) { try { localStorage.removeItem(k); } catch (e) { /* private mode */ } }
  function wsName() { return (global._workspaceName) || 'default'; }

  function load(ws) {
    var raw = lsGet(KEY(ws));
    if (!raw) return {};
    try { var o = JSON.parse(raw); return (o && typeof o === 'object') ? o : {}; }
    catch (e) { return {}; }
  }
  function save(ws, state) { lsSet(KEY(ws), JSON.stringify(state || {})); }
  function reset(ws) { lsDel(KEY(ws)); }

  // Effective mode = stored override ?? registry default. Null for an unknown tab.
  function modeOf(id) {
    var def = VivRailTabs ? VivRailTabs.defaultMode(id) : null;
    if (def == null) return null;
    var st = load(wsName());
    var m = st[id];
    return (m === 'page' || m === 'dock' || m === 'window') ? m : def;
  }

  function doc() { return global.document || null; }
  function q(sel) { var d = doc(); return (d && sel && d.querySelector) ? d.querySelector(sel) : null; }

  function setRailAsPageLink(entry, id) {
    if (!entry) return;
    if (entry.classList) entry.classList.add('menu-link');
    if (entry.setAttribute) { entry.setAttribute('data-page', id); entry.setAttribute('role', 'link'); entry.removeAttribute('aria-pressed'); }
    if (entry.dataset) entry.dataset.page = id;
    if (!entry._railNavBound && entry.addEventListener) {
      entry._railNavBound = true;
      entry.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        try { global.location.hash = '#' + id; } catch (err) { /* no-op */ }
      });
    }
  }

  function setRailAsToggle(entry, id, handle) {
    if (!entry) return;
    if (entry.classList) entry.classList.remove('menu-link');
    if (entry.removeAttribute) entry.removeAttribute('data-page');
    if (entry.dataset) delete entry.dataset.page;
    if (entry.setAttribute) { entry.setAttribute('role', 'button'); entry.setAttribute('aria-pressed', 'false'); }
    if (!entry._railToggleBound && entry.addEventListener) {
      entry._railToggleBound = true;
      entry.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        if (handle && handle.toggle) handle.toggle();
        else if (handle && handle.open) handle.open();
      });
    }
  }

  // Wrap `elem` as a docked VivPanelDock panel once (guard on .vp-has-titlebar), and —
  // for window mode — pop it out. Returns the dock handle (or null).
  function ensureDocked(elem, tab, mode) {
    var dock = global.VivPanelDock;
    if (!elem || !dock || typeof dock.make !== 'function') return null;
    var handle = elem._vivPlacementHandle || null;
    var wrapped = elem.classList && elem.classList.contains('vp-has-titlebar');
    if (!wrapped) {
      // Detach from the SPA so the router never shows it as a page.
      if (elem.classList) { elem.classList.remove('page'); elem.classList.remove('active'); }
      if (elem.removeAttribute) elem.removeAttribute('data-page');
      handle = dock.make({
        panel: elem, key: tab.id, label: tab.label,
        layout: q('.viv-layout'), mainEl: q('.viv-main'),
        docks: ['left', 'right', 'bottom', 'top'], defaultDock: 'right',
        popout: function () { if (typeof dock.popout === 'function') dock.popout(tab.id); },
      });
      elem._vivPlacementHandle = handle;
    }
    if (mode === 'window' && typeof dock.popout === 'function') dock.popout(tab.id);
    else if (handle && handle.open) handle.open();
    return handle;
  }

  // Relocate a panel-only tab's element into a center .page wrapper and strip its dock
  // chrome, so it renders as a page.
  function makePageFromPanel(panelEl, id, mainEl) {
    var d = doc();
    if (!panelEl || !d) return;
    var tb = panelEl.querySelector && panelEl.querySelector('.vp-titlebar');
    if (tb && panelEl.removeChild) panelEl.removeChild(tb);
    if (panelEl.classList) { panelEl.classList.remove('vp-has-titlebar'); panelEl.classList.add('page'); panelEl.classList.add('active'); }
    if (panelEl.setAttribute) panelEl.setAttribute('data-page', id);
    if (panelEl.dataset) panelEl.dataset.page = id;
    panelEl.hidden = false;
    if (mainEl && mainEl.appendChild && panelEl.parentNode !== mainEl) mainEl.appendChild(panelEl);
  }

  function applyOne(tab, mode) {
    var pageEl = tab.pageSel ? q(tab.pageSel) : null;
    var panelEl = tab.panelSel ? q(tab.panelSel) : null;
    var entry = q(tab.railSel);
    var mainEl = q('.viv-main');
    if (mode === 'page') {
      if (pageEl) {
        // Already a page; just make the rail entry navigate, and close the panel twin.
        if (panelEl && panelEl._vivPlacementHandle && panelEl._vivPlacementHandle.close) panelEl._vivPlacementHandle.close();
        setRailAsPageLink(entry, tab.id);
      } else if (panelEl) {
        makePageFromPanel(panelEl, tab.id, mainEl);
        setRailAsPageLink(entry, tab.id);
      }
    } else { // dock or window
      var target = panelEl || pageEl;
      var handle = ensureDocked(target, tab, mode);
      setRailAsToggle(entry, tab.id, handle);
    }
  }

  // Transform only the tabs whose effective mode differs from their default.
  function apply(rail) {
    if (!VivRailTabs || !doc()) return;
    VivRailTabs.TABS.forEach(function (tab) {
      var def = tab.defaultMode;
      var mode = modeOf(tab.id);
      if (mode == null || mode === def) return;              // default → existing wiring stands
      if (tab.allowedModes.indexOf(mode) < 0) return;         // guard a stale/invalid override
      try { applyOne(tab, mode); } catch (e) { /* one tab must not break the rail */ }
    });
  }

  function setMode(id, mode) {
    var st = load(wsName());
    st[id] = mode;
    save(wsName(), st);
    try { if (global.location && global.location.reload) global.location.reload(); } catch (e) { apply(); }
  }

  var api = { load: load, save: save, reset: reset, modeOf: modeOf, apply: apply, setMode: setMode };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivRailPlacement = api;

  // Apply once at load. Deferred a tick so the per-tab panel modules (studies-panel.js,
  // chat.js, …) have wired their panels first — a dock→page override needs their chrome
  // present to strip. Harmless when no overrides exist (apply is a no-op on defaults).
  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    var run = function () { setTimeout(function () { try { apply(); } catch (e) { /* ignore */ } }, 0); };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
    else run();
  }
})(typeof window !== 'undefined' ? window : globalThis);
