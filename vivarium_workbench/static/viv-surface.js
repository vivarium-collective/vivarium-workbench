// viv-surface.js — one shared renderer for every left-rail tab (registry + deferred
// placement). Each tab registers a descriptor; _init() resolves its effective mode
// (stored override in viv.rail.placement.<ws>, else defaultMode) and calls place().
// place(id,'page') and place(id,'dock') are real; window still record into _placed until their tasks land.
(function (global) {
  'use strict';

  var KEY = function (ws) { return 'viv.rail.placement.' + (ws || 'default'); };
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function wsName() { return (global._workspaceName) || 'default'; }
  function load() {
    var raw = lsGet(KEY(wsName()));
    if (!raw) return {};
    try { var o = JSON.parse(raw); return (o && typeof o === 'object') ? o : {}; }
    catch (e) { return {}; }
  }

  var registry = [];
  var inited = false;
  var placedIds = {};
  var handles = {};

  function effectiveMode(desc) {
    var m = load()[desc.id];
    return (m === 'page' || m === 'dock' || m === 'window') ? m : desc.defaultMode;
  }

  function placeOnce(desc) {
    if (placedIds[desc.id]) return;
    placedIds[desc.id] = true;
    try { api.place(desc.id, effectiveMode(desc)); } catch (e) { if (global.console && console.warn) console.warn('VivSurface.place failed for ' + desc.id, e); }
  }

  function register(desc) {
    if (!desc || !desc.id) return {};
    var i;
    for (i = 0; i < registry.length; i++) if (registry[i].id === desc.id) { registry[i] = desc; break; }
    if (i === registry.length) registry.push(desc);
    var h = handles[desc.id] || (handles[desc.id] = { id: desc.id, ctl: null });
    if (inited) placeOnce(desc);
    return h;
  }

  function surfaces() { return registry.slice(); }
  function get(id) {
    for (var i = 0; i < registry.length; i++) if (registry[i].id === id) return registry[i];
    return null;
  }

  function resolveEl(desc) {
    if (desc.el) return desc.el;
    return desc.elSelector ? document.querySelector(desc.elSelector) : null;
  }

  // mode "page": make the surface a real .page section in #viv-content (generalizes
  // plugin-loader.makePageView to an existing element) and wire its rail launcher.
  function placePage(desc) {
    var id = desc.id;
    var el = resolveEl(desc);
    if (el) {
      var inPlace = typeof el.id === 'string' && el.id.indexOf('page-') === 0;
      if (!inPlace) {
        el.id = 'page-' + id;
        if (el.classList) { el.classList.add('page'); el.classList.remove('vp-has-titlebar'); }
        var tbs = el.querySelectorAll ? el.querySelectorAll('.vp-titlebar') : [];
        for (var i = 0; i < tbs.length; i++) if (tbs[i].parentNode) tbs[i].parentNode.removeChild(tbs[i]);
        var content = document.getElementById('viv-content') || document.querySelector('.viv-content');
        if (content && content.appendChild) content.appendChild(el);
      }
      if (el.dataset) el.dataset.page = id;
      if (el.setAttribute) el.setAttribute('data-page', id);
    }
    var pages = (global.__vivPluginPages = global.__vivPluginPages || []);
    if (pages.indexOf(id) < 0) pages.push(id);
    var sel = desc.launcherSel || desc.railSel;
    var a = sel ? document.querySelector(sel) : null;
    if (a) {
      if (a.classList) a.classList.add('menu-link');
      if (a.dataset) a.dataset.page = id;
      if (a.setAttribute) { a.setAttribute('data-page', id); a.setAttribute('href', '#' + id); }
      if (!a._vivSurfaceNavBound) {
        a._vivSurfaceNavBound = true;
        a.addEventListener('click', function (e) {
          if (e && e.preventDefault) e.preventDefault();
          try { global.location.hash = '#' + id; } catch (x) { /* ignore */ }
          if (typeof global._switchPage === 'function') global._switchPage(id);
        });
      }
    }
  }

  // mode "dock": wrap the element as a VivPanelDock panel; the rail launcher toggles it.
  function placeDock(desc) {
    var el = resolveEl(desc);
    var Dock = global.VivPanelDock;
    if (!el || !Dock || typeof Dock.make !== 'function') return;
    var id = desc.id;
    var h = handles[id] || (handles[id] = { id: id, ctl: null });
    var sel = desc.launcherSel || desc.railSel;
    var a = sel ? document.querySelector(sel) : null;
    var ctl = Dock.make({
      panel: el,
      layout: document.querySelector('.viv-layout'),
      mainEl: document.querySelector('.viv-main'),
      key: id,
      label: desc.label,
      launcher: a,
      resizeHandle: desc.resizeHandle,
      docks: ['left', 'right', 'bottom', 'top'],
      defaultDock: desc.side || 'left',
      popout: desc.popout || function () { Dock.popout(id); },
      onOpen: desc.build
    });
    h.ctl = ctl;
    if (a && ctl && !a._vivSurfaceDockBound) {
      a._vivSurfaceDockBound = true;
      a.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        if (h.ctl && h.ctl.toggle) h.ctl.toggle();
      });
    }
  }

  function place(id, mode) {
    api._placed.push([id, mode]); // always recorded (dock/window transforms land later)
    if (mode === 'page') {
      var desc = get(id);
      if (desc) placePage(desc);
    } else if (mode === 'dock') {
      var d = get(id);
      if (d) placeDock(d);
    }
  }

  function _init() {
    if (inited) return;
    inited = true;
    registry.slice().forEach(placeOnce);
  }

  var api = { register: register, surfaces: surfaces, get: get, place: place, _init: _init, _placed: [] };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivSurface = api;

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', _init);
    else _init();
  }
})(typeof window !== 'undefined' ? window : globalThis);
