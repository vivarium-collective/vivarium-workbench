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

// one row per tab (no plugins / view-ex / user-perspectives in this bare harness)
const rows = container.querySelectorAll('.viv-tabs-row');
assert.strictEqual(rows.length, T.TABS.length, 'one row per tab, got ' + rows.length);

// rows are grouped under Perspectives + Views section headers
const sections = container.querySelectorAll('.viv-tabs-section').map((s) => s.textContent);
assert.ok(sections.indexOf('Perspectives') >= 0, 'has a Perspectives section');
assert.ok(sections.indexOf('Views') >= 0, 'has a Views section');

// each row has exactly one active segment, plus a trailing "Off" segment.
// PERSPECTIVES rows carry the placement modes (active == modeOf); VIEWS rows are
// simple On/Off (active == 'on' when not hidden), since placement is by drag.
rows.forEach(function (row) {
  const id = row.getAttribute('data-tab');
  const tab = T.get(id);
  const segs = row.querySelectorAll('.viv-seg-btn');
  assert.ok(segs.some((b) => b.getAttribute('data-mode') === 'off'), id + ' has an Off segment');
  const active = segs.filter((b) => b.getAttribute('aria-pressed') === 'true');
  assert.strictEqual(active.length, 1, id + ' has exactly one active segment');
  if (tab && tab.group === 'workspace') {
    assert.strictEqual(active[0].getAttribute('data-mode'), P.modeOf(id), id + ' perspective active == modeOf');
  } else {
    assert.strictEqual(active[0].getAttribute('data-mode'), 'on', id + ' view row active == on');
    assert.strictEqual(segs.length, 2, id + ' view row is On/Off only');
  }
});

// search offers its single placement (Page) + Off = two segments
const searchRow = rows.filter((r) => r.getAttribute('data-tab') === 'search')[0];
assert.ok(searchRow, 'search has a row');
assert.strictEqual(searchRow.querySelectorAll('.viv-seg-btn').length, 2, 'search offers Page + Off');

// clicking simulations' Panel segment re-places it to dock
const simRow = container.querySelectorAll('.viv-tabs-row').filter((r) => r.getAttribute('data-tab') === 'simulations')[0];
const panelBtn = simRow.querySelectorAll('.viv-seg-btn').filter((b) => b.getAttribute('data-mode') === 'dock')[0];
panelBtn.click();
assert.strictEqual(P.modeOf('simulations'), 'dock', 'clicking Panel sets dock');
assert.ok(reloaded > 0, 'setMode reloaded to realize the new placement');

console.log('ok test_rail_placement_ui');
