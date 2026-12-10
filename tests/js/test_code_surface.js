// tests/js/test_code_surface.js — run with: node tests/js/test_code_surface.js
// process-code.js registers the single-panel `code` tool with VivSurface (dockOpts passthrough)
// instead of calling VivPanelDock.make directly, and is null-ctl safe in page/window mode.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const SRC = path.join(__dirname, '../../vivarium_workbench/static/process-code.js');

function mkEl(id) {
  const n = {
    id: id || '', children: [], style: {}, dataset: {}, innerHTML: '', textContent: '', value: '', options: [],
    _l: {}, _cls: new Set(), classList: null,
    setAttribute() {}, getAttribute() { return null; }, removeAttribute() {},
    appendChild(c) { this.children.push(c); return c; },
    querySelector() { return null; }, querySelectorAll() { return []; },
    addEventListener(t, f) { (this._l[t] = this._l[t] || []).push(f); },
    click() { (this._l.click || []).forEach((f) => f({ preventDefault() {} })); },
  };
  n.classList = { add: (c) => n._cls.add(c), remove: (c) => n._cls.delete(c), contains: (c) => n._cls.has(c), toggle(c, on) { on ? n._cls.add(c) : n._cls.delete(c); } };
  return n;
}

function load(surfaceHandle) {
  const reg = [];
  const byId = {};
  ['viv-code-rail', 'viv-code-toggle'].forEach((i) => { byId[i] = mkEl(i); });
  const layout = mkEl('layout'), main = mkEl('main');
  layout.querySelector = (s) => (s === '.viv-main' ? main : null);
  const doc = {
    readyState: 'complete', body: mkEl('body'), head: mkEl('headtag'),
    getElementById: (i) => byId[i] || null,
    querySelector: (s) => (s === '.viv-layout' ? layout : s === '.viv-main' ? main : null),
    querySelectorAll: () => [],
    createElement: () => mkEl(''), addEventListener() {},
  };
  globalThis.document = doc;
  globalThis.window = globalThis;
  globalThis.location = { search: '', hash: '' };
  globalThis.localStorage = { getItem: () => null, setItem() {} };
  globalThis.fetch = () => new Promise(() => {});
  globalThis.setInterval = () => 0;
  globalThis.setTimeout = () => 0;
  delete globalThis.ProcessCode;
  const dockCalls = { made: 0, popout: null };
  globalThis.VivChatCore = {};
  globalThis.VivPanelDock = { make() { dockCalls.made++; return null; }, popout(k) { dockCalls.popout = k; return { closed: false }; } };
  globalThis.VivSurface = { register(d) { reg.push(d); return surfaceHandle; } };
  delete require.cache[require.resolve(SRC)];
  require(SRC);
  return { reg, byId, dockCalls };
}

function fakeCtl() {
  return { _o: false, opens: 0, toggles: 0, closes: 0,
    open() { this._o = true; this.opens++; }, close() { this._o = false; this.closes++; },
    toggle() { this._o = !this._o; this.toggles++; }, isOpen() { return this._o; }, didDrag() { return false; } };
}

let n = 0;
function t(name, fn) { fn(); n++; console.log('ok - ' + name); }

t('registers code surface with dock default + dockOpts', () => {
  const ctl = fakeCtl();
  const { reg, dockCalls } = load({ id: 'code', ctl });
  assert.strictEqual(reg.length, 1);
  const d = reg[0];
  assert.strictEqual(d.id, 'code');
  assert.strictEqual(d.group, 'study-tools');
  assert.strictEqual(d.defaultMode, 'dock');
  assert.deepStrictEqual(d.allowedModes, ['page', 'dock', 'window']);
  assert.strictEqual(d.panelSel, '#viv-code-rail');
  assert.strictEqual(d.launcherSel, '#viv-code-toggle');
  assert.strictEqual(d.label, 'Code');
  const o = d.dockOpts;
  assert.ok(o.ghostIcon);
  assert.deepStrictEqual(o.docks, ['left', 'right', 'bottom', 'top']);
  assert.strictEqual(o.resizeHandle, 'viv-code-resize-handle');
  assert.deepStrictEqual(o.dragHandles, ['.viv-code-head']);
  assert.strictEqual(o.defaultDock, 'right');
  assert.deepStrictEqual(o.defaultSize, { side: 460, bottom: 320 });
  ['popout', 'onOpen', 'onResize', 'onDock'].forEach((k) => assert.strictEqual(typeof o[k], 'function', k));
  assert.ok(!('onClose' in o));
  assert.strictEqual(dockCalls.made, 0, 'module itself does not call make');
});

t('ctl wired from h.ctl: API opens/toggles, launcher toggles once', () => {
  const ctl = fakeCtl();
  const { byId } = load({ id: 'code', ctl });
  globalThis.ProcessCode.toggle();
  assert.strictEqual(ctl.toggles, 1);
  byId['viv-code-toggle'].click();
  assert.strictEqual(ctl.toggles, 2);
});

t('null ctl (page/window mode): launcher click does not throw or toggle', () => {
  const { byId } = load({ id: 'code', ctl: null });
  byId['viv-code-toggle'].click();
  globalThis.ProcessCode.toggle();
});

t('no direct VivPanelDock.make( in process-code.js', () => {
  const src = fs.readFileSync(SRC, 'utf8');
  assert.ok(!/VivPanelDock\.make\(/.test(src));
  assert.ok(/VivSurface\.register\(/.test(src));
});

console.log(n + ' passed');
