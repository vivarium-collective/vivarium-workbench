// tests/js/test_dock_seed_preserves_existing.js — run with: node tests/js/test_dock_seed_preserves_existing.js
// The default seed must NEVER overwrite a user's existing layout: if a dock order is already
// stored (a returning user), panel-dock sets the seed sentinel but leaves the layout untouched.
const assert = require('assert');
const store = {
  // Simulate a returning user: the one-time migrations already ran, and they have their own order.
  'viv.panels.reset.v1': '1',
  'viv.panels.reset.v2': '1',
  'viv.dock.order': JSON.stringify({ right: [['studies']] }),
  'viv.studies.open': '0',
};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
globalThis.document = { createElement() { return {}; }, body: {} };
globalThis.addEventListener = () => {};
require('../../vivarium_workbench/static/panel-dock.js');   // seed runs at load

assert.strictEqual(store['viv.dock.order'], JSON.stringify({ right: [['studies']] }),
  'existing dock order is preserved, not overwritten by the seed');
assert.strictEqual(store['viv.studies.open'], '0', 'existing open state preserved');
assert.strictEqual(store['viv.panels.seed.v1'], '1', 'seed sentinel still set so it never re-runs');
console.log('ok test_dock_seed_preserves_existing');
