// tests/js/test_views_rail.js — run with: node tests/js/test_views_rail.js
// Unit: the VIEWS group lists every surface, incl. the six ex-perspectives
// (views-rail.js), and opening one is a VIEW action (VivCenterTabs.add), not a
// perspective switch.
const assert = require('assert');

function mk(tag) {
  const el = {
    tag, children: [], parentNode: null, dataset: {}, attrs: {}, textContent: '',
    _html: '', listeners: {}, _cls: new Set(),
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(t, f) { this.listeners[t] = f; },
    click() { if (this.listeners.click) this.listeners.click({ preventDefault() {} }); },
    querySelector() { return null; },
  };
  el.classList = { add: (...c) => c.forEach((x) => el._cls.add(x)), contains: (c) => el._cls.has(c) };
  Object.defineProperty(el, 'className', { get() { return [...el._cls].join(' '); }, set(v) { el._cls = new Set(String(v).split(/\s+/).filter(Boolean)); } });
  Object.defineProperty(el, 'innerHTML', { get() { return el._html; }, set(v) { el._html = v; } });
  return el;
}

const group = mk('nav');
const byId = {};
globalThis.document = {
  createElement: mk,
  readyState: 'complete',
  addEventListener() {},
  getElementById(id) { return group.children.find((c) => c.id === id) || byId[id] || null; },
  querySelector(sel) {
    if (sel.indexOf('.viv-rail-dock-group') >= 0) return group;
    return null;                // no perspective icon to clone in this harness
  },
};
globalThis.VivRailTabs = require('../../vivarium_workbench/static/rail-tabs.js');
const opened = [];
globalThis.window = globalThis;
globalThis.VivCenterTabs = { add(id) { opened.push(id); } };

const VR = require('../../vivarium_workbench/static/views-rail.js');

// 1) every ex-perspective surface (page-owning workspace tab, not Search, not a
//    merged secondary like Catalog=market) is listed
assert.deepStrictEqual(
  VR.exPerspectiveIds().sort(),
  ['github', 'investigations', 'modules', 'resources', 'simulations'].sort()
);

// 2) build() appended one View launcher per ex-perspective, into the VIEWS group
VR.build();
const views = group.children.filter((c) => c.classList.contains('viv-rail-view-ex'));
assert.strictEqual(views.length, 5, 'a View launcher per ex-perspective surface');
// register them by id so idempotency can be checked
views.forEach((v) => { byId[v.id] = v; });

// 3) opening a View is a VIEW action → VivCenterTabs.add (not a perspective switch)
const inv = views.find((v) => v.dataset.view === 'investigations');
inv.click();
assert.deepStrictEqual(opened, ['investigations'], 'clicking a View opens it in the center');

// 4) build() is idempotent (no duplicate rows on a refresh)
VR.build();
assert.strictEqual(group.children.filter((c) => c.classList.contains('viv-rail-view-ex')).length, 5);

console.log('test_views_rail.js: all assertions passed');
