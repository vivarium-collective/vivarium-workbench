// tests/js/test_plugin_panel_modes.js — run with: node tests/js/test_plugin_panel_modes.js
// A plugin panel's "mode" picks its surface: "dock" (default, a VivPanelDock inset
// panel), "page" (a .page section in #viv-content owning the main area), or "window"
// (a launcher that opens a URL in a new tab — no panel, no dock). loadPlugins routes
// each panel to the right builder.
const assert = require('assert');

let dockMakeCalls = 0;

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
      if (sel === '.viv-content') return content;
      if (sel === '[data-rail-group="extensions"]') return ext;
      return null;
    },
  };
  return { ext, content };
}

function rowsOf(ext) { return ext.children.filter((c) => /\bviv-plugin-row\b/.test(c.className || '')); }
function launchersOf(row) {
  const panels = row.children.find((c) => /\bviv-plugin-row-panels\b/.test(c.className || ''));
  return panels ? panels.children : [];
}

globalThis.VivPanelDock = { make() { dockMakeCalls++; return { open() {}, close() {}, toggle() {} }; } };
// plugin-loader places dock panels via VivSurface.register; route that to the fake dock.
globalThis.VivSurface = { register(d) {
  return { id: d.id, ctl: d.defaultMode === 'dock'
    ? globalThis.VivPanelDock.make(Object.assign({}, d.dockOpts, { panel: d.el, key: d.id, label: d.label })) : null };
} };
// (page placement stand-in: what VivSurface.placePage does to a dynamic section)
const _reg = globalThis.VivSurface.register;
globalThis.VivSurface.register = function (d) {
  if (d.defaultMode === 'page') {
    d.el.id = 'page-' + d.id; d.el.setAttribute('data-page', d.id);
    globalThis.document.getElementById('viv-content').appendChild(d.el);
  }
  return _reg(d);
};

const { loadPlugins } = require('../../vivarium_workbench/static/plugin-loader.js');

(async () => {
  const { ext, content } = buildDoc();
  dockMakeCalls = 0;
  globalThis.fetch = async () => ({ ok: true, json: async () => ([{
    name: 'demo', css: [], js: [],
    panels: [
      { id: 'home', title: 'Dock', icon: 'board', mode: 'dock', entry: 'NoopDock' },
      { id: 'pg', title: 'Page', icon: 'page', mode: 'page', entry: 'NoopPage' },
      { id: 'win', title: 'Open', icon: 'link', mode: 'window', route: '/open' },
    ],
  }]) });
  globalThis.NoopDock = function () {}; globalThis.NoopPage = function () {};
  await loadPlugins();

  // One row, three launchers (one per panel, whatever the mode).
  const rows = rowsOf(ext);
  assert.strictEqual(rows.length, 1, 'one row per plugin');
  assert.strictEqual(launchersOf(rows[0]).length, 3, 'all three panels get a rail launcher');

  // dock mode → exactly one VivPanelDock panel (page/window make none).
  assert.strictEqual(dockMakeCalls, 1, 'only the dock-mode panel builds a VivPanelDock');

  // page mode → a .page section added to #viv-content, id page-plugin-<id>.
  const pages = content.children.filter((c) => /\bviv-plugin-page\b/.test(c.className || ''));
  assert.strictEqual(pages.length, 1, 'page-mode panel adds one .page section to #viv-content');
  assert.strictEqual(pages[0].id, 'page-plugin-pg', 'page section id is page-plugin-<id>');
  assert.strictEqual(pages[0]['data-page'], 'plugin-pg', 'page section carries data-page');

  // window mode → its launcher is tagged; it adds NO page section and NO dock.
  const winLink = launchersOf(rows[0]).find((a) => a.classList && a.classList.contains('viv-plugin-window-link'));
  assert.ok(winLink, 'window-mode panel has a launcher tagged viv-plugin-window-link');

  console.log('ok test_plugin_panel_modes');
})().catch((e) => { console.error(e); process.exit(1); });
