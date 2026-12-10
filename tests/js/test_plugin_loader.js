// tests/js/test_plugin_loader.js — run with: node tests/js/test_plugin_loader.js
// plugin-loader.js fetches /api/plugins/manifest, injects each plugin's css/js from
// /plugins/<name>/, and registers each panel via VivPanelDock.make. Minimal DOM stand-in.
const assert = require('assert');

function el(tag) {
  return {
    tagName: tag, children: [], parentNode: null, style: {}, dataset: {},
    classList: { add() {}, remove() {} },
    setAttribute(k, v) { this[k] = v; },
    addEventListener() {},
    appendChild(c) {
      c.parentNode = this;
      this.children.push(c);
      if (c.tagName === 'script' && typeof c.onload === 'function') c.onload();
      return c;
    },
    querySelector() { return null; },
  };
}

const made = [];
const injected = [];
globalThis.VivPanelDock = { make(opts) { made.push(opts); return { open() {}, close() {} }; } };
// plugin-loader places dock panels via VivSurface.register; route that to the fake dock.
globalThis.VivSurface = { register(d) {
  return { id: d.id, ctl: d.defaultMode === 'dock'
    ? globalThis.VivPanelDock.make(Object.assign({}, d.dockOpts, { panel: d.el, key: d.id, label: d.label })) : null };
} };
let refreshedWith = null;
globalThis._vivRefreshDiscoveryViews = function (slug) { refreshedWith = slug; };
let gotCtx = null;
globalThis.ExampleHelloPanel = function (ctx) { gotCtx = ctx; };

const layout = el('div');
const rail = el('div');
const head = el('head');
globalThis.document = {
  head,
  documentElement: el('html'),
  readyState: 'complete',
  createElement: el,
  getElementById: function () { return null; },
  querySelector(sel) {
    if (sel === '.viv-layout') return layout;
    if (sel === '.viv-main') return el('div');
    if (sel === '.viv-rail') return rail;
    return null;
  },
};
const _ha = head.appendChild.bind(head);
head.appendChild = function (c) { injected.push(c); return _ha(c); };

const MANIFEST = [{
  name: 'example',
  css: ['/plugins/example/example.css'],
  js: ['/plugins/example/example.js'],
  panels: [{ id: 'example-hello', title: 'Hello', icon: 'beaker', group: 'Example', side: 'left', entry: 'ExampleHelloPanel' }],
}];
globalThis.fetch = async function (url) {
  assert.strictEqual(url, '/api/plugins/manifest', 'loader fetches the manifest');
  return { ok: true, json: async () => MANIFEST };
};

const { loadPlugins } = require('../../vivarium_workbench/static/plugin-loader.js');

(async () => {
  await loadPlugins();
  const css = injected.filter((e) => e.tagName === 'link');
  const js = injected.filter((e) => e.tagName === 'script');
  assert.strictEqual(css.length, 1, 'one css link injected');
  assert.strictEqual(css[0].href, '/plugins/example/example.css', 'css href namespaced under /plugins/<name>/');
  assert.strictEqual(js.length, 1, 'one js script injected');
  assert.strictEqual(js[0].src, '/plugins/example/example.js', 'js src namespaced under /plugins/<name>/');
  assert.strictEqual(made.length, 1, 'one panel registered via VivPanelDock.make');
  assert.strictEqual(made[0].key, 'example-hello', 'panel key is the spec id');
  assert.strictEqual(made[0].label, 'Hello', 'panel label is the spec title');
  // a plugin panel gets the same edge grip as the core panels, so its side can be widened
  const grip = made[0].resizeHandle;
  assert.ok(grip && grip.tagName === 'div', 'panel passes an edge resize handle to the dock');
  assert.ok(made[0].panel.children.indexOf(grip) >= 0, 'the handle lives inside the panel');
  assert.ok(/\bvp-resize\b/.test(grip.className), 'handle uses the shared .vp-resize grip (hidden on phones and in pop-outs)');
  assert.strictEqual(grip.role, 'separator', 'handle is announced as a separator');
  assert.strictEqual(grip.tabIndex, 0, 'handle is reachable from the keyboard');
  assert.ok(/Hello/.test(grip['aria-label']), 'handle label names the panel');
  // the clean panel contract: the entry is called with a context, not a bare element
  assert.ok(gotCtx && gotCtx.el, 'entry receives ctx.el (the panel body)');
  assert.strictEqual(gotCtx.name, 'example', 'ctx.name is the plugin name');
  assert.strictEqual(gotCtx.apiBase, '/api/plugins/example', 'ctx.apiBase is namespaced');
  assert.strictEqual(typeof gotCtx.api, 'function', 'ctx.api is a fetch helper');
  // ctx.host: stable host hooks a panel can call without reaching for window globals
  assert.ok(gotCtx.host && typeof gotCtx.host === 'object', 'ctx.host is provided');
  assert.strictEqual(gotCtx.host.dock, globalThis.VivPanelDock, 'ctx.host.dock is the dock engine');
  assert.strictEqual(typeof gotCtx.host.refreshViews, 'function', 'ctx.host.refreshViews is a function');
  gotCtx.host.refreshViews('inv-1');
  assert.strictEqual(refreshedWith, 'inv-1', 'refreshViews forwards to the host refresh hook');
  console.log('ok test_plugin_loader');
})().catch((e) => { console.error(e); process.exit(1); });
