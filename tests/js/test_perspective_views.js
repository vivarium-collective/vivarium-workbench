// tests/js/test_perspective_views.js — run with: node tests/js/test_perspective_views.js
// perspective-views is the per-perspective VIEW-SET store + resolver: which VIEWS
// (study-tools dock panels) are open for each PERSPECTIVE (a full-window workspace
// page). Three layers resolve to the effective set:
//   user-local (localStorage) ?? workspace-shared (injected) ?? built-in default.
const assert = require('assert');

// --- localStorage stub ---
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
globalThis.window = globalThis;
// perspective-views derives its PERSPECTIVE / VIEW id lists from the rail-tabs registry.
const T = require('../../vivarium_workbench/static/rail-tabs.js');
globalThis.VivRailTabs = T;
const PV = require('../../vivarium_workbench/static/perspective-views.js');

globalThis._workspaceName = 'wsA';

// --- the id sets are derived from the registry (single source of truth) ---
// PERSPECTIVES = workspace-group tabs that own a center page (search is page-less →
// excluded; market = Catalog is merged into Resources as a center tab → excluded).
assert.deepStrictEqual(
  PV.PERSPECTIVES,
  ['investigations', 'resources', 'modules', 'simulations', 'github'],
  'PERSPECTIVES derived from the workspace group (search + merged secondaries excluded)');
// VIEWS = the study-tools group.
assert.deepStrictEqual(
  PV.VIEWS,
  ['studies', 'study', 'graph', 'registry', 'cycle', 'chat', 'code'],
  'VIEWS derived from the study-tools group');
assert.strictEqual(PV.isPerspective('modules'), true, 'modules is a perspective');
assert.strictEqual(PV.isPerspective('search'), false, 'search is not a perspective');
assert.strictEqual(PV.isView('registry'), true, 'registry is a view');
assert.strictEqual(PV.isView('modules'), false, 'modules is not a view');

// --- built-in defaults (the approved map) apply with empty storage ---
assert.deepStrictEqual(PV.viewsFor('investigations'), ['studies', 'study', 'graph'], 'Investigate → Studies + Study + Graph');
assert.deepStrictEqual(PV.viewsFor('modules'), ['registry'], 'Process → Registry (docked left) + Composite in main');
assert.deepStrictEqual(PV.viewsFor('resources'), [], 'Resources → none (Resources + Catalog are center tabs)');
assert.deepStrictEqual(PV.viewsFor('simulations'), [], 'Runs DB → none');
assert.deepStrictEqual(PV.viewsFor('github'), [], 'Branch → none');
// isOpen is the per-(perspective,view) read the router/toggles use.
assert.strictEqual(PV.isOpen('modules', 'registry'), true, 'registry open in Process by default');
assert.strictEqual(PV.isOpen('modules', 'studies'), false, 'studies closed in Process by default');

// --- a result is a copy, never the live default array (mutating it must not poison) ---
PV.viewsFor('modules').push('chat');
assert.deepStrictEqual(PV.viewsFor('modules'), ['registry'], 'default array is not aliased');

// --- user-local override wins over the default, per workspace ---
PV.setViewsFor('resources', ['chat']);
assert.deepStrictEqual(PV.viewsFor('resources'), ['chat'], 'user override applies');
assert.deepStrictEqual(JSON.parse(store['viv.perspective.views.wsA']).resources, ['chat'],
  'override persisted under the per-workspace key');
globalThis._workspaceName = 'wsB';
assert.deepStrictEqual(PV.viewsFor('resources'), [], 'per-workspace isolation (wsB unaffected)');
globalThis._workspaceName = 'wsA';

// --- toggleView mutates only the one perspective's set, order-stable, de-duped ---
PV.toggleView('github', 'registry', true);
PV.toggleView('github', 'studies', true);
assert.deepStrictEqual(PV.viewsFor('github'), ['registry', 'studies'], 'toggles add in order');
PV.toggleView('github', 'registry', true);   // idempotent on
assert.deepStrictEqual(PV.viewsFor('github'), ['registry', 'studies'], 'toggle on is idempotent');
PV.toggleView('github', 'registry', false);
assert.deepStrictEqual(PV.viewsFor('github'), ['studies'], 'toggle off removes');
assert.strictEqual(PV.isOpen('github', 'studies'), true, 'isOpen reflects the user set');

// --- workspace-shared layer sits BELOW user-local, ABOVE the built-in default ---
PV.setShared({ simulations: ['registry'], investigations: ['chat'] });
assert.deepStrictEqual(PV.viewsFor('simulations'), ['registry'],
  'shared overrides the built-in default when there is no user override');
assert.deepStrictEqual(PV.viewsFor('investigations'), ['chat'],
  'shared overrides the built-in default (Investigate)');
PV.setViewsFor('simulations', ['code']);
assert.deepStrictEqual(PV.viewsFor('simulations'), ['code'],
  'user-local still wins over shared');
// A perspective the shared map does not mention falls through to the built-in default.
assert.deepStrictEqual(PV.viewsFor('modules'), ['registry'],
  'shared map silent on a perspective → built-in default');

// --- resetViewsFor clears the user-local override, falling back through the layers ---
PV.resetViewsFor('simulations');
assert.deepStrictEqual(PV.viewsFor('simulations'), ['registry'], 'reset → shared layer');

// --- unknown ids are safe ---
assert.deepStrictEqual(PV.viewsFor('nope'), [], 'unknown perspective → []');
assert.strictEqual(PV.isOpen('nope', 'registry'), false, 'unknown perspective isOpen false');

console.log('ok test_perspective_views');
