// tests/js/test_plugin_loader_viewer_rows.js — run: node tests/js/test_plugin_loader_viewer_rows.js
// A plugin flagged viewer_rows renders ONE FLAT rail row per /viewers entry (no umbrella
// row, no status dot): a launcher viewer launches on click; an embed viewer opens a dock
// panel. Mirrors the DOM-stub in test_plugin_loader_rows.js.
const assert = require('assert');

function el(tag) {
  return {
    tagName: tag, children: [], parentNode: null, style: {}, dataset: {},
    _dataEmpty: false, _ev: {},
    classList: { _s: {}, add(c) { this._s[c] = true; }, remove(c) { delete this._s[c]; }, contains(c) { return !!this._s[c]; } },
    set innerHTML(v) { this._html = v; }, get innerHTML() { return this._html || ''; },
    setAttribute(k, v) { this[k] = v; },
    removeAttribute(k) { if (k === 'data-empty') this._dataEmpty = false; },
    addEventListener(ev, cb) { this._ev[ev] = cb; },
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
  const ext = el('div');
  ext.id = 'viv-rail-extensions';
  ext._dataEmpty = true;
  const layout = el('div'); const main = el('div');
  globalThis.document = {
    head: el('head'), documentElement: el('html'), readyState: 'complete', createElement: el,
    getElementById(id) { return id === 'viv-rail-extensions' ? ext : null; },
    querySelector(sel) {
      if (sel === '.viv-layout') return layout;
      if (sel === '.viv-main') return main;
      if (sel === '[data-rail-group="extensions"]') return ext;
      return null;
    },
  };
  return ext;
}

const flatRows = (ext) => ext.children.filter((c) => /\bviv-plugin-row-flat\b/.test(c.className || ''));
const linkOf = (row) => row.children.find((c) => /\bviv-rail-link\b/.test(c.className || ''));
const labelText = (link) => {
  const l = link.children.find((c) => /\bviv-rail-link-label\b/.test(c.className || ''));
  return l && l.textContent;
};

globalThis.VivPanelDock = { make() { return { open() {}, close() {}, toggle() { this._toggled = true; } }; } };

const { loadPlugins } = require('../../vivarium_workbench/static/plugin-loader.js');

(async () => {
  const ext = buildDoc();
  const viewers = [
    { id: 'ptools', title: 'Pathway Tools', kind: 'launcher' },
    { id: 'ecoli-3d', title: '3D E. coli viewer', kind: 'embed-3d' },
  ];
  // Stub the bridge helpers plugin-loader calls per row.
  let launched = null; let embedded = null;
  globalThis.ViewersBridge = {
    isEmbed(k) { return typeof k === 'string' && k.indexOf('embed') === 0; },
    launch(ctx, v) { launched = v; return Promise.resolve(); },
    embedInto(ctx, v) { embedded = v; },
  };

  globalThis.fetch = async (u) => {
    if (u === '/api/plugins/manifest') {
      return { ok: true, json: async () => ([{ name: 'viewers-bridge', css: [], js: [], viewer_rows: true, panels: [] }]) };
    }
    if (String(u).indexOf('/viewers') >= 0) return { ok: true, json: async () => viewers };
    return { ok: true, json: async () => ({}) };
  };

  await loadPlugins();

  const rows = flatRows(ext);
  assert.strictEqual(rows.length, 2, 'one flat row per viewer');
  assert.strictEqual(ext._dataEmpty, false, 'group no longer data-empty');
  // No umbrella: no status dot, no plugin-name header among the flat rows.
  rows.forEach((r) => {
    assert.ok(!r.children.some((c) => /\bviv-plugin-status\b/.test(c.className || '')), 'no status dot on a flat row');
    assert.ok(!r.children.some((c) => /\bviv-plugin-row-name\b/.test(c.className || '')), 'no plugin-name header on a flat row');
  });
  assert.deepStrictEqual(rows.map((r) => labelText(linkOf(r))), ['Pathway Tools', '3D E. coli viewer']);

  // Launcher row click → ViewersBridge.launch(viewer); embed row → embedInto on panel open.
  const launcherLink = linkOf(rows[0]);
  await launcherLink._ev.click({ preventDefault() {} });
  assert.strictEqual(launched && launched.id, 'ptools', 'launcher row launches the viewer');
  assert.strictEqual(embedded && embedded.id, 'ecoli-3d', 'embed row mounts the viewer (render on panel open)');

  console.log('ok test_plugin_loader_viewer_rows');
})().catch((e) => { console.error(e); process.exit(1); });
