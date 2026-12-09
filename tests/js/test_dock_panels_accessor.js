// tests/js/test_dock_panels_accessor.js — run with: node tests/js/test_dock_panels_accessor.js
// VivPanelDock.panels() exposes the panel REGISTRY as plain
// { key, label, icon, panel, launcher, isOpen, setOpen } objects (registration order).
const assert = require('assert');

const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};

// A permissive fake element: any method is a no-op returning another fake.
function el(id) {
  const target = {
    id: id || '', hidden: false, dataset: {}, style: { setProperty() {} }, children: [], childNodes: [],
    isConnected: true, attrs: {},
    classList: { _s: new Set(),
      add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
      toggle(c, f) { if (f === undefined ? !this._s.has(c) : f) this._s.add(c); else this._s.delete(c); },
      contains(c) { return this._s.has(c); } },
    setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    getBoundingClientRect() { return { width: 0, height: 0, left: 0, top: 0, right: 0, bottom: 0 }; },
    appendChild(c) { return c; }, insertBefore(c) { return c; }, removeChild(c) { return c; },
    addEventListener() {}, removeEventListener() {},
    querySelector() { return el(); }, querySelectorAll() { return []; },
  };
  return target;
}
globalThis.document = {
  body: el('body'), documentElement: el('html'), readyState: 'complete',
  createElement() { return el(); }, createElementNS() { return el(); },
  querySelector() { return null; }, querySelectorAll() { return []; },
  addEventListener() {}, getElementById() { return null; },
};
globalThis.window = globalThis;
globalThis.innerWidth = 1000; globalThis.innerHeight = 800;
globalThis.matchMedia = () => ({ matches: false });
globalThis.location = { hash: '' };
globalThis.CustomEvent = function (t, o) { this.type = t; this.detail = o && o.detail; };
globalThis.dispatchEvent = () => true;
globalThis.addEventListener = () => {};

require('../../vivarium_workbench/static/chat-core.js');   // panel-dock needs VivChatCore
require('../../vivarium_workbench/static/panel-dock.js');
const VPD = globalThis.VivPanelDock;

assert.strictEqual(typeof VPD.panels, 'function', 'panels() is exported');

const layout = el('layout'), mainEl = el('main');
VPD.make({ key: 'alpha', label: 'Alpha', panel: el('viv-alpha'), ghostIcon: '<svg id="ai"/>',
           launcher: el('alpha-toggle'), layout, mainEl });
VPD.make({ key: 'beta', panel: el('viv-beta'), layout, mainEl });

const list = VPD.panels();
assert.strictEqual(list.length, 2);
assert.deepStrictEqual(list.map((e) => e.key), ['alpha', 'beta']);
assert.strictEqual(list[0].label, 'Alpha');
assert.strictEqual(list[0].icon, '<svg id="ai"/>');
assert.ok(list[0].launcher && list[0].launcher.id === 'alpha-toggle');
assert.ok(list[0].panel && list[0].panel.id === 'viv-alpha');
assert.strictEqual(list[1].label, 'beta');
assert.strictEqual(list[1].icon, '');
assert.strictEqual(list[1].launcher, null);

list[1].setOpen(true);  assert.strictEqual(list[1].isOpen(), true);
list[1].setOpen(false); assert.strictEqual(list[1].isOpen(), false);
console.log('ok test_dock_panels_accessor');
