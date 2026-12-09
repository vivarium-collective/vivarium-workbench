// tests/js/test_dock_default_seed.js — run with: node tests/js/test_dock_default_seed.js
// First-load default: with no prior panel state, panel-dock seeds Registry + Studies as a single
// open tab group on the left (so the two core browse tools start merged and open).
const assert = require('assert');
const store = {};               // empty = a fresh browser / after "Reset panel layout"
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
globalThis.document = { createElement() { return {}; }, body: {} };
globalThis.addEventListener = () => {};
require('../../vivarium_workbench/static/panel-dock.js');   // seed runs at load

assert.strictEqual(store['viv.studies.open'], '1', 'studies open by default');
assert.strictEqual(store['viv.registry.open'], '1', 'registry open by default');
assert.strictEqual(store['viv.studies.dock'], 'left', 'studies docked left');
assert.strictEqual(store['viv.registry.dock'], 'left', 'registry docked left');
const order = JSON.parse(store['viv.dock.order']);
assert.deepStrictEqual(order, { left: [{ t: ['studies', 'registry'], active: 'studies' }] },
  'registry + studies seeded as one left tab group');
assert.strictEqual(store['viv.panels.seed.v1'], '1', 'seed sentinel set');
console.log('ok test_dock_default_seed');
