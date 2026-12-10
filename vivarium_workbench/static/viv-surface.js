// viv-surface.js — one shared renderer for every left-rail tab (registry + deferred
// placement). Each tab registers a descriptor; _init() resolves its effective mode
// (stored override in viv.rail.placement.<ws>, else defaultMode) and calls place().
// place() is a recording stub for now; the page/dock/window transforms land later.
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

  function effectiveMode(desc) {
    var m = load()[desc.id];
    return (m === 'page' || m === 'dock' || m === 'window') ? m : desc.defaultMode;
  }

  function placeOnce(desc) {
    if (placedIds[desc.id]) return;
    placedIds[desc.id] = true;
    try { api.place(desc.id, effectiveMode(desc)); } catch (e) { /* one tab must not break the rail */ }
  }

  function register(desc) {
    if (!desc || !desc.id) return {};
    var i;
    for (i = 0; i < registry.length; i++) if (registry[i].id === desc.id) { registry[i] = desc; break; }
    if (i === registry.length) registry.push(desc);
    if (inited) placeOnce(desc);
    return { id: desc.id };
  }

  function surfaces() { return registry.slice(); }
  function get(id) {
    for (var i = 0; i < registry.length; i++) if (registry[i].id === id) return registry[i];
    return null;
  }

  // Stub: records calls (real transforms land in later tasks).
  function place(id, mode) { api._placed.push([id, mode]); }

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
