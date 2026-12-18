// tests/js/test_dock_main_floor.js — run with: node tests/js/test_dock_main_floor.js
// The main surface (.viv-main) must never be fully covered by its docked panels.
// Two opposing docks (e.g. Studies left + Study right) could each take up to ~88%
// of the window, summing past 100% and collapsing the flex-grow main column to
// zero — leaving no way back to it. `_fitDocks` is the pure guard: given the two
// opposing dock sizes it shrinks them (proportionally) so the main surface always
// keeps at least MAIN_MIN pixels — a collapsed bar the user can click to expand.
const assert = require('assert');
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
globalThis.document = { createElement() { return {}; }, body: {} };
globalThis.addEventListener = () => {};
require('../../vivarium_workbench/static/panel-dock.js');

const fit = globalThis.VivPanelDock._fitDocks;
assert.strictEqual(typeof fit, 'function', '_fitDocks is exposed');

// 1. Under budget → unchanged.
let r = fit(300, 300, 1600, 44);
assert.deepStrictEqual(r, { a: 300, b: 300 }, 'sizes that fit are left untouched');

// 2. One zero side (only one panel open) under budget → unchanged.
assert.deepStrictEqual(fit(1200, 0, 1600, 44), { a: 1200, b: 0 }, 'single wide dock under budget stays');

// 3. Both sides maxed (the reported bug: ~88% each) → scaled so main keeps MAIN_MIN.
r = fit(1408, 1408, 1600, 44);   // 0.88*1600 each = 2816, way over
assert.ok(r.a + r.b <= 1600 - 44, 'left+right leave the main floor');
assert.ok(r.a > 0 && r.b > 0, 'both panels keep a positive width');
assert.strictEqual(r.a, r.b, 'equal demands scale to equal widths');

// 4. Over budget, asymmetric → proportional (the bigger stays bigger).
r = fit(1000, 400, 1600, 44);    // sum 1400 <= 1556 budget → actually fits
assert.deepStrictEqual(r, { a: 1000, b: 400 }, '1000+400 fits a 1600 window');
r = fit(1200, 600, 1600, 44);    // sum 1800 > 1556 → scale down, ratio 2:1 kept
assert.ok(r.a + r.b <= 1556, 'scaled under budget');
assert.ok(Math.abs(r.a / r.b - 2) < 0.05, 'the 2:1 ratio is preserved');

// 5. Zero sides → zero (no panels reserve nothing).
assert.deepStrictEqual(fit(0, 0, 1600, 44), { a: 0, b: 0 }, 'no docks reserve nothing');

// 6. Degenerate: a window narrower than the floor never returns negatives.
r = fit(500, 500, 40, 44);
assert.ok(r.a >= 0 && r.b >= 0, 'never negative even when the window is tiny');

console.log('ok test_dock_main_floor');
