// tests/js/test_dock_tabgroup_replaceside.js — run with: node tests/js/test_dock_tabgroup_replaceside.js
// Integration: drives the REAL replaceSide with a fake REGISTRY and a persisted tab group in
// viv.dock.order. Guards the placed/orphan logic: group members must not be seen as unplaced
// (which would tear the group apart), while a freshly docked bare panel still joins the last lane.
const assert = require('assert');
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
function mk(tag) {
  const el = {
    tag, children: [], parentNode: null, style: { setProperty(k, v) { this[k] = v; }, getPropertyValue(k) { return this[k] || ''; } },
    dataset: {}, attrs: {}, textContent: '', listeners: {}, hidden: false, _cls: new Set(), isConnected: true,
    appendChild(c) { if (c.parentNode) c.parentNode.children = c.parentNode.children.filter((x) => x !== c); c.parentNode = this; this.children.push(c); return c; },
    remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter((x) => x !== this); this.parentNode = null; },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(t, f) { this.listeners[t] = f; },
    querySelectorAll(sel) {
      if (sel.indexOf(':scope') === 0) { const cls = sel.split(',').map((x) => x.trim().replace(':scope > .', '')); return this.children.filter((c) => cls.some((k) => c._cls.has(k))); }
      const cls = sel.replace('.', ''), out = [];
      (function walk(n) { n.children.forEach((c) => { if (c._cls.has(cls)) out.push(c); walk(c); }); })(this);
      return out;
    },
  };
  el.classList = {
    add: (...c) => c.forEach((x) => el._cls.add(x)),
    remove: (...c) => c.forEach((x) => el._cls.delete(x)),
    toggle: (c, on) => { if (on === undefined ? !el._cls.has(c) : on) el._cls.add(c); else el._cls.delete(c); },
    contains: (c) => el._cls.has(c),
  };
  Object.defineProperty(el, 'className', { get() { return [...el._cls].join(' '); }, set(v) { el._cls = new Set(String(v).split(/\s+/).filter(Boolean)); } });
  return el;
}
globalThis.document = { createElement: mk, body: mk('body'), querySelector: () => null };
globalThis.addEventListener = () => {};
globalThis.innerWidth = 1200; globalThis.innerHeight = 800;
require('../../vivarium_workbench/static/panel-dock.js');
const VPD = globalThis.VivPanelDock;

function entry(key, label) {
  const panel = mk('div'); panel.classList.add('vp-dockable');
  const e = { key, label, panel, _open: true, isOpen() { return this._open; }, getDock: () => 'right' };
  VPD._registryForTest.push(e); return e;
}
const A = entry('a', 'Alpha'), B = entry('b', 'Beta'), C = entry('c', 'Gamma'), D = entry('d', 'Delta');
D._open = false;
store['viv.dock.order'] = JSON.stringify({ right: [[{ t: ['a', 'b'], active: 'a' }, 'c']] });
const cls = (x) => x.className.split(' ')[0];
const total = (n) => n.children.reduce((a, c) => a + 1 + total(c), 0);
const count = (n, el) => (n === el ? 1 : 0) + n.children.reduce((a, c) => a + count(c, el), 0);

VPD._replaceSide('right');
const s = VPD._stacks.right;
assert.strictEqual(s.children.length, 1, 'one lane');
let lane = s.children[0];
assert.deepStrictEqual(lane.children.map(cls), ['vp-tabgroup', 'vp-stack-sizer', 'vp-dockable'], 'group, sizer, bare c');
const grp = lane.children[0];
assert.strictEqual(grp.children.filter((c) => cls(c) === 'vp-tabs').length, 1, 'ONE strip');
assert.ok(grp.children.includes(A.panel) && grp.children.includes(B.panel), 'members intact inside the group');
[A, B, C].forEach((e) => assert.strictEqual(count(s, e.panel), 1, e.key + ' appears exactly once'));
assert.ok(lane.children[2] === C.panel, 'c is bare');

// Freshly docked, ungrouped panel d -> bare key appended to the last lane; group untouched.
VPD._replaceSide('right');   // idempotent re-render
lane = s.children[0];
assert.deepStrictEqual(lane.children.map(cls), ['vp-tabgroup', 'vp-stack-sizer', 'vp-dockable']);
D._open = true;
VPD._replaceSide('right');
lane = s.children[0];
assert.deepStrictEqual(lane.children.map(cls), ['vp-tabgroup', 'vp-stack-sizer', 'vp-dockable', 'vp-stack-sizer', 'vp-dockable']);
assert.ok(lane.children[4] === D.panel, 'd appended as bare');
[A, B, C, D].forEach((e) => assert.strictEqual(count(s, e.panel), 1, e.key + ' exactly once after dock'));
assert.strictEqual(lane.children[0].children.filter((c) => cls(c) === 'vp-tabs').length, 1);

// Real tab-click path: persisted switch + re-render.
const strip = lane.children[0].children[0];
strip.children[1].listeners.click();
const g2 = s.children[0].children[0];
assert.ok(g2.children[0].children[1].classList.contains('active'), 'b tab active after click');
assert.ok(A.panel.classList.contains('vp-tab-inactive') && !B.panel.classList.contains('vp-tab-inactive'));
assert.strictEqual(JSON.parse(store['viv.dock.order']).right[0][0].active, 'b', 'active persisted');

// One member closed -> group collapses to plain panel at render time (no strip), persisted group kept.
B._open = false;
VPD._replaceSide('right');
lane = s.children.find((c) => cls(c) === 'vp-stack-lane');   // closed panels stay as hidden direct children of s
assert.ok(!lane.children.some((c) => cls(c) === 'vp-tabgroup'), 'no group with one open member');
assert.ok(lane.children[0] === A.panel);
console.log('ok test_dock_tabgroup_replaceside');
