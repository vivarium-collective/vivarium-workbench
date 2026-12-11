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

    function addRow(rowId, label, segs, activeKey, onPick) {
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
      container.appendChild(r);
    }

    // Built-in tabs: [allowed placement modes] + Off.
    VivRailTabs.TABS.forEach(function (tab) {
      var el = rail && rail.querySelector && rail.querySelector(tab.railSel);
      var eid = entryIdOf(el, tab.id);
      var hid = isHidden(eid);
      var mode = effectiveMode(tab);
      var active = hid ? 'off' : mode;
      var segs = (tab.allowedModes || ['page']).map(function (m) { return { key: m, label: MODE_LABEL[m] || m }; });
      segs.push({ key: 'off', label: 'Off' });
      addRow(tab.id, tab.label || tab.id, segs, active, function (key) {
        if (key === 'off') { writeHidden(eid, true); render(container); return; }
        // A placement pick: ensure the tab is visible, then set the mode.
        if (hid) writeHidden(eid, false);           // un-hide (live)
        if (key !== effectiveMode(tab)) {
          rememberReopen(container);                // re-open the Tabs settings after the reload
          VivRailPlacement.setMode(tab.id, key);    // persists + reloads (applies un-hide too)
        } else {
          render(container);                        // only un-hid, no mode change — refresh live
        }
      });
    });

    // Plugins (EXTENSIONS rows) have no placement — a simple On / Off.
    var plugins = rail ? [].slice.call(rail.querySelectorAll('.viv-plugin-row')) : [];
    plugins.forEach(function (el) {
      var eid = entryIdOf(el, null); if (!eid) return;
      var labelEl = el.querySelector && el.querySelector('.viv-plugin-row-name, .viv-rail-link-label');
      var name = (labelEl && labelEl.textContent) || eid;
      var hid = isHidden(eid);
      addRow(eid, name, [{ key: 'on', label: 'On' }, { key: 'off', label: 'Off' }], hid ? 'off' : 'on', function (key) {
        writeHidden(eid, key === 'off');
        render(container);
      });
    });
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
