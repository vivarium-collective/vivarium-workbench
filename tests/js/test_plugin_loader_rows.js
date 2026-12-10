// tests/js/test_plugin_loader_rows.js — run with: node tests/js/test_plugin_loader_rows.js
// EXTENSIONS section = ONE row per plugin (status dot + nested panel launchers),
// rendered into #viv-rail-extensions; empty manifest leaves the group data-empty.
const assert = require('assert');

function el(tag) {
  return {
    tagName: tag, children: [], parentNode: null, style: {}, dataset: {},
    _dataEmpty: false,
    classList: { add() {}, remove() {}, contains() { return false; } },
    setAttribute(k, v) { this[k] = v; },
    removeAttribute(k) { if (k === 'data-empty') this._dataEmpty = false; },
    appendChild(c) {
      c.parentNode = this;
      this.children.push(c);
      if (c.tagName === 'script' && typeof c.onload === 'function') c.onload();
      return c;
    },
    querySelector() { return null; },
  };
}

function buildDoc() {
  const head = el('head');
  const layout = el('div');
  const main = el('div');
  const rail = el('div');
  const ext = el('div');
  ext.id = 'viv-rail-extensions';
  ext.dataset.railGroup = 'extensions';
  ext._dataEmpty = true;                      // template ships data-empty
  globalThis.document = {
    head, documentElement: el('html'), readyState: 'complete', createElement: el,
    getElementById(id) { return id === 'viv-rail-extensions' ? ext : null; },
    querySelector(sel) {
      if (sel === '.viv-layout') return layout;
      if (sel === '.viv-main') return main;
      if (sel === '.viv-rail') return rail;
      if (sel === '[data-rail-group="extensions"]') return ext;
      return null;
    },
  };
  return ext;
}

function rowsOf(ext) {
  return ext.children.filter((c) => /\bviv-plugin-row\b/.test(c.className || ''));
}
function launchersOf(row) {
  const panels = row.children.find((c) => /\bviv-plugin-row-panels\b/.test(c.className || ''));
  return panels ? panels.children : [];
}
function statusOf(row) {
  return row.children.find((c) => /\bviv-plugin-status\b/.test(c.className || ''));
}

globalThis.VivPanelDock = { make() { return { open() {}, close() {}, toggle() {} }; } };
// plugin-loader places dock panels via VivSurface.register; route that to the fake dock.
globalThis.VivSurface = { register(d) {
  return { id: d.id, ctl: d.defaultMode === 'dock'
    ? globalThis.VivPanelDock.make(Object.assign({}, d.dockOpts, { panel: d.el, key: d.id, label: d.label })) : null };
} };

const { loadPlugins } = require('../../vivarium_workbench/static/plugin-loader.js');

(async () => {
  // One plugin, TWO panels → exactly one row, two nested launchers, a status dot.
  let ext = buildDoc();
  globalThis.fetch = async () => ({ ok: true, json: async () => ([{
    name: 'example', css: [], js: [],
    panels: [
      { id: 'example-a', title: 'A', icon: 'beaker', entry: 'NoopA' },
      { id: 'example-b', title: 'B', icon: 'beaker', entry: 'NoopB' },
    ],
  }]) });
  globalThis.NoopA = function () {}; globalThis.NoopB = function () {};
  await loadPlugins();
  const rows = rowsOf(ext);
  assert.strictEqual(rows.length, 1, 'one row per plugin');
  assert.strictEqual(rows[0].dataset.plugin, 'example', 'row is keyed by plugin name');
  assert.strictEqual(launchersOf(rows[0]).length, 2, 'both panels nested in the one row');
  assert.ok(statusOf(rows[0]), 'row has a status dot');
  assert.strictEqual(ext._dataEmpty, false, 'group no longer data-empty once it has a row');

  // Zero plugins → no rows, group stays data-empty (hidden/hint zero-state).
  ext = buildDoc();
  globalThis.fetch = async () => ({ ok: true, json: async () => ([]) });
  await loadPlugins();
  assert.strictEqual(rowsOf(ext).length, 0, 'no plugin rows for an empty manifest');
  assert.strictEqual(ext._dataEmpty, true, 'empty group keeps its data-empty zero-state');

  console.log('ok test_plugin_loader_rows');
})().catch((e) => { console.error(e); process.exit(1); });
