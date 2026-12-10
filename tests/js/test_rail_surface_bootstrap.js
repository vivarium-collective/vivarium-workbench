// tests/js/test_rail_surface_bootstrap.js — run with: node tests/js/test_rail_surface_bootstrap.js
const assert = require('assert');
const store = {};
globalThis.localStorage = { getItem(k) { return k in store ? store[k] : null; }, setItem(k, v) { store[k] = String(v); }, removeItem(k) { delete store[k]; } };
globalThis.location = { hash: '' };
globalThis._workspaceName = 'wsA';

function el(id, parent) {
  const attrs = {}; const cls = new Set();
  const n = { id: id || '', dataset: {}, parentNode: parent || null, children: [], _l: {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    setAttribute(k, v) { attrs[k] = v; }, getAttribute(k) { return attrs[k] || null; }, removeAttribute(k) { delete attrs[k]; },
    addEventListener(t, f) { (n._l[t] = n._l[t] || []).push(f); },
    click() { (n._l.click || []).forEach((f) => f({ preventDefault() {} })); },
    querySelectorAll() { return []; }, appendChild(c) { c.parentNode = n; n.children.push(c); } };
  return n;
}
const content = el('viv-content');
const pRes = el('page-resources', content), pMkt = el('page-market', content);
const lRes = el('rail-resources'), lMkt = el('rail-market');
const byId = { 'page-resources': pRes, 'page-market': pMkt, 'viv-content': content, 'rail-resources': lRes, 'rail-market': lMkt };
globalThis.document = {
  body: el('body'),
  getElementById: (i) => byId[i] || null,
  querySelector(sel) { return byId[sel.replace(/^#/, '')] || null; },
};

const calls = []; // _switchPage invocations
globalThis._switchPage = (id) => calls.push(id);
// simulate the SPA's pre-bound handler (walkthrough.js)
lRes.addEventListener('click', () => globalThis._switchPage('resources'));

const S = require('../../vivarium_workbench/static/viv-surface.js');
const B = require('../../vivarium_workbench/static/rail-surface-bootstrap.js');
const fake = { TABS: [
  { id: 'resources', group: 'workspace', pageSel: '#page-resources', railSel: '#rail-resources', label: 'Resources', defaultMode: 'page', allowedModes: ['page', 'dock', 'window'] },
  { id: 'market', group: 'workspace', pageSel: '#page-market', railSel: '#rail-market', label: 'Catalog', defaultMode: 'page', allowedModes: ['page', 'dock', 'window'] },
  { id: 'search', group: 'workspace', pageSel: null, railSel: '#rail-search', label: 'Search', defaultMode: 'page', allowedModes: ['page'] },
  { id: 'studies', group: 'study-tools', pageSel: '#page-studies', railSel: '#viv-studies-toggle', label: 'Studies', defaultMode: 'dock', allowedModes: ['page', 'dock', 'window'] },
] };
assert.strictEqual(B.bootstrap(fake, S), 2);
const ids = S.surfaces().map((d) => d.id);
assert(ids.includes('resources') && ids.includes('market'));
assert(!ids.includes('search') && !ids.includes('studies') && !ids.includes('cycle'), 'only workspace pages');
S.surfaces().forEach((d) => { assert.strictEqual(d.defaultMode, 'page'); assert.strictEqual(d.group, 'workspace'); });
assert.strictEqual(S.get('resources').launcherSel, '#rail-resources');

// default: inert
S._init();
assert.strictEqual(pRes.parentNode, content, 'page not moved');
assert.strictEqual(lRes._l.click.length, 1, 'no second click handler');
assert.strictEqual(lMkt._l.click, undefined, 'launcher without handler gets none');
lRes.click();
assert.deepStrictEqual(calls, ['resources'], '_switchPage fires exactly once');

// overrides
function run(mode) {
  const sub = [];
  const orig = S.place;
  S.place = (id, m) => { sub.push([id, m]); };
  store['viv.rail.placement.wsA'] = JSON.stringify({ resources: mode });
  // re-run init on a fresh module instance
  delete require.cache[require.resolve('../../vivarium_workbench/static/viv-surface.js')];
  const S2 = require('../../vivarium_workbench/static/viv-surface.js');
  const placed = [];
  S2.place = (id, m) => placed.push([id, m]);
  B.bootstrap(fake, S2);
  S2._init();
  S.place = orig;
  return placed;
}
let placed = run('dock');
assert.deepStrictEqual(placed.find((p) => p[0] === 'resources'), ['resources', 'dock']);
assert.deepStrictEqual(placed.find((p) => p[0] === 'market'), ['market', 'page']);
placed = run('window');
assert.deepStrictEqual(placed.find((p) => p[0] === 'resources'), ['resources', 'window']);
console.log('ok test_rail_surface_bootstrap');
