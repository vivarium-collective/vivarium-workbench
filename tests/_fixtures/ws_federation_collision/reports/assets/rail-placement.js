// rail-placement.js — thin per-tab placement STORE: persist a tab's mode override
// (page | dock | window) in viv.rail.placement.<ws> and reload.
//
// It places nothing. viv-surface resolves each surface's effective mode (stored override
// ?? registry default, same store key) and places it on register/_init, so setMode()
// just persists then reloads and viv-surface applies the new mode on the next load.
// The customize UI (rail-placement-ui.js) uses only modeOf() and setMode().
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

  function setMode(id, mode) {
    var st = load(wsName());
    st[id] = mode;
    save(wsName(), st);
    try { if (global.location && global.location.reload) global.location.reload(); } catch (e) { /* no-op */ }
  }

  var api = { load: load, save: save, reset: reset, modeOf: modeOf, setMode: setMode };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivRailPlacement = api;
})(typeof window !== 'undefined' ? window : globalThis);
