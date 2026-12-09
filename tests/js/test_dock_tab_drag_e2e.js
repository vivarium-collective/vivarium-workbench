// tests/js/test_dock_tab_drag_e2e.js — run with: node tests/js/test_dock_tab_drag_e2e.js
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
require('../../vivarium_workbench/static/chat-core.js');
require('../../vivarium_workbench/static/panel-dock.js');
const VPD = globalThis.VivPanelDock;



// REAL drag path: make() registers a panel whose title-bar handle runs the actual
// pointerdown -> compute() -> end(commit) code; no test-only commit shortcut.
const docListeners = {};
document.addEventListener = (t, f) => { (docListeners[t] = docListeners[t] || []).push(f); };
document.removeEventListener = (t, f) => { docListeners[t] = (docListeners[t] || []).filter((x) => x !== f); };
document.body.insertBefore = () => {};
const _mk = document.createElement;
document.createElement = (t) => { const e = _mk(t); e.getBoundingClientRect = () => ({ left: 0, top: 0, right: 1200, bottom: 800, width: 300, height: 300 }); return e; };
globalThis.window = globalThis; globalThis.dispatchEvent = () => true; globalThis.removeEventListener = () => {}; globalThis.CustomEvent = function () {}; document.documentElement = mk('html');
globalThis.setTimeout = (f) => 0;
function fire(t, ev) { (docListeners[t] || []).slice().forEach((f) => f(ev)); }

function target(key) {                       // a fake open panel with a 30px title-bar band
  const panel = mk('div'); panel.classList.add('vp-dockable');
  const tb = mk('div'); tb.getBoundingClientRect = () => ({ left: 400, top: 300, right: 700, bottom: 330, height: 30 });
  panel.querySelector = (s) => (s === '.vp-titlebar' ? tb : null);
  panel.getBoundingClientRect = () => ({ left: 400, top: 300, right: 700, bottom: 600 });
  const e = { key, panel, isOpen: () => true, getDock: () => 'right', allows: () => true };
  VPD._registryForTest.push(e); return e;
}
function real(key, docks) {
  const panel = mk('div'), handle = mk('div');
  panel.querySelector = () => null; panel.addEventListener = () => {};
  panel.getBoundingClientRect = () => ({ left: 0, top: 0, right: 0, bottom: 0 });
  VPD.make({ panel, layout: mk('div'), mainEl: mk('div'), key, label: key, titleBar: false, docks, defaultDock: docks[0], dragHandles: [handle] });
  return handle;
}
function drag(handle, x, y) {
  handle.listeners.pointerdown({ button: 0, clientX: 0, clientY: 0, target: { closest: () => null }, preventDefault() {} });
  fire('pointermove', { clientX: 5, clientY: 5 });          // pass the drag threshold, builds panels
  fire('pointermove', { clientX: x, clientY: y });
  fire('pointerup', { clientX: x, clientY: y });
}
target('tg');
store['viv.dock.order'] = JSON.stringify({ right: [['tg']] });
drag(real('d1', ['left', 'right', 'top', 'bottom']), 500, 310);   // in tg's title-bar band
let ord = JSON.parse(store['viv.dock.order']);
const grp = ord.right[0].filter((it) => typeof it !== 'string')[0];
assert.ok(grp && grp.t.indexOf('tg') >= 0 && grp.t.indexOf('d1') >= 0, 'tab drop commits a group: ' + store['viv.dock.order']);

// A panel that cannot dock on tg's side must not commit a tab onto it (guard still honest).
store['viv.dock.order'] = JSON.stringify({ right: [['tg']] });
drag(real('d2', ['left']), 500, 310);
assert.ok(!/"d2"/.test(store['viv.dock.order']) || !/\{"t"/.test(store['viv.dock.order']), 'forbidden side: no tab group');
console.log('ok test_dock_tab_drag_e2e');
