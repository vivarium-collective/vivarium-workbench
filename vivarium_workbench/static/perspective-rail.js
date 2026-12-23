// perspective-rail.js — render user-created PERSPECTIVES in the rail and wire the
// "+ new perspective" action.
//
// Built-in perspectives are in the template; this adds a rail row per user-created
// perspective (VivPerspectiveViews custom store) and binds the + button in the
// PERSPECTIVES head. A new perspective starts EMPTY — switching to it shows the
// placeholder (no center view, no side views); as the user opens views into it the
// arrangement persists with that perspective.
(function (global) {
  'use strict';

  var PV = global.VivPerspectiveViews;
  if (!PV && typeof require !== 'undefined') {
    try { PV = require('./perspective-views.js'); } catch (e) { /* browser */ }
  }

  // Generic "layout" glyph for a user perspective (a framed pane split).
  var ICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" class="viv-rail-link-svg"><rect x="3" y="4.5" width="18" height="15" rx="1.6"/><path d="M9 4.5v15M3 9.5h6"/></svg>';

  function perspNav() {
    return document.querySelector('.viv-rail-group[data-rail-group="workspace"] .viv-rail-section[role="tablist"]')
        || document.querySelector('.viv-rail-group[data-rail-group="workspace"] nav');
  }

  function switchTo(id) {
    try { global.location.hash = '#' + id; } catch (e) { /* ignore */ }
    if (typeof global._switchPage === 'function') global._switchPage(id);
  }

  function renderList() {
    var nav = perspNav();
    if (!nav || !PV || !PV.userPerspectives) return;
    Array.prototype.slice.call(nav.querySelectorAll('.viv-rail-perspective-user'))
      .forEach(function (n) { if (n.remove) n.remove(); });
    PV.userPerspectives().forEach(function (p) {
      var a = document.createElement('a');
      a.href = '#' + p.id;
      a.className = 'viv-rail-link menu-link viv-rail-perspective-user';
      a.dataset.page = p.id;
      a.title = p.label;
      var icon = document.createElement('span'); icon.className = 'viv-rail-link-icon'; icon.innerHTML = ICON;
      a.appendChild(icon);
      var lab = document.createElement('span'); lab.className = 'viv-rail-link-label'; lab.textContent = p.label;
      a.appendChild(lab);
      var del = document.createElement('button');
      del.type = 'button'; del.className = 'viv-rail-perspective-del';
      del.title = 'Delete perspective'; del.setAttribute('aria-label', 'Delete ' + p.label);
      del.textContent = '\u00d7';
      del.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); removeOne(p.id); });
      a.appendChild(del);
      a.addEventListener('click', function (e) { e.preventDefault(); switchTo(p.id); });
      nav.appendChild(a);
    });
    try { if (global.VivRailCustomize && global.VivRailCustomize.refresh) global.VivRailCustomize.refresh(); } catch (e) { /* optional */ }
  }

  function newPerspective() {
    if (!PV || !PV.createPerspective) return;
    var label = 'New perspective';
    try { label = global.prompt('Name the new perspective:', 'New perspective'); } catch (e) { /* no prompt */ }
    if (label === null) return;                        // cancelled
    label = String(label == null ? '' : label).trim();
    if (!label) return;
    var p = PV.createPerspective(label);
    renderList();
    switchTo(p.id);
  }

  function removeOne(id) {
    if (!PV || !PV.removePerspective) return;
    PV.removePerspective(id);
    try { localStorage.removeItem('viv.center.tabs.' + (global._workspaceName || 'default') + '.' + id); } catch (e) { /* ignore */ }
    renderList();
    if (global._currentPerspective === id) {
      switchTo((PV.PERSPECTIVES && PV.PERSPECTIVES[0]) || 'investigations');
    }
  }

  function wire() {
    var plus = document.getElementById('viv-new-perspective');
    if (plus && !plus._vivBound) {
      plus._vivBound = true;
      plus.addEventListener('click', function (e) { e.preventDefault(); newPerspective(); });
    }
    renderList();
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire);
    else wire();
  }

  global.VivPerspectiveRail = { newPerspective: newPerspective, renderList: renderList, removePerspective: removeOne };
  if (typeof module !== 'undefined' && module.exports) module.exports = global.VivPerspectiveRail;
})(typeof window !== 'undefined' ? window : this);
