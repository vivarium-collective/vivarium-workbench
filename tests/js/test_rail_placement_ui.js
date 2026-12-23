// tests/js/test_rail_placement_ui.js — run: node tests/js/test_rail_placement_ui.js
// The unified Settings "Tabs" panel: one row per tab with a segmented control of
// its allowed placements PLUS an "Off" segment (show/hide). Reflects the stored
// mode; clicking a placement segment re-places the tab.
const assert = require('assert');

const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};

// minimal DOM
function cls(v) { const s = new Set(String(v || '').split(/\s+/).filter(Boolean));
  return { add: (c) => s.add(c), remove: (c) => s.delete(c), contains: (c) => s.has(c), _s: s }; }
function el(tag) {
  const attrs = {}; const listeners = {};
  return {
    tagName: (tag || 'div').toUpperCase(), children: [], parentNode: null, classList: cls(''),
    dataset: {}, textContent: '', _attrs: attrs, hidden: false, style: {},
    setAttribute(k, v) { attrs[k] = String(v); if (k.indexOf('data-') === 0) this.dataset[k.slice(5)] = String(v); },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    removeAttribute(k) { delete attrs[k]; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    click() { (listeners.click || []).forEach((f) => f({ preventDefault() {} })); },
    querySelectorAll(sel) { return walk(this, []).filter((n) => match(n, sel)); },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
  };
}
function walk(n, acc) { (n.children || []).forEach((c) => { acc.push(c); walk(c, acc); }); return acc; }
function match(n, sel) {
  sel = sel.trim();
  const am = sel.match(/\[([a-z-]+)="?([^\]"]*)"?\]/);
  if (am) return n.getAttribute(am[1]) === am[2];
  if (sel[0] === '.') return n.classList.contains(sel.slice(1));
  return false;
}
globalThis.document = { createElement: el, querySelector() { return null; }, getElementById() { return null; } };
let reloaded = 0;
globalThis.location = { reload() { reloaded++; }, hash: '' };
globalThis.window = globalThis;

const T = require('../../vivarium_workbench/static/rail-tabs.js'); globalThis.VivRailTabs = T;
const P = require('../../vivarium_workbench/static/rail-placement.js'); globalThis.VivRailPlacement = P;
const UI = require('../../vivarium_workbench/static/rail-placement-ui.js');

globalThis._workspaceName = 'wsUI';

const container = el('div');
UI.render(container);

// one row per tab (no plugins / view-ex / user-perspectives in this bare harness).
// Tabs merged into another perspective as a center tab (secondaryOf, e.g. Catalog)
// are NOT their own perspective, so they get no row.
const rows = container.querySelectorAll('.viv-tabs-row');
const expectedRows = T.TABS.filter(function (t) { return !t.secondaryOf; }).length;
assert.strictEqual(rows.length, expectedRows, 'one row per non-secondary tab, got ' + rows.length);

// rows are grouped under Perspectives + Views section headers
const sections = container.querySelectorAll('.viv-tabs-section').map((s) => s.textContent);
assert.ok(sections.indexOf('Perspectives') >= 0, 'has a Perspectives section');
assert.ok(sections.indexOf('Views') >= 0, 'has a Views section');

// Every row — PERSPECTIVES and VIEWS alike — is now simple On/Off: a perspective is a
// layout, not a dockable surface, so Page/Panel/Window is meaningless there. On = shown
// in the rail; Off = hidden under "⋯ More". Placement (center/side/window) is by DRAG.
rows.forEach(function (row) {
  const id = row.getAttribute('data-tab');
  const segs = row.querySelectorAll('.viv-seg-btn');
  assert.strictEqual(segs.length, 2, id + ' row is On/Off only');
  assert.ok(segs.some((b) => b.getAttribute('data-mode') === 'on'), id + ' has an On segment');
  assert.ok(segs.some((b) => b.getAttribute('data-mode') === 'off'), id + ' has an Off segment');
  const active = segs.filter((b) => b.getAttribute('aria-pressed') === 'true');
  assert.strictEqual(active.length, 1, id + ' has exactly one active segment');
  assert.strictEqual(active[0].getAttribute('data-mode'), 'on', id + ' active == on (not hidden)');
});

// A perspective row (workspace group) is On/Off too — no placement segments.
const procRow = rows.filter((r) => r.getAttribute('data-tab') === 'modules')[0];
assert.ok(procRow, 'Process (modules) perspective has a row');
const procModes = procRow.querySelectorAll('.viv-seg-btn').map((b) => b.getAttribute('data-mode'));
assert.deepStrictEqual(procModes.sort(), ['off', 'on'], 'Process perspective row is On/Off, no Page/Panel/Window');

console.log('ok test_rail_placement_ui');
