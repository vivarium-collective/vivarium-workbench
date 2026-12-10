// rail-placement-ui.js — the Settings "Tabs" section: one row per built-in tab with a
// Page / Panel / Window segmented control, reflecting (and setting) its placement mode.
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

  // Build the rows into `container` (replacing any prior contents).
  function render(container) {
    var d = doc();
    if (!container || !d || !VivRailTabs || !VivRailPlacement) return;
    container.innerHTML = '';
    VivRailTabs.TABS.forEach(function (tab) {
      var active = VivRailPlacement.modeOf(tab.id);
      var row = d.createElement('div');
      row.classList.add('viv-rail-placement-row');
      row.setAttribute('data-tab', tab.id);

      var label = d.createElement('span');
      label.classList.add('viv-rail-placement-label');
      label.textContent = tab.label || tab.id;
      row.appendChild(label);

      var seg = d.createElement('div');
      seg.classList.add('viv-seg');
      (tab.allowedModes || ['page']).forEach(function (mode) {
        var btn = d.createElement('button');
        btn.type = 'button';
        btn.classList.add('viv-seg-btn');
        btn.setAttribute('data-mode', mode);
        btn.setAttribute('aria-pressed', mode === active ? 'true' : 'false');
        btn.textContent = MODE_LABEL[mode] || mode;
        btn.addEventListener('click', function (e) {
          if (e && e.preventDefault) e.preventDefault();
          if (mode === VivRailPlacement.modeOf(tab.id)) return;   // already there
          VivRailPlacement.setMode(tab.id, mode);                 // persists + reloads
        });
        seg.appendChild(btn);
      });
      row.appendChild(seg);
      container.appendChild(row);
    });
  }

  function byId(id) { var d = doc(); return (d && d.getElementById) ? d.getElementById(id) : null; }

  var _inited = false;
  function init() {
    if (!doc()) return;
    var list = byId('viv-rail-placement-list');
    if (list) render(list);
    if (_inited) return;
    _inited = true;
    // The "Placement…" button in Settings toggles the placement popover and (re)renders
    // it, so the active segments always reflect the current per-workspace placement.
    var trigger = byId('viv-rail-placement-trigger');
    if (trigger && trigger.addEventListener) {
      trigger.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        var pop = byId('viv-rail-placement-pop');
        var c = byId('viv-rail-placement-list');
        if (pop) { pop.hidden = !pop.hidden; if (!pop.hidden && c) render(c); }
        else if (c) render(c);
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
