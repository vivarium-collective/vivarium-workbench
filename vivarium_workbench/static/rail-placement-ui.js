// rail-placement-ui.js — the Settings "Tabs" panel: ONE unified row per tab that
// merges show/hide (rail-customize) and placement (rail-placement) into a single
// segmented control — the tab's allowed modes (Page / Panel / Window) plus an "Off"
// segment that hides it (it then lives in the rail's "⋯ More" popover). Plugins get
// a simple On / Off (they have no placement). Picking a placement reloads to realize
// it; show/hide is live (no reload).
(function (global) {
  'use strict';

  var VivRailTabs = global.VivRailTabs;
  var VivRailPlacement = global.VivRailPlacement;
  if (typeof require !== 'undefined') {
    try { if (!VivRailTabs) VivRailTabs = require('./rail-tabs.js'); } catch (e) { /* browser */ }
    try { if (!VivRailPlacement) VivRailPlacement = require('./rail-placement.js'); } catch (e) { /* browser */ }
  }

  var MODE_LABEL = { page: 'Page', dock: 'Panel', window: 'Window' };
  function doc() { return global.document || null; }
  function wsName() { return (global._workspaceName) || 'default'; }
  function railEl() { var d = doc(); return d ? (d.querySelector('.viv-rail') || d.getElementById('viv-rail')) : null; }
  function entryIdOf(el, fallback) {
    return (el && (el.id || (el.dataset && (el.dataset.page || el.dataset.plugin)))) || fallback;
  }
  function effectiveMode(tab) {
    var m = VivRailPlacement && VivRailPlacement.modeOf && VivRailPlacement.modeOf(tab.id);
    return (m === 'page' || m === 'dock' || m === 'window') ? m : tab.defaultMode;
  }

  // Build the unified rows into `container` (replacing any prior contents).
  function render(container) {
    var d = doc();
    if (!container || !d || !VivRailTabs || !VivRailPlacement) return;
    var VC = global.VivRailCustomize;
    var ws = wsName();
    var rail = railEl();
    var state = (VC && VC.loadCustomize) ? VC.loadCustomize(ws) : { hidden: [] };
    var hidden = state.hidden || [];
    var keepScroll = container.scrollTop || 0;   // preserve scroll across live re-renders
    container.innerHTML = '';

    function isHidden(id) { return hidden.indexOf(id) >= 0; }
    function writeHidden(id, hide) {
      if (!VC) return;
      var st = VC.loadCustomize(ws); st.hidden = st.hidden || [];
      var at = st.hidden.indexOf(id);
      if (hide && at < 0) st.hidden.push(id);
      else if (!hide && at >= 0) st.hidden.splice(at, 1);
      VC.saveCustomize(ws, st);
      if (rail && VC.applyCustomize) VC.applyCustomize(rail, st);
    }

    function addRow(rowId, label, segs, activeKey, onPick, extra) {
      var r = d.createElement('div'); r.classList.add('viv-tabs-row');
      if (r.setAttribute) r.setAttribute('data-tab', rowId);
      var lab = d.createElement('span'); lab.classList.add('viv-tabs-label'); lab.textContent = label;
      r.appendChild(lab);
      var seg = d.createElement('div'); seg.classList.add('viv-seg');
      segs.forEach(function (s) {
        var b = d.createElement('button');
        b.type = 'button';
        b.classList.add('viv-seg-btn');
        if (s.key === 'off') b.classList.add('viv-seg-off');
        if (s.key === activeKey) b.classList.add('is-active');
        b.setAttribute('data-mode', s.key);
        b.setAttribute('aria-pressed', s.key === activeKey ? 'true' : 'false');
        b.textContent = s.label;
        b.addEventListener('click', function (e) {
          if (e && e.preventDefault) e.preventDefault();
          if (s.key === activeKey) return;
          onPick(s.key);
        });
        seg.appendChild(b);
      });
      r.appendChild(seg);
      if (extra) r.appendChild(extra);
      container.appendChild(r);
    }

    function sectionHead(title) {
      var h = d.createElement('div');
      h.classList.add('viv-tabs-section');
      h.textContent = title;
      container.appendChild(h);
    }

    // One built-in tab row: its allowed placement modes + Off (hide → "⋯ More").
    function tabRow(tab) {
      var el = rail && rail.querySelector && rail.querySelector(tab.railSel);
      var eid = entryIdOf(el, tab.id);
      var hid = isHidden(eid);
      var mode = effectiveMode(tab);
      var active = hid ? 'off' : mode;
      var segs = (tab.allowedModes || ['page']).map(function (m) { return { key: m, label: MODE_LABEL[m] || m }; });
      segs.push({ key: 'off', label: 'Off' });
      addRow(tab.id, tab.label || tab.id, segs, active, function (key) {
        if (key === 'off') { writeHidden(eid, true); render(container); return; }
        if (hid) writeHidden(eid, false);           // un-hide (live)
        if (key !== effectiveMode(tab)) {
          rememberReopen(container);                // re-open the Tabs settings after the reload
          VivRailPlacement.setMode(tab.id, key);    // persists + reloads (applies un-hide too)
        } else {
          render(container);                        // only un-hid, no mode change — refresh live
        }
      });
    }

    // One DOM-only entry row (a view-ex panel or a user perspective): simple On / Off.
    // Off adds viv-rail-hidden → the entry leaves the rail but stays reachable from the
    // "⋯ More" popover (rail-overflow surfaces hidden entries). `extra` is an optional
    // trailing control (e.g. Delete for a user perspective).
    function domRow(el, extra, nameOverride, idOverride) {
      var eid = idOverride || entryIdOf(el, null); if (!eid) return;
      var labelEl = el && el.querySelector && el.querySelector('.viv-rail-link-label, .viv-plugin-row-name');
      var name = nameOverride || (labelEl && labelEl.textContent) || eid;
      var hid = isHidden(eid);
      addRow(eid, name, [{ key: 'on', label: 'On' }, { key: 'off', label: 'Off' }], hid ? 'off' : 'on', function (key) {
        writeHidden(eid, key === 'off');
        render(container);
      }, extra);
    }

    var TABS = VivRailTabs.TABS || [];

    // ── PERSPECTIVES ── the workspace-group tabs (each a perspective/layout) and any
    // user-created perspectives (On / Off, with Delete).
    sectionHead('Perspectives');
    TABS.forEach(function (tab) { if (tab.group === 'workspace') tabRow(tab); });
    var userPersp = rail ? [].slice.call(rail.querySelectorAll('.viv-rail-perspective-user')) : [];
    userPersp.forEach(function (el) {
      var eid = entryIdOf(el, null);
      var del = d.createElement('button');
      del.type = 'button'; del.classList.add('viv-tabs-del'); del.textContent = 'Delete';
      del.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        if (global.VivPerspectiveRail && global.VivPerspectiveRail.removePerspective) global.VivPerspectiveRail.removePerspective(eid);
        render(container);
      });
      domRow(el, del);
    });

    // ── VIEWS ── every surface listed under VIEWS. These are all simple On / Off:
    // On = shown in the rail's VIEWS list, Off = hidden but still reachable from the
    // "⋯ More" popover. Placement (center tab vs. side dock vs. window) is chosen by
    // DRAGGING a view, not here — so this menu is purely which views are visible.
    sectionHead('Views');
    TABS.forEach(function (tab) {
      if (tab.group === 'workspace') return;
      var el = rail && rail.querySelector && rail.querySelector(tab.railSel);
      domRow(el, null, tab.label || tab.id, entryIdOf(el, tab.id));
    });
    var viewEx = rail ? [].slice.call(rail.querySelectorAll('.viv-rail-view-ex')) : [];
    viewEx.forEach(function (el) { domRow(el, null); });

    // ── EXTENSIONS ── plugins (On / Off; no placement).
    var plugins = rail ? [].slice.call(rail.querySelectorAll('.viv-plugin-row')) : [];
    if (plugins.length) {
      sectionHead('Extensions');
      plugins.forEach(function (el) { domRow(el, null); });
    }
    container.scrollTop = keepScroll;
  }

  function byId(id) { var d = doc(); return (d && d.getElementById) ? d.getElementById(id) : null; }

  // A placement pick reloads the page to realize the new mode, which would close
  // the Settings popover. Remember that the Tabs settings were open (+ scroll) so
  // we can re-open them right after the reload — the user keeps changing settings
  // without re-navigating to them each time.
  function rememberReopen(container) {
    try {
      if (!global.sessionStorage) return;
      global.sessionStorage.setItem('viv.reopenTabsSettings', '1');
      global.sessionStorage.setItem('viv.reopenTabsScroll', String((container && container.scrollTop) || 0));
    } catch (e) { /* private mode — reopen simply won't fire */ }
  }
  function reopenTabsSettings(scrollTop) {
    // Open the Settings popover (mirrors _vivToggleSettings' open path).
    var sp = byId('viv-settings-popover'), sbtn = byId('viv-settings-toggle');
    if (sp && sp.hasAttribute && sp.hasAttribute('hidden')) {
      sp.removeAttribute('hidden');
      if (sbtn && sbtn.setAttribute) sbtn.setAttribute('aria-expanded', 'true');
      if (typeof global._vivAnchorSettings === 'function') { try { global._vivAnchorSettings(); } catch (e) { /* ignore */ } }
    }
    // Open the Tabs sub-popover, render, and restore scroll.
    var tp = byId('viv-rail-tabs-pop'), c = byId('viv-rail-tabs-list');
    if (tp) tp.hidden = false;
    if (c) { render(c); if (scrollTop) c.scrollTop = scrollTop; }
  }

  var _inited = false;
  function init() {
    if (!doc()) return;
    var list = byId('viv-rail-tabs-list');
    if (list) render(list);
    if (_inited) return;
    _inited = true;
    // After a placement-change reload, re-open the Tabs settings where we left off.
    try {
      if (global.sessionStorage && global.sessionStorage.getItem('viv.reopenTabsSettings') === '1') {
        global.sessionStorage.removeItem('viv.reopenTabsSettings');
        var _sc = parseInt(global.sessionStorage.getItem('viv.reopenTabsScroll') || '0', 10) || 0;
        global.sessionStorage.removeItem('viv.reopenTabsScroll');
        setTimeout(function () { try { reopenTabsSettings(_sc); } catch (e) { /* ignore */ } }, 160);
      }
    } catch (e) { /* ignore */ }
    var trigger = byId('viv-rail-tabs-trigger');
    if (trigger && trigger.addEventListener) {
      trigger.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        var pop = byId('viv-rail-tabs-pop');
        var c = byId('viv-rail-tabs-list');
        if (pop) { pop.hidden = !pop.hidden; if (!pop.hidden && c) render(c); }
        else if (c) render(c);
      });
    }
    var reset = byId('viv-rail-tabs-reset');
    if (reset && reset.addEventListener) {
      reset.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        var ws = wsName();
        var VC = global.VivRailCustomize;
        if (VC && VC.resetCustomize) VC.resetCustomize(ws);
        if (VivRailPlacement && VivRailPlacement.reset) VivRailPlacement.reset(ws);
        var rail = railEl();
        if (rail && VC && VC.applyCustomize) VC.applyCustomize(rail, VC.loadCustomize(ws));
        // Placement reset needs a reload to realize; it also re-renders the list.
        try { global.location.reload(); } catch (_e) { var c = byId('viv-rail-tabs-list'); if (c) render(c); }
      });
    }
  }

  var api = { render: render, init: init };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivRailPlacementUI = api;

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
})(typeof window !== 'undefined' ? window : globalThis);
