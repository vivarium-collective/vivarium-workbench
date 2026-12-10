// tests/js/test_viv_surface_popout_panel.js — run with: node tests/js/test_viv_surface_popout_panel.js
// In a ?popout=<corePanel> window the surface must STILL dock (non-null ctl): panel-dock's
// initPopout opens it via the module's ctl. Pins that placeOnce does not skip the popout target.
const assert = require('assert');
const store = {};
globalThis.localStorage = { getItem(k) { return k in store ? store[k] : null; }, setItem(k, v) { store[k] = String(v); } };
function node() { return { _l: {}, addEventListener(t, f) { (this._l[t] = this._l[t] || []).push(f); } }; }
const layout = node(), mainEl = node(), panel = node(), launcher = node();
const map = { '.viv-layout': layout, '.viv-main': mainEl, '#studies-link': launcher };
globalThis.document = { readyState: 'complete', body: { classList: { contains: () => false, add() {} } },
  querySelector: (s) => map[s] || null, getElementById: () => null, addEventListener() {} };
globalThis.window = globalThis;
globalThis.location = { hash: '', search: '?popout=studies' };
const made = [];
const ctl = { toggle() {}, open() {}, close() {}, isOpen() { return false; } };
globalThis.VivPanelDock = { make(o) { made.push(o); return ctl; }, popout() {} };
const S = require('../../vivarium_workbench/static/viv-surface.js');
const h = S.register({ id: 'studies', label: 'Studies', el: panel, launcherSel: '#studies-link', defaultMode: 'dock' });
assert.strictEqual(h.ctl, ctl, 'popout target panel is docked on register: ctl non-null');
S._init();
assert.strictEqual(made.length, 1, 'docked exactly once');
console.log('ok test_viv_surface_popout_panel');
