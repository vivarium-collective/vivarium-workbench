// tests/js/test_dock_autocollapse.js — run with: node tests/js/test_dock_autocollapse.js
// Route-aware auto-collapse: on a hash change, a route-bound panel that is open and
// expanded but NOT on the current route collapses (marked auto-collapsed); when its
// route is active again it re-expands. Gated off by viv.rail.autocollapse='0' and
// skipped in pop-out / mobile. We drive the real module-level handler with injected
// panel entries (going through the heavy real make()+VivChatCore+DOM is impractical).
const assert = require('assert');

// --- global stubs, installed BEFORE requiring the module ---
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
let popout = false;       // body.viv-popout?
let mobile = false;       // max-width:640px?
globalThis.document = { body: { classList: { contains: (c) => popout && c === 'viv-popout' } } };
globalThis.matchMedia = () => ({ matches: mobile });
globalThis.location = { hash: '#investigations' };
const listeners = {};
globalThis.addEventListener = (type, fn) => { listeners[type] = fn; };

const mod = require('../../vivarium_workbench/static/panel-dock.js');
const VPD = globalThis.VivPanelDock;

function entry(route, open) {
  return {
    key: route, route, autoCollapsed: false, _open: open, _collapsed: false,
    isOpen() { return this._open; },
    isCollapsed() { return this._collapsed; },
    collapse() { this.collapseCalls = (this.collapseCalls || 0) + 1; this._collapsed = true; },
    expand() { this.expandCalls = (this.expandCalls || 0) + 1; this._collapsed = false; },
  };
}

// The handler is wired to the hashchange event at module load.
assert.strictEqual(listeners.hashchange, VPD._onHashChange, 'hashchange handler is registered');
assert.strictEqual(typeof VPD._onHashChange, 'function', 'handler is exposed for driving');

// Panel A bound to #investigations (open, expanded); panel B bound to #modules but closed.
let A = entry('investigations', true);
let B = entry('modules', false);

// On #investigations: A is on the active route → untouched; B is closed → untouched.
globalThis.location.hash = '#investigations';
VPD._onHashChange(null, [A, B]);
assert.ok(!A.collapseCalls && !A._collapsed, 'A not collapsed while its route is active');
assert.ok(!B.collapseCalls, 'closed B never collapses');

// Navigate to #modules: A is open+expanded and off-route → collapse + mark auto.
globalThis.location.hash = '#modules';
VPD._onHashChange(null, [A, B]);
assert.strictEqual(A.collapseCalls, 1, 'A collapses when its route goes inactive');
assert.strictEqual(A.autoCollapsed, true, 'A is marked auto-collapsed');

// Back to #investigations: A was auto-collapsed → re-expand + clear the mark.
globalThis.location.hash = '#investigations';
VPD._onHashChange(null, [A, B]);
assert.strictEqual(A.expandCalls, 1, 'A re-expands when its route is active again');
assert.strictEqual(A.autoCollapsed, false, 'auto mark cleared after re-expand');

// A panel the USER collapsed (autoCollapsed false) is NOT auto-expanded on return.
const M = entry('investigations', true); M._collapsed = true;  // manually collapsed
globalThis.location.hash = '#investigations';
VPD._onHashChange(null, [M]);
assert.ok(!M.expandCalls, 'a manually-collapsed panel is left alone');

// Setting off → no collapse at all.
store['viv.rail.autocollapse'] = '0';
const A2 = entry('investigations', true);
globalThis.location.hash = '#modules';
VPD._onHashChange(null, [A2]);
assert.ok(!A2.collapseCalls, 'no collapse when the setting is off');
delete store['viv.rail.autocollapse'];

// Pop-out and mobile are exempt.
const A3 = entry('investigations', true);
popout = true; globalThis.location.hash = '#modules';
VPD._onHashChange(null, [A3]);
assert.ok(!A3.collapseCalls, 'no collapse in a pop-out window');
popout = false;

const A4 = entry('investigations', true);
mobile = true;
VPD._onHashChange(null, [A4]);
assert.ok(!A4.collapseCalls, 'no collapse on a phone');
mobile = false;

console.log('ok test_dock_autocollapse');
