// tests/js/test_dock_route_switch.js — run with: node tests/js/test_dock_route_switch.js
// Route-aware panel switching: on a hash change to a page that a tool panel is the
// primary tool for, that panel OPENS and the sibling page-panels CLOSE (Investigations
// → Studies, Modules/Process → Registry). A page no panel owns is a no-op — panels are
// left exactly as the user left them, and any tool can still be opened manually. Pop-out
// and mobile are exempt. We drive the real module-level handler with injected entries
// (going through the heavy real make()+DOM is impractical).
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
    key: route || '(routeless)', route, _open: !!open,
    isOpen() { return this._open; },
    open() { this.openCalls = (this.openCalls || 0) + 1; this._open = true; },
    close() { this.closeCalls = (this.closeCalls || 0) + 1; this._open = false; },
  };
}

// The handler is wired to the hashchange event at module load.
assert.strictEqual(listeners.hashchange, VPD._onHashChange, 'hashchange handler is registered');
assert.strictEqual(typeof VPD._onHashChange, 'function', 'handler is exposed for driving');
assert.strictEqual(typeof VPD._routeSwitch, 'function', 'routeSwitch is exposed');

// Panel A is the Investigations tool (Studies), B the Modules tool (Registry).
const A = entry('investigations', true);   // open
const B = entry('modules', false);         // closed

// On #investigations (owned by A): A already open stays open, B stays closed. No churn.
globalThis.location.hash = '#investigations';
VPD._onHashChange(null, [A, B]);
assert.ok(!A.closeCalls, 'A (active-route panel, already open) is not closed');
assert.ok(!B.openCalls, 'B (off-route) is not opened on A\'s page');

// Navigate to #modules (owned by B): B OPENS, A CLOSES.
globalThis.location.hash = '#modules';
VPD._onHashChange(null, [A, B]);
assert.strictEqual(B.openCalls, 1, 'B opens on its own page');
assert.strictEqual(A.closeCalls, 1, 'A closes when you leave its page for another panel\'s page');
assert.ok(!A._open && B._open, 'end state: only B open on #modules');

// Back to #investigations (owned by A): A re-OPENS, B CLOSES.
globalThis.location.hash = '#investigations';
VPD._onHashChange(null, [A, B]);
assert.strictEqual(A.openCalls, 1, 'A re-opens when you return to its page');
assert.strictEqual(B.closeCalls, 1, 'B closes when you leave its page');
assert.ok(A._open && !B._open, 'end state: only A open on #investigations');

// A page NO panel owns (#resources) is a no-op — panels stay as they are.
const C = entry('investigations', true);
const D = entry('modules', true);
globalThis.location.hash = '#resources';
VPD._onHashChange(null, [C, D]);
assert.ok(!C.closeCalls && !D.closeCalls, 'an unowned page does not close either panel');
assert.ok(C._open && D._open, 'both panels left open on an unowned page');

// Idempotent: a second switch on the same owned route changes nothing more.
const E = entry('investigations', false);
const F = entry('modules', true);
globalThis.location.hash = '#modules';
VPD._onHashChange(null, [E, F]);          // F already open, E already closed → no churn
assert.ok(!F.openCalls && !E.closeCalls, 'already-correct state causes no open/close calls');

// Routeless entries are ignored entirely.
const R = entry(null, true);
globalThis.location.hash = '#modules';
VPD._onHashChange(null, [R, entry('modules', false)]);
assert.ok(!R.openCalls && !R.closeCalls, 'a routeless panel is never auto-opened or closed');

// Pop-out and mobile are exempt.
const P = entry('investigations', true);
popout = true; globalThis.location.hash = '#modules';
VPD._onHashChange(null, [P]);
assert.ok(!P.closeCalls, 'no switching in a pop-out window');
popout = false;

const M = entry('investigations', true);
mobile = true;
VPD._onHashChange(null, [M]);
assert.ok(!M.closeCalls, 'no switching on a phone');
mobile = false;

console.log('ok test_dock_route_switch');
