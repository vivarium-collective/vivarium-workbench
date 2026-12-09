// tests/js/test_dock_tab_detach.js — run with: node tests/js/test_dock_tab_detach.js
// Detach/close helpers: _activeAfterClose, detach of a 3-member group, dissolve at one member,
// and the group-aware lane insert (insertRelativeTo's pure core).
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
const V = globalThis.VivPanelDock;

// _activeAfterClose
const g = { t: ['a', 'b', 'c'], active: 'b' };
assert.strictEqual(V._activeAfterClose(g, 'b'), 'c', 'close active -> right neighbor');
assert.strictEqual(V._activeAfterClose({ t: ['a', 'b', 'c'], active: 'c' }, 'c'), 'b', 'rightmost -> left');
assert.strictEqual(V._activeAfterClose({ t: ['a', 'b', 'c'], active: 'a' }, 'a'), 'b', 'leftmost -> right');
assert.strictEqual(V._activeAfterClose({ t: ['a'], active: 'a' }, 'a'), null, 'single member -> null');
assert.strictEqual(V._activeAfterClose(g, 'zzz'), 'b', 'closing a non-member keeps active');
assert.strictEqual(V._activeAfterClose(g, 'a'), 'b', 'closing a non-active keeps active');

// detach 3 -> 2 -> 1 (dissolve)
localStorage.setItem('viv.dock.order', JSON.stringify({ right: [[{ t: ['a', 'b', 'c'], active: 'b' }]] }));
V._detachFromTab('right', 'b');
let ls = V._sideLanes('right');
assert.deepStrictEqual(ls, [[{ t: ['a', 'c'], active: 'c' }]], 'detached active b -> right neighbor c');
V._detachFromTab('right', 'a');
assert.deepStrictEqual(V._sideLanes('right'), [['c']], 'dissolves to bare key');

// group-aware lane insert
const lanes = () => [['x', { t: ['a', 'b'], active: 'a' }, 'y'], ['z']];
assert.strictEqual(V._laneItemIndex(lanes()[0], 'b'), 1, 'item index of a group member');
assert.strictEqual(V._laneItemIndex(lanes()[0], 'y'), 2);
assert.strictEqual(V._laneItemIndex(lanes()[0], 'nope'), -1);
let r = V._insertKeyRelative(lanes(), 'b', 'n', false);
assert.deepStrictEqual(r[0], ['x', 'n', { t: ['a', 'b'], active: 'a' }, 'y'], 'before the group');
r = V._insertKeyRelative(lanes(), 'a', 'n', true);
assert.deepStrictEqual(r[0], ['x', { t: ['a', 'b'], active: 'a' }, 'n', 'y'], 'after the group');
r = V._insertKeyRelative(lanes(), 'z', 'n', true);
assert.deepStrictEqual(r[1], ['z', 'n'], 'other lane');
r = V._insertKeyRelative(lanes(), 'missing', 'n', true);
assert.deepStrictEqual(r[1], ['z', 'n'], 'unknown relKey -> last lane end');

// same-side edge drop of a grouped member detaches it; ungrouped keeps its slot
localStorage.setItem('viv.dock.order', JSON.stringify({ right: [['x', { t: ['a', 'b', 'c'], active: 'a' }]] }));
V._dropFromAllSides('b', 'right');
assert.deepStrictEqual(V._sideLanes('right'), [['x', { t: ['a', 'c'], active: 'a' }]], 'member pulled from group');
V._dropFromAllSides('x', 'right');
assert.deepStrictEqual(V._sideLanes('right'), [['x', { t: ['a', 'c'], active: 'a' }]], 'ungrouped same-side unchanged');
V._dropFromAllSides('c', 'right');
assert.deepStrictEqual(V._sideLanes('right'), [['x', 'a']], 'group dissolves at one member');
console.log('ok test_dock_tab_detach');
