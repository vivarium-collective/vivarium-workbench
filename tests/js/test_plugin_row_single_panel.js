// tests/js/test_plugin_row_single_panel.js — run with: node tests/js/test_plugin_row_single_panel.js
// A single-panel plugin stands alone in the rail: its row carries no plugin-name header
// or status dot (it reads like a core rail link). A multi-panel plugin keeps the grouped
// "<plugin> ● [panels]" row with its name header.
const assert = require('assert');

function el(tag) {
  return {
    tagName: tag, children: [], parentNode: null, style: {}, dataset: {},
    _dataEmpty: false, className: '',
    classList: {
      _s: {}, add(c) { this._s[c] = 1; }, remove(c) { delete this._s[c]; },
      contains(c) { return !!this._s[c]; },
    },
    setAttribute(k, v) { this[k] = v; },
    removeAttribute(k) { if (k === 'data-empty') this._dataEmpty = false; },
    addEventListener() {},
    appendChild(c) {
      c.parentNode = this; this.children.push(c);
      if (c.tagName === 'script' && typeof c.onload === 'function') c.onload();
      return c;
    },
    querySelector() { return null; },
  };
}

function buildDoc() {
  const ext = el('div'); ext.id = 'viv-rail-extensions'; ext.dataset.railGroup = 'extensions'; ext._dataEmpty = true;
  const content = el('main'); content.id = 'viv-content';
  const layout = el('div'); const main = el('div'); const rail = el('div');
  globalThis.document = {
    head: el('head'), documentElement: el('html'), readyState: 'complete', createElement: el,
    getElementById(id) { return id === 'viv-rail-extensions' ? ext : id === 'viv-content' ? content : null; },
    querySelector(sel) {
      if (sel === '.viv-layout') return layout;
      if (sel === '.viv-main') return main;
      if (sel === '.viv-rail') return rail;
      if (sel === '[data-rail-group="extensions"]') return ext;
      return null;
    },
  };
  return { ext };
}

function rowFor(ext, name) {
  return ext.children.find((c) => c.dataset && c.dataset.plugin === name);
}
function hasChildClass(row, cls) {
  return row.children.some((c) => new RegExp('\\b' + cls + '\\b').test(c.className || ''));
}

globalThis.VivPanelDock = { make() { return { open() {}, close() {}, toggle() {} }; } };

const { loadPlugins } = require('../../vivarium_workbench/static/plugin-loader.js');

(async () => {
  const { ext } = buildDoc();
  globalThis.fetch = async () => ({ ok: true, json: async () => ([
    { name: 'simularium', css: [], js: [],
      panels: [{ id: 'simularium', title: 'Simularium', icon: 'box', entry: 'NoopA' }] },
    { name: 'knowledge', css: [], js: [],
      panels: [
        { id: 'graph', title: 'Graph', icon: 'graph', entry: 'NoopB' },
        { id: 'spec', title: 'Spec', icon: 'doc', entry: 'NoopC' },
      ] },
  ]) });
  globalThis.NoopA = function () {}; globalThis.NoopB = function () {}; globalThis.NoopC = function () {};
  await loadPlugins();

  // Single-panel plugin: standalone row, no name header, no status dot.
  const single = rowFor(ext, 'simularium');
  assert.ok(single, 'simularium row exists');
  assert.ok(/\bviv-plugin-row-single\b/.test(single.className), 'single-panel row is tagged viv-plugin-row-single');
  assert.ok(!hasChildClass(single, 'viv-plugin-row-name'), 'single-panel row has NO plugin-name header');
  assert.ok(!hasChildClass(single, 'viv-plugin-status'), 'single-panel row has NO status dot');

  // Multi-panel plugin: grouped row keeps its name header + status dot.
  const multi = rowFor(ext, 'knowledge');
  assert.ok(multi, 'knowledge row exists');
  assert.ok(!/\bviv-plugin-row-single\b/.test(multi.className), 'multi-panel row is NOT tagged single');
  assert.ok(hasChildClass(multi, 'viv-plugin-row-name'), 'multi-panel row keeps its plugin-name header');
  assert.ok(hasChildClass(multi, 'viv-plugin-status'), 'multi-panel row keeps its status dot');

  console.log('ok test_plugin_row_single_panel');
})().catch((e) => { console.error(e); process.exit(1); });
