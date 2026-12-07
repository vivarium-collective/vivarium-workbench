// viv-context.js — the current workbench context ({run, study, investigation}) as a
// tiny observable store. Plugin panels read it via panelContext (plugin-loader.js).
//
// Derived from the same sources the SPA already uses, never a new one:
//   run            #run-<id> in the hash (study-detail.js _applyRunHash), or ?run= in the hash
//   study          /studies/<slug> in the path, or ?study= in the hash
//   investigation  ?investigation= in the hash
// Recomputed on hashchange; set(partial) overrides explicitly (e.g. on run selection).
(function (global) {
  'use strict';

  var state = {};
  var subs = [];

  function hashParams() {
    var out = {};
    var h = '';
    try { h = (global.location && global.location.hash) || ''; } catch (e) { return out; }
    var q = h.indexOf('?');
    if (q >= 0) {
      h.slice(q + 1).split('&').forEach(function (kv) {
        var i = kv.indexOf('=');
        if (i > 0) { try { out[kv.slice(0, i)] = decodeURIComponent(kv.slice(i + 1)); } catch (e) { /* skip */ } }
      });
    }
    if (h.indexOf('#run-') === 0) out.run = out.run || h.slice(5).split('?')[0];
    return out;
  }

  function derive() {
    var p = hashParams();
    var next = {};
    var m = null;
    try { m = /\/studies\/([^\/?#]+)/.exec((global.location && global.location.pathname) || ''); } catch (e) { /* none */ }
    var study = (m && decodeURIComponent(m[1])) || p.study;
    if (p.run) next.run = p.run;
    if (study) next.study = study;
    if (p.investigation) next.investigation = p.investigation;
    return next;
  }

  function same(a, b) {
    var ka = Object.keys(a), kb = Object.keys(b);
    return ka.length === kb.length && ka.every(function (k) { return a[k] === b[k]; });
  }

  function emit() {
    var snap = get();
    subs.slice().forEach(function (cb) { try { cb(snap); } catch (e) { /* a subscriber must not break others */ } });
  }

  function replace(next) {
    if (same(state, next)) return;
    state = next;
    emit();
  }

  function get() {
    var o = {};
    Object.keys(state).forEach(function (k) { o[k] = state[k]; });
    return o;
  }

  function set(partial) {
    var next = get();
    Object.keys(partial || {}).forEach(function (k) {
      if (partial[k] == null || partial[k] === '') delete next[k]; else next[k] = partial[k];
    });
    replace(next);
  }

  function onChange(cb) {
    subs.push(cb);
    return function () { var i = subs.indexOf(cb); if (i >= 0) subs.splice(i, 1); };
  }

  state = derive();
  if (typeof global.addEventListener === 'function') {
    global.addEventListener('hashchange', function () { replace(derive()); });
  }

  global.VivContext = { get: get, set: set, onChange: onChange };
})(typeof window !== 'undefined' ? window : globalThis);
