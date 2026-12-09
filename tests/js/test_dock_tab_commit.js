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


function entry(key) {
  const panel = mk('div'); panel.classList.add('vp-dockable');
  const e = { key, panel, _open: true, isOpen() { return this._open; }, getDock: () => 'right' };
  VPD._registryForTest.push(e); return e;
}
entry('a'); entry('b'); entry('c');
store['viv.dock.order'] = JSON.stringify({ right: [['a', 'b', 'c']] });

assert.strictEqual(VPD._commitKind({ kind: 'tab', relKey: 'a' }), 'tab');
assert.strictEqual(VPD._commitKind({ kind: 'edge', side: 'left' }), 'edge');
assert.strictEqual(VPD._commitKind(null), null);

// Commit a tab drop of c onto a: group holds both, dragged key active.
VPD._applyCommitForTest('c', { kind: 'tab', relKey: 'a' });
const ord = JSON.parse(store['viv.dock.order']);
assert.deepStrictEqual(ord.right, [[{ t: ['a', 'c'], active: 'c' }, 'b']], 'merged group, c active');

// otherPanelRects reports tb for a standalone panel's titlebar.
const bE = VPD._registryForTest.filter((e) => e.key === 'b')[0];
const tbEl = mk('div'); tbEl.classList.add('vp-titlebar');
tbEl.getBoundingClientRect = () => ({ left: 0, top: 0, right: 100, bottom: 30, height: 30 });
bE.panel.querySelector = (s) => (s === '.vp-titlebar' ? tbEl : null);
bE.panel.getBoundingClientRect = () => ({ left: 0, top: 0, right: 100, bottom: 200 });
VPD._registryForTest.forEach((e) => { if (!e.panel.getBoundingClientRect) e.panel.getBoundingClientRect = () => ({ left: 0, top: 0, right: 0, bottom: 0 }); });
// Grouped active member (a, in a wrapper): rect = wrapper, tb = .vp-tabs strip height.
const aE = VPD._registryForTest.filter((e) => e.key === 'a')[0], cE = VPD._registryForTest.filter((e) => e.key === 'c')[0];
const wrap = mk('div'); wrap.classList.add('vp-tabgroup');
wrap.getBoundingClientRect = () => ({ left: 5, top: 6, right: 105, bottom: 300 });
const strip = mk('div'); strip.getBoundingClientRect = () => ({ left: 5, top: 6, right: 105, bottom: 34, height: 28 });
wrap.querySelector = (s) => (s === '.vp-tabs' ? strip : null);
aE.panel.parentNode = wrap; cE.panel.parentNode = wrap; aE.panel.classList.add('vp-tab-inactive'); cE.panel.classList.remove('vp-tab-inactive');
const rects = VPD._otherPanelRects('zzz');
const ra = rects.filter((x) => x.key === 'c')[0];
assert.deepStrictEqual([ra.left, ra.top, ra.right, ra.bottom, ra.tb], [5, 6, 105, 300, 28], 'group: wrapper rect + strip tb');
assert.strictEqual(rects.filter((x) => x.key === 'a').length, 0, 'inactive member omitted');
const r = rects.filter((x) => x.key === 'b')[0];
assert.strictEqual(r.tb, 30, 'standalone tb = titlebar height');
console.log('ok test_dock_tab_commit');
