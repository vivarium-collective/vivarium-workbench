// rail-customize.js — per-workspace customization of the left rail: show/hide and
// reorder entries within each group, plus the EXTENSIONS "⋯ More" overflow split.
// Pure state functions (loadCustomize / saveCustomize / applyCustomize /
// computeOverflow / resetCustomize) carry the logic; a small popover UI drives them.
//
// Invariants:
//  - ANY entry can be hidden or reordered, WORKSPACE pages included. Nothing is
//    stranded: a hidden item returns via "Reset sidebar", and items that merely
//    don't fit the viewport spill into the "⋯ More" box (rail-overflow.js). The
//    brand, Settings gear, and More button live outside the customizable groups,
//    so the user can always re-open Customize and Reset.
//  - State is per-workspace, keyed viv.rail.customize.<ws>, so one workspace's layout
//    doesn't bleed into another (localStorage is shared across github.io/<repo>/ sites).
(function (global) {
  'use strict';

  var HIDDEN_CLASS = 'viv-rail-hidden';
  // Rail entries we can show/hide/reorder: the dock-toggle / page links (.viv-rail-link)
  // and plugin rows (.viv-plugin-row). NOT bare .menu-link affordances like the
  // EXTENSIONS [+] (a .viv-rail-ext-add menu-link) — those aren't customizable items,
  // and including them put a stray "market" entry in the popover (twice, with the old
  // catalog hint link). WORKSPACE page links are .viv-rail-link too, and ARE now
  // customizable (hide/reorder) along with every other entry.
  var ENTRY_SEL = '.viv-rail-link, .viv-plugin-row';
  var KEY = function (ws) { return 'viv.rail.customize.' + (ws || 'default'); };

  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  function lsDel(k) { try { localStorage.removeItem(k); } catch (e) { /* private mode */ } }

  function loadCustomize(ws) {
    var raw = lsGet(KEY(ws));
    var out = { order: {}, hidden: [] };
    if (!raw) return out;
    try {
      var o = JSON.parse(raw);
      if (o && typeof o === 'object') {
        out.order = (o.order && typeof o.order === 'object') ? o.order : {};
        out.hidden = Array.isArray(o.hidden) ? o.hidden : [];
      }
    } catch (e) { /* corrupt → defaults */ }
    return out;
  }

  function saveCustomize(ws, state) {
    state = state || { order: {}, hidden: [] };
    lsSet(KEY(ws), JSON.stringify({ order: state.order || {}, hidden: state.hidden || [] }));
  }

  function resetCustomize(ws) { lsDel(KEY(ws)); }

  function entryId(el) {
    return el.id || (el.dataset && (el.dataset.page || el.dataset.plugin)) || null;
  }

  // Reorder within each group and hide the listed entries (workspace entries excepted).
  function applyCustomize(railEl, state) {
    if (!railEl || !railEl.querySelectorAll) return;
    state = state || { order: {}, hidden: [] };
    var hidden = state.hidden || [];
    var order = state.order || {};
    var groups = railEl.querySelectorAll('[data-rail-group]');
    for (var gi = 0; gi < groups.length; gi++) {
      var g = groups[gi];
      var group = g.dataset ? g.dataset.railGroup : null;
      var entries = g.querySelectorAll(ENTRY_SEL);
      var i, el, id;
      for (i = 0; i < entries.length; i++) {
        el = entries[i]; id = entryId(el);
        if (!el.classList) continue;
        var hide = id != null && hidden.indexOf(id) >= 0;
        if (hide) el.classList.add(HIDDEN_CLASS); else el.classList.remove(HIDDEN_CLASS);
      }
      var ord = order[group];
      if (ord && ord.length) {
        for (var oi = 0; oi < ord.length; oi++) {
          for (i = 0; i < entries.length; i++) {
            if (entryId(entries[i]) === ord[oi]) {
              var p = entries[i].parentNode;
              if (p && p.appendChild) p.appendChild(entries[i]);   // move to current tail → final order = ord
            }
          }
        }
      }
    }
  }

  // Split a list into the first maxVisible and the overflow remainder.
  function computeOverflow(entries, maxVisible) {
    entries = entries || [];
    if (!(maxVisible >= 0) || entries.length <= maxVisible) return { visible: entries.slice(), hidden: [] };
    return { visible: entries.slice(0, maxVisible), hidden: entries.slice(maxVisible) };
  }

  // ── UI ──────────────────────────────────────────────────────────────────────
  function wsName() { return (global._workspaceName) || 'default'; }
  function railEl() { return (global.document && (document.querySelector('.viv-rail') || document.getElementById('viv-rail'))) || null; }
  function qs(sel) { return global.document && document.querySelector(sel); }

  // Overflow for EXTENSIONS: beyond MAX_EXT rows, surplus rows move under a
  // "⋯ More (n)" disclosure so a plugin-heavy rail stays compact.
  var MAX_EXT = 6;
  function applyExtensionsOverflow() {
    var ext = qs('#viv-rail-extensions');
    var more = qs('#viv-rail-ext-more');
    if (!ext || !more || !ext.querySelectorAll) return;
    var rows = [].slice.call(ext.querySelectorAll('.viv-plugin-row'));
    var split = computeOverflow(rows, MAX_EXT);
    split.visible.forEach(function (r) { if (r.classList) r.classList.remove('viv-rail-ext-overflowed'); });
    split.hidden.forEach(function (r) { if (r.classList) r.classList.add('viv-rail-ext-overflowed'); });
    if (split.hidden.length) {
      more.hidden = false;
      var label = more.querySelector ? more.querySelector('.viv-rail-ext-more-label') : null;
      if (label) label.textContent = '⋯ More (' + split.hidden.length + ')';
    } else {
      more.hidden = true;
    }
  }

  function closePopover() {
    var pop = qs('#viv-rail-customize-pop');
    if (pop) pop.hidden = true;
  }

  // Build the show/hide/reorder list and bind it.
  function openCustomizePopover() {
    var pop = qs('#viv-rail-customize-pop');
    var rail = railEl();
    if (!pop || !rail || !global.document) return;
    var state = loadCustomize(wsName());
    var list = pop.querySelector('.viv-rail-customize-list');
    if (!list) return;
    list.innerHTML = '';
    var groups = rail.querySelectorAll('[data-rail-group]');
    for (var gi = 0; gi < groups.length; gi++) {
      var g = groups[gi];
      var entries = [].slice.call(g.querySelectorAll(ENTRY_SEL));
      entries.forEach(function (el) {
        var id = entryId(el); if (!id) return;
        var labelEl = el.querySelector && el.querySelector('.viv-rail-link-label, .viv-plugin-row-name');
        var name = (labelEl && labelEl.textContent) || id;
        var row = document.createElement('label');
        row.className = 'viv-rail-customize-item';
        var cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = (state.hidden || []).indexOf(id) < 0;
        cb.addEventListener('change', function () {
          var st = loadCustomize(wsName());
          st.hidden = st.hidden || [];
          var at = st.hidden.indexOf(id);
          if (cb.checked && at >= 0) st.hidden.splice(at, 1);
          else if (!cb.checked && at < 0) st.hidden.push(id);
          saveCustomize(wsName(), st);
          applyCustomize(rail, st);
        });
        var span = document.createElement('span');
        span.textContent = name;
        row.appendChild(cb); row.appendChild(span);
        list.appendChild(row);
      });
    }
    pop.hidden = false;
  }

  // Re-apply the saved layout + overflow without re-binding listeners. Safe to call
  // repeatedly (e.g. after plugins add rows).
  function refresh() {
    var rail = railEl();
    if (rail) applyCustomize(rail, loadCustomize(wsName()));
    applyExtensionsOverflow();
  }

  var _inited = false;
  function init() {
    if (!global.document) return;
    refresh();
    if (_inited) return;                                     // bind the controls once
    _inited = true;
    var trigger = qs('#viv-rail-customize-trigger');
    if (trigger && trigger.addEventListener) {
      trigger.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        var pop = qs('#viv-rail-customize-pop');
        if (pop && !pop.hidden) { closePopover(); return; }
        openCustomizePopover();
      });
    }
    var reset = qs('#viv-rail-customize-reset');
    if (reset && reset.addEventListener) {
      reset.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        resetCustomize(wsName());
        var r = railEl(); if (r) applyCustomize(r, loadCustomize(wsName()));
        openCustomizePopover();                              // refresh the checkboxes
      });
    }
    var more = qs('#viv-rail-ext-more');
    if (more && more.addEventListener) {
      more.addEventListener('click', function () {
        var ext = qs('#viv-rail-extensions');
        if (ext && ext.classList) ext.classList.toggle('viv-rail-ext-show-overflow');
      });
    }
  }

  var api = {
    loadCustomize: loadCustomize, saveCustomize: saveCustomize, resetCustomize: resetCustomize,
    applyCustomize: applyCustomize, computeOverflow: computeOverflow,
    applyExtensionsOverflow: applyExtensionsOverflow, refresh: refresh, init: init,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivRailCustomize = api;

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
})(typeof window !== 'undefined' ? window : globalThis);
