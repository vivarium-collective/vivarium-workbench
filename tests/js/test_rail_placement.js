// tests/js/test_rail_placement.js — run with: node tests/js/test_rail_placement.js
// rail-placement is a thin per-tab placement STORE (viv.rail.placement.<ws>): persist +
// reload. Actual placement lives in viv-surface (covered by its own tests).
const assert = require('assert');

// --- localStorage stub ---
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
globalThis.window = globalThis;
const P = require('../../vivarium_workbench/static/rail-placement.js');

// --- store round-trip + modeOf default == today ---
globalThis._workspaceName = 'wsA';
assert.strictEqual(P.modeOf('simulations'), 'page', 'default simulations=page (today)');
assert.strictEqual(P.modeOf('studies'), 'dock', 'default studies=dock (today)');
P.save('wsA', { simulations: 'dock' });
assert.strictEqual(P.modeOf('simulations'), 'dock', 'override applies');
assert.strictEqual(P.load('wsB').simulations, undefined, 'per-workspace isolation');
P.reset('wsA');
assert.strictEqual(P.modeOf('simulations'), 'page', 'reset -> default');

// --- setMode persists to the store then reloads (viv-surface applies on next load) ---
let reloaded = false;
globalThis.location = { reload() { reloaded = true; } };
P.setMode('studies', 'page');
assert.deepStrictEqual(JSON.parse(store['viv.rail.placement.wsA']), { studies: 'page' }, 'setMode writes store');
assert.strictEqual(reloaded, true, 'setMode reloads');
assert.strictEqual(P.modeOf('studies'), 'page', 'setMode override visible via modeOf');

// --- the placement engine is gone ---
assert.strictEqual(typeof P.apply, 'undefined', 'apply() removed');

console.log('ok test_rail_placement');
