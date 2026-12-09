// tests/js/test_dock_route_switch_tabgroup.js — run with: node tests/js/test_dock_route_switch_tabgroup.js
// routeSwitch: navigating to a page whose panel is TABBED into a group brings that panel to the
// front of its group (active tab) instead of closing the grouped sibling; an UNGROUPED sibling
// still closes.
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

function entry(key, route, side) {
  const panel = mk('div'); panel.classList.add('vp-dockable');
  const e = {
    key, route, panel, _open: true, _closed: 0,
    isOpen() { return this._open; }, getDock: () => side,
    open() { this._open = true; }, close() { this._open = false; this._closed++; },
  };
  VPD._registryForTest.push(e); return e;
}

// studies + registry are a tab group on the left (active: registry); `other` is ungrouped.
const studies = entry('studies', 'investigations', 'left');
const registry = entry('registry', 'modules', 'left');
const other = entry('other', 'other-page', 'left');
store['viv.dock.order'] = JSON.stringify({ left: [[{ t: ['studies', 'registry'], active: 'registry' }]] });

// Navigate to the Investigations page (owned by studies).
VPD._routeSwitch(VPD._registryForTest, 'investigations');

assert.strictEqual(registry._open, true, 'grouped sibling (registry) stays open');
assert.strictEqual(registry._closed, 0, 'grouped sibling was never closed');
assert.strictEqual(studies._open, true, 'owner (studies) is open');
assert.strictEqual(JSON.parse(store['viv.dock.order']).left[0][0].active, 'studies',
  'owner brought to the front of its group');
assert.strictEqual(other._open, false, 'ungrouped sibling on another route still closes');

// Navigate the other way: Process/Modules page (owned by registry) brings registry to front.
VPD._routeSwitch(VPD._registryForTest, 'modules');
assert.strictEqual(studies._open, true, 'grouped sibling (studies) stays open');
assert.strictEqual(JSON.parse(store['viv.dock.order']).left[0][0].active, 'registry', 'registry now front');

console.log('ok test_dock_route_switch_tabgroup');
