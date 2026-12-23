// views-rail.js — list EVERY surface under the rail's VIEWS group.
//
// The six workspace surfaces that also head a Perspective (Investigations,
// Resources, Catalog, Process, Runs DB, Branch) are now ALSO views: this appends
// a View launcher for each into the VIEWS group, so any of them can be opened
// into the current layout's center (as a tab) without switching the whole
// perspective. The icon is cloned from that surface's Perspective rail link, so
// the two stay visually identical and there is one source of truth.
//
// Opening a View here is a VIEW action (VivCenterTabs.add → _switchPage keepViews),
// distinct from clicking its PERSPECTIVE entry, which loads the whole layout.
(function (global) {
  'use strict';

  var VivRailTabs = global.VivRailTabs;
  if (!VivRailTabs && typeof require !== 'undefined') {
    try { VivRailTabs = require('./rail-tabs.js'); } catch (e) { /* browser */ }
  }

  // The workspace-group surfaces that own a center page (Search is page-less).
  function exPerspectiveIds() {
    var tabs = (VivRailTabs && VivRailTabs.TABS) || [];
    return tabs
      .filter(function (t) {
        // A center-page workspace surface, but not Search (page-less) and not one
        // merged into another perspective as a center tab (secondaryOf, e.g. Catalog).
        return t.group === 'workspace' && t.pageSel && t.id !== 'search' && !t.secondaryOf;
      })
      .map(function (t) { return t.id; });
  }

  function labelFor(id) {
    var t = VivRailTabs && VivRailTabs.get ? VivRailTabs.get(id) : null;
    return (t && (t.centerLabel || t.label)) || id;
  }

  function viewsGroup() {
    return document.querySelector('.viv-rail-group[data-rail-group="study-tools"] .viv-rail-dock-group')
        || document.querySelector('.viv-rail-dock-group');
  }

  function openView(id) {
    if (global.VivCenterTabs && global.VivCenterTabs.add) { global.VivCenterTabs.add(id); return; }
    if (typeof global._switchPage === 'function') global._switchPage(id, { keepViews: true });
  }

  function build() {
    var group = viewsGroup();
    if (!group) return;
    exPerspectiveIds().forEach(function (id) {
      if (document.getElementById('viv-view-' + id)) return;      // idempotent
      var a = document.createElement('a');
      a.id = 'viv-view-' + id;
      a.href = '#';
      a.className = 'viv-rail-link viv-rail-view-ex';
      a.setAttribute('role', 'button');
      a.dataset.view = id;
      a.title = labelFor(id);
      // Clone the icon from this surface's Perspective rail link so they match.
      var persp = document.querySelector('.viv-rail-link[data-page="' + id + '"] .viv-rail-link-icon')
               || document.querySelector('#rail-' + id + ' .viv-rail-link-icon');
      var icon = document.createElement('span');
      icon.className = 'viv-rail-link-icon';
      if (persp && persp.innerHTML) icon.innerHTML = persp.innerHTML;
      a.appendChild(icon);
      var lab = document.createElement('span');
      lab.className = 'viv-rail-link-label';
      lab.textContent = labelFor(id);
      a.appendChild(lab);
      a.addEventListener('click', function (e) { if (e && e.preventDefault) e.preventDefault(); openView(id); });
      group.appendChild(a);
    });
    try { if (global.VivRailCustomize && global.VivRailCustomize.refresh) global.VivRailCustomize.refresh(); } catch (e) { /* optional */ }
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build);
    else build();
  }

  global.VivViewsRail = { build: build, exPerspectiveIds: exPerspectiveIds };
  if (typeof module !== 'undefined' && module.exports) module.exports = global.VivViewsRail;
})(typeof window !== 'undefined' ? window : this);
