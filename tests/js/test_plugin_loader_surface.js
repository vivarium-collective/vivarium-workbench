// tests/js/test_plugin_loader_surface.js — run with: node tests/js/test_plugin_loader_surface.js
// plugin-loader's generic dock/page/window panel modes route placement through
// VivSurface.register (the viewer_rows flow keeps its own VivPanelDock.make).
const assert = require('assert');
const fs = require('fs');
const path = require('path');

function el(tag) {
  const o = {
    tagName: tag, children: [], parentNode: null, style: {}, dataset: {}, className: '',
    _l: {}, _a: {},
    classList: { _s: {}, add(c) { this._s[c] = 1; }, remove(c) { delete this._s[c]; }, contains(c) { return !!this._s[c]; } },
    setAttribute(k, v) { this._a[k] = v; }, removeAttribute() {},
    addEventListener(t, f) { (this._l[t] = this._l[t] || []).push(f); },
    appendChild(c) { c.parentNode = this; this.children.push(c); if (c.tagName === 'script' && typeof c.onload === 'function') c.onload(); return c; },
    querySelector() { return null; },
  };
  return o;
}
function click(a) { (a._l.click || []).forEach((f) => f({ preventDefault() {} })); }

const ext = el('div'); ext.dataset.railGroup = 'extensions';
const content = el('main'); content.id = 'viv-content';
const layout = el('div'); const main = el('div');
globalThis.document = {
  head: el('head'), documentElement: el('html'), readyState: 'complete', createElement: el,
  getElementById(id) { return id === 'viv-rail-extensions' ? ext : id === 'viv-content' ? content : null; },
  querySelector(sel) {
    if (sel === '.viv-layout') return layout;
    if (sel === '.viv-main') return main;
    if (sel === '.viv-content') return content;
    if (sel === '[data-rail-group="extensions"]') return ext;
    return null;
  },
};
let makeCalls = 0;
globalThis.VivPanelDock = { make() { makeCalls++; return {}; }, popout(k) { globalThis.__popped = k; } };
const regs = [];
let ctlToReturn = null;
globalThis.VivSurface = { register(d) { regs.push(d); return { id: d.id, ctl: ctlToReturn }; } };
const opened = [];
globalThis.open = (...a) => opened.push(a);
let ctxCb = null;
globalThis.VivContext = { get() { return {}; }, onChange(cb) { ctxCb = cb; return () => {}; } };
let renders = 0;
globalThis.NoopDock = function () { renders++; };
globalThis.NoopPage = function () { renders++; };
globalThis.fetch = async (u) => ({ ok: true, json: async () => ({ url: 'http://x/y' }) });

const toggles = [];
ctlToReturn = { toggle() { toggles.push(1); }, open() {} };
const PL = require('../../vivarium_workbench/static/plugin-loader.js');
const { loadPlugins } = PL;

(async () => {
  globalThis.fetch = async (u) => String(u).indexOf('manifest') >= 0
    ? ({ ok: true, json: async () => ([{ name: 'demo', css: [], js: [], panels: [
        { id: 'home', title: 'Dock', icon: 'board', mode: 'dock', entry: 'NoopDock', side: 'right' },
        { id: 'pg', title: 'Page', icon: 'page', mode: 'page', entry: 'NoopPage' },
        { id: 'win', title: 'Open', icon: 'link', mode: 'window', url: 'http://static/u' },
        { id: 'win2', title: 'Open2', icon: 'link', mode: 'window', route: '/open' },
      ] }]) })
    : ({ ok: true, json: async () => ({ url: 'http://x/y' }) });
  await loadPlugins();

  const by = (id) => regs.find((r) => r.id === id);
  // dock
  const d = by('home');
  assert(d, 'dock registered');
  assert.strictEqual(d.defaultMode, 'dock');
  assert(/viv-plugin-panel/.test(d.el.className));
  assert.strictEqual(d.launcherSel, '[data-plugin-panel="home"]');
  assert.deepStrictEqual(d.dockOpts.docks, ['left', 'right', 'bottom', 'top']);
  assert.strictEqual(d.dockOpts.defaultDock, 'right');
  assert(/vp-resize/.test(d.dockOpts.resizeHandle.className), 'grip');
  assert.strictEqual(typeof d.dockOpts.popout, 'function');
  assert.strictEqual(typeof d.dockOpts.onOpen, 'function');
  d.dockOpts.popout(); assert.strictEqual(globalThis.__popped, 'home');
  const launcher = ext.children[0].children.find((c) => /panels/.test(c.className)).children[0];
  click(launcher); assert.strictEqual(toggles.length, 1, 'launcher toggles once');
  assert.strictEqual(makeCalls, 0, 'no direct VivPanelDock.make for dock mode');
  // page
  const p = by('plugin-pg');
  assert(p, 'page registered as plugin-<id>');
  assert.strictEqual(p.defaultMode, 'page');
  assert(/viv-plugin-page/.test(p.el.className));
  assert.strictEqual(p.launcherSel, '[data-plugin-panel="pg"]');
  assert(!p.el.id, 'section id left for placePage to set');
  assert(p.el.children[0].className.indexOf('viv-plugin-page-body') >= 0);
  const r0 = renders; assert(r0 >= 2, 'body rendered');
  if (ctxCb) { ctxCb({}); assert(renders > r0, 're-render on context change'); }
  // window
  const w = by('win');
  assert.strictEqual(w.defaultMode, 'window');
  assert.strictEqual(w.launcherSel, '[data-plugin-panel="win"]');
  w.popout();
  assert.deepStrictEqual(opened[0], ['http://static/u', '_blank', 'noopener']);
  by('win2').popout();
  await new Promise((r) => setTimeout(r, 20));
  assert.deepStrictEqual(opened[1], ['http://x/y', '_blank', 'noopener']);

  // null ctl: click does not throw
  ctlToReturn = null;
  globalThis.fetch = async () => ({ ok: true, json: async () => ([{ name: 'demo2', css: [], js: [], panels: [
    { id: 'n', title: 'N', mode: 'dock', entry: 'NoopDock' }] }]) });
  await loadPlugins();
  const rows = ext.children.filter((c) => /viv-plugin-row/.test(c.className));
  const l2 = rows[rows.length - 1].children.find((c) => /panels/.test(c.className)).children[0];
  click(l2);

  // static: no direct dock.make in the three folded fns
  const src = fs.readFileSync(path.join(__dirname, '../../vivarium_workbench/static/plugin-loader.js'), 'utf8');
  ['makePanel', 'makePageView', 'makeWindowLauncher'].forEach((fn) => {
    const s = src.indexOf('function ' + fn + '(');
    const e = src.indexOf('\n  function ', s + 10);
    assert(!/\.make\(/.test(src.slice(s, e)), fn + ' must not call dock.make');
  });
  console.log('ok test_plugin_loader_surface');
})().catch((e) => { console.error(e); process.exit(1); });
