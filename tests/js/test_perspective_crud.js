// tests/js/test_perspective_crud.js — run with: node tests/js/test_perspective_crud.js
// Unit: user-created perspectives (the "+ new perspective" store) in
// perspective-views.js — create, list, resolve views, toggle, unique ids, delete.
const assert = require('assert');

const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
const PV = require('../../vivarium_workbench/static/perspective-views.js');

// 1) create → stable "p-<slug>" id + label
const p = PV.createPerspective('My Setup');
assert.strictEqual(p.id, 'p-my-setup');
assert.strictEqual(p.label, 'My Setup');
assert.ok(PV.isPerspective(p.id) && PV.isCustom(p.id));
assert.strictEqual(PV.perspectiveLabel(p.id), 'My Setup');

// 2) listed among user perspectives; a built-in is NOT custom
assert.deepStrictEqual(PV.userPerspectives(), [{ id: 'p-my-setup', label: 'My Setup' }]);
assert.ok(PV.isPerspective('investigations') && !PV.isCustom('investigations'));

// 3) a new perspective starts EMPTY (no side views)
assert.deepStrictEqual(PV.viewsFor(p.id), []);

// 4) toggling a view persists onto the custom perspective
PV.toggleView(p.id, 'studies', true);
assert.deepStrictEqual(PV.viewsFor(p.id), ['studies']);
PV.toggleView(p.id, 'studies', false);
assert.deepStrictEqual(PV.viewsFor(p.id), []);

// 5) a duplicate label gets a unique id
const p2 = PV.createPerspective('My Setup');
assert.strictEqual(p2.id, 'p-my-setup-2');

// 6) delete removes it and it is no longer a perspective
PV.removePerspective(p.id);
assert.ok(!PV.isPerspective(p.id) && !PV.isCustom(p.id));
assert.deepStrictEqual(PV.userPerspectives().map((x) => x.id), ['p-my-setup-2']);

console.log('test_perspective_crud.js: all assertions passed');
