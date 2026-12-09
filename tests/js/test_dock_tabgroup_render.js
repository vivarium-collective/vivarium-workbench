// tests/js/test_dock_tabgroup_render.js — run with: node tests/js/test_dock_tabgroup_render.js
// Tab-group rendering: a group lane member renders a .vp-tabgroup with a .vp-tabs strip (one
// .vp-tab per OPEN member, .active on the active one); inactive members are hidden by the
// .vp-tab-inactive CSS class, never panel.hidden. Group with 1 open member -> plain panel;
// 0 -> nothing. String-only lanes are unchanged (panels + sizers).
const assert = require('assert');
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
function mk(tag) {
  const el = {
    tag, children: [], parent: null, style: { setProperty(k, v) { this[k] = v; } }, dataset: {}, attrs: {},
    textContent: '', listeners: {}, hidden: false, _cls: new Set(),
    appendChild(c) { if (c.parent) c.parent.children = c.parent.children.filter((x) => x !== c); c.parent = this; this.children.push(c); return c; },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(t, f) { this.listeners[t] = f; },
    classList: null,
  };
  el.classList = {
    add: (...c) => c.forEach((x) => el._cls.add(x)),
    remove: (...c) => c.forEach((x) => el._cls.delete(x)),
    toggle: (c, on) => { if (on === undefined ? !el._cls.has(c) : on) el._cls.add(c); else el._cls.delete(c); },
    contains: (c) => el._cls.has(c),
  };
  Object.defineProperty(el, 'className', {
    get() { return [...el._cls].join(' '); },
    set(v) { el._cls = new Set(String(v).split(/\s+/).filter(Boolean)); },
  });
  return el;
}
globalThis.document = { createElement: mk, body: mk('body') };
globalThis.addEventListener = () => {};
require('../../vivarium_workbench/static/panel-dock.js');
const VPD = globalThis.VivPanelDock;

const has = (el, c) => el.classList.contains(c);
const kids = (el, c) => el.children.filter((x) => has(x, c));
function entry(key, label) { const panel = mk('div'); panel.classList.add('vp-dockable'); return { key, label, panel }; }
const A = entry('a', 'Alpha'), B = entry('b', 'Beta'), C = entry('c', 'Gamma');
const open = { a: A, b: B, c: C };

// 1. Group of two open members.
let lane = VPD._renderLaneForTest('right', [{ t: ['a', 'b'], active: 'b' }], open);
assert.strictEqual(lane.children.length, 1, 'one group child in the lane');
const grp = lane.children[0];
assert.ok(has(grp, 'vp-tabgroup'), 'group wrapper');
const strip = kids(grp, 'vp-tabs');
assert.strictEqual(strip.length, 1, 'exactly one tab strip');
const tabs = strip[0].children;
assert.deepStrictEqual(tabs.map((t) => t.textContent), ['Alpha', 'Beta'], 'tab labels from registry entries');
assert.deepStrictEqual(tabs.map((t) => has(t, 'active')), [false, true], 'active tab marked');
assert.ok(has(A.panel, 'vp-tab-inactive') && !has(B.panel, 'vp-tab-inactive'), 'inactive via class only');
assert.ok(A.panel.hidden === false && B.panel.hidden === false, 'panel.hidden untouched (stays open)');
assert.ok(has(A.panel, 'vp-in-tabgroup') && has(B.panel, 'vp-in-tabgroup'), 'members flagged in-tabgroup');
assert.ok(grp.children.includes(A.panel) && grp.children.includes(B.panel), 'panels inside group');

// 2. Group with one open member -> plain panel, no strip, flags cleared.
lane = VPD._renderLaneForTest('right', [{ t: ['a', 'b'], active: 'a' }], { a: A });
assert.strictEqual(lane.children.length, 1);
assert.strictEqual(lane.children[0], A.panel, 'single open member renders as plain panel');
assert.ok(!has(A.panel, 'vp-in-tabgroup') && !has(A.panel, 'vp-tab-inactive'), 'group classes cleared');
assert.ok(!lane.children.some((c) => has(c, 'vp-tabs') || has(c, 'vp-tabgroup')), 'no strip');

// 3. Zero open members -> nothing.
lane = VPD._renderLaneForTest('right', [{ t: ['a', 'b'], active: 'a' }], {});
assert.strictEqual(lane.children.length, 0, 'zero open renders nothing');

// 4. Group + bare key: sizer between them.
lane = VPD._renderLaneForTest('right', [{ t: ['a', 'b'], active: 'a' }, 'c'], open);
assert.deepStrictEqual(lane.children.map((x) => x.className.split(' ')[0]), ['vp-tabgroup', 'vp-stack-sizer', 'vp-dockable']);

// 5. String-only lane: panels + sizers, co-visible.
lane = VPD._renderLaneForTest('right', ['a', 'b', 'c'], open);
assert.deepStrictEqual(lane.children.map((x) => x.className.split(' ')[0]),
  ['vp-dockable', 'vp-stack-sizer', 'vp-dockable', 'vp-stack-sizer', 'vp-dockable']);
assert.ok(!has(A.panel, 'vp-tab-inactive'), 'bare panels visible');

console.log('ok test_dock_tabgroup_render');
