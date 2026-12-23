// tests/js/test_rail_customize.js — run with: node tests/js/test_rail_customize.js
// Sidebar customize: per-workspace show/hide/reorder of rail entries, with WORKSPACE
// pages un-hideable, plus the EXTENSIONS overflow split. Pure functions tested with a
// tiny DOM stub (only the selectors applyCustomize uses are implemented).
const assert = require('assert');

const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};

// --- minimal element/rail stub ---
function elem(opts) {
  opts = opts || {};
  const classes = new Set(String(opts.className || '').split(/\s+/).filter(Boolean));
  const el = {
    id: opts.id || '', dataset: opts.dataset || {}, className: opts.className || '',
    children: [], parentNode: null,
    classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
    appendChild(c) { c.parentNode = this; const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); this.children.push(c); return c; },
    querySelectorAll(sel) { return matchAll(this, sel); },
  };
  return el;
}
function walk(node, acc) { (node.children || []).forEach((c) => { acc.push(c); walk(c, acc); }); return acc; }
function matches(el, sel) {
  sel = sel.trim();
  if (sel === '[data-rail-group]') return el.dataset && el.dataset.railGroup != null;
  return sel.split(',').map((s) => s.trim()).some((p) => p[0] === '.' && el.classList.contains(p.slice(1)));
}
function matchAll(root, sel) { return walk(root, []).filter((el) => matches(el, sel)); }

function buildRailStub() {
  const rail = elem({});
  const ws = elem({ dataset: { railGroup: 'workspace' } });
  ws.appendChild(elem({ dataset: { page: 'resources' }, className: 'viv-rail-link menu-link' }));
  const st = elem({ dataset: { railGroup: 'study-tools' } });
  st.appendChild(elem({ id: 'viv-cycle-toggle', className: 'viv-rail-link' }));
  // EXTENSIONS group: the [+] add affordance (a .menu-link with data-page=market) must
  // NOT count as a customizable entry (it was showing up — twice — in the popover), but
  // a real plugin row must.
  const ext = elem({ dataset: { railGroup: 'extensions' } });
  ext.appendChild(elem({ dataset: { page: 'market' }, className: 'viv-rail-ext-add menu-link' }));
  ext.appendChild(elem({ dataset: { plugin: 'demo' }, className: 'viv-plugin-row' }));
  rail.appendChild(ws); rail.appendChild(st); rail.appendChild(ext);
  return rail;
}
function isVisible(rail, id) {
  const all = rail.querySelectorAll('.viv-rail-link, .menu-link, .viv-plugin-row');
  for (let i = 0; i < all.length; i++) {
    const el = all[i]; const k = el.id || el.dataset.page || el.dataset.plugin;
    if (k === id) return !el.classList.contains('viv-rail-hidden');
  }
  return false;
}

const C = require('../../vivarium_workbench/static/rail-customize.js');

// per-workspace isolation. A workspace with no saved state gets the built-in
// DEFAULT_HIDDEN (Registry + Code launchers hidden from the VIEWS menu); A's own
// override (viv-cycle-toggle) must not leak into B.
const DEFAULT_HIDDEN = [
  'viv-registry-toggle', 'viv-code-toggle',
  'viv-view-investigations', 'viv-view-resources', 'viv-view-simulations', 'viv-view-github',
];
C.saveCustomize('wsA', { order: {}, hidden: ['viv-cycle-toggle'] });
assert.deepStrictEqual(C.loadCustomize('wsB').hidden, DEFAULT_HIDDEN, "fresh B → defaults; A's state not seen in B");
assert.deepStrictEqual(C.loadCustomize('wsA').hidden, ['viv-cycle-toggle'], 'A keeps its own state');

// Any item is hideable now — WORKSPACE pages included (reachability is guaranteed
// by the "More" overflow + Reset sidebar, not by pinning nav items).
const rail = buildRailStub();
C.applyCustomize(rail, { order: {}, hidden: ['resources', 'viv-cycle-toggle', 'market', 'demo'] });
assert.ok(!isVisible(rail, 'resources'), 'WORKSPACE page is now hideable');
assert.ok(!isVisible(rail, 'viv-cycle-toggle'), 'study tool hidden');
assert.ok(isVisible(rail, 'market'), 'the [+] add affordance is not a customizable entry');
assert.ok(!isVisible(rail, 'demo'), 'a real plugin row is hideable');

// re-applying a cleared state un-hides
C.applyCustomize(rail, { order: {}, hidden: [] });
assert.ok(isVisible(rail, 'viv-cycle-toggle'), 'clearing hidden restores the entry');

// overflow split
assert.deepStrictEqual(C.computeOverflow(['a', 'b', 'c'], 2), { visible: ['a', 'b'], hidden: ['c'] });
assert.deepStrictEqual(C.computeOverflow(['a', 'b'], 5), { visible: ['a', 'b'], hidden: [] });

// resetCustomize removes only this workspace's key
C.saveCustomize('wsA', { order: {}, hidden: ['viv-cycle-toggle'] });
C.saveCustomize('wsB', { order: {}, hidden: ['viv-registry-toggle'] });
C.resetCustomize('wsA');
assert.deepStrictEqual(C.loadCustomize('wsA').hidden, DEFAULT_HIDDEN, 'A reset → built-in defaults');
assert.deepStrictEqual(C.loadCustomize('wsB').hidden, ['viv-registry-toggle'], 'B untouched by A reset');

console.log('ok test_rail_customize');
