// tests/js/test_rail_tabs.js — run with: node tests/js/test_rail_tabs.js
// The declarative registry of every built-in rail tab: its content element(s),
// default placement mode, and which modes it allows.
const assert = require('assert');
const T = require('../../vivarium_workbench/static/rail-tabs.js');

// Shape: an array of descriptors covering the 7 WORKSPACE + 5 STUDY-TOOL tabs.
assert.ok(Array.isArray(T.TABS), 'TABS is an array');
assert.ok(T.TABS.length >= 12, 'at least 12 tabs described, got ' + T.TABS.length);

// Every descriptor carries the required fields.
T.TABS.forEach(function (t) {
  assert.ok(t.id, 'tab has id');
  assert.ok(t.group === 'workspace' || t.group === 'study-tools', t.id + ' group valid');
  assert.ok(t.railSel, t.id + ' has a rail selector');
  assert.ok(t.defaultMode === 'page' || t.defaultMode === 'dock', t.id + ' defaultMode valid');
  assert.ok(Array.isArray(t.allowedModes) && t.allowedModes.length >= 1, t.id + ' allowedModes');
  t.allowedModes.forEach(function (m) {
    assert.ok(['page', 'dock', 'window'].indexOf(m) >= 0, t.id + ' mode ' + m + ' valid');
  });
});

// WORKSPACE pages default to 'page' (today's behavior) and allow all three modes.
const sim = T.get('simulations');
assert.strictEqual(sim.group, 'workspace', 'simulations is a workspace tab');
assert.strictEqual(sim.defaultMode, 'page', 'simulations defaults to page');
assert.deepStrictEqual(sim.allowedModes, ['page', 'dock', 'window'], 'simulations allows all three');
assert.strictEqual(sim.pageSel, '#page-simulations', 'simulations page element');

// STUDY TOOLS default to 'dock' (today's behavior).
assert.strictEqual(T.get('studies').defaultMode, 'dock', 'studies defaults to dock');
assert.strictEqual(T.get('chat').defaultMode, 'dock', 'chat defaults to dock');

// A heterogeneous tab (studies) has BOTH a page and a panel element declared.
const studies = T.get('studies');
assert.strictEqual(studies.pageSel, '#page-studies', 'studies page element');
assert.strictEqual(studies.panelSel, '#viv-studies-panel', 'studies panel element');

// Search is a ⌘K overlay — placement-exempt (page-only).
assert.deepStrictEqual(T.get('search').allowedModes, ['page'], 'search is page-only');

// code resolves a real panel element so page/window placement isn't a silent no-op.
assert.strictEqual(T.get('code').panelSel, '#viv-code-rail', 'code has a resolvable panel element');

// Lookups.
assert.strictEqual(T.get('nope'), null, 'unknown id -> null');
assert.strictEqual(T.defaultMode('studies'), 'dock', 'defaultMode(studies)');
assert.strictEqual(T.defaultMode('nope'), null, 'defaultMode(unknown) -> null');

console.log('ok test_rail_tabs');
