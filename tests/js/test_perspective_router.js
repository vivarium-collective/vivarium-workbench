// tests/js/test_perspective_router.js — run with: node tests/js/test_perspective_router.js
// The reconcile CORE of perspective-router: given a perspective's wanted view-set
// and the currently-open views, decide which to open and which to close. (The DOM /
// panel-dock wiring around it is verified against the live server.)
const assert = require('assert');

// localStorage + window stubs so perspective-views.js (required transitively) loads.
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
globalThis.window = globalThis;
const T = require('../../vivarium_workbench/static/rail-tabs.js');
globalThis.VivRailTabs = T;
globalThis.VivPerspectiveViews = require('../../vivarium_workbench/static/perspective-views.js');
const R = require('../../vivarium_workbench/static/perspective-router.js');

// Superset wanted vs partially-open: open the missing, close the stray.
assert.deepStrictEqual(
  R.plan(['registry', 'code'], ['studies', 'registry']),
  { open: ['code'], close: ['studies'] },
  'open the missing wanted view, close the one not in the set');

// Empty perspective closes everything open (full-window), opens nothing.
assert.deepStrictEqual(
  R.plan([], ['studies', 'registry']),
  { open: [], close: ['studies', 'registry'] },
  'empty perspective → close all open views');

// Nothing open, one wanted → open it, close nothing.
assert.deepStrictEqual(
  R.plan(['studies'], []),
  { open: ['studies'], close: [] },
  'open the wanted view from a clean slate');

// Already in the wanted state → a no-op plan (no churn / flicker).
assert.deepStrictEqual(
  R.plan(['registry', 'code'], ['code', 'registry']),
  { open: [], close: [] },
  'already-correct state is a no-op');

// Garbage ids in either list are ignored (only real VIEWS are planned over).
assert.deepStrictEqual(
  R.plan(['registry', 'bogus'], ['nope']),
  { open: ['registry'], close: [] },
  'unknown ids are not planned');

console.log('ok test_perspective_router');
