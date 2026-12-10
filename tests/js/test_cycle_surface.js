// tests/js/test_cycle_surface.js — run with: node tests/js/test_cycle_surface.js
// discovery-cycle.js registers the single-panel `cycle` tool with VivSurface (dockOpts passthrough)
// instead of calling VivPanelDock.make directly, and is null-ctl safe in page/window mode.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const SRC = path.join(__dirname, '../../vivarium_workbench/static/discovery-cycle.js');

function mkEl(id) {
  const n = {
    id: id || '', children: [], style: {}, dataset: {}, innerHTML: '', textContent: '', options: [],
    _l: {}, _cls: new Set(),
    classList: null,
    setAttribute() {}, getAttribute() { return null; },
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
  ['viv-cycle-panel', 'viv-cycle-body', 'viv-cycle-toggle'].forEach((i) => { byId[i] = mkEl(i); });
  const head = mkEl('head');
  byId['viv-cycle-panel'].querySelector = (s) => (s === '.viv-cycle-head' ? head : null);
  const layout = mkEl('layout'), main = mkEl('main');
  const doc = {
    readyState: 'complete', body: mkEl('body'), head: mkEl('headtag'),
    getElementById: (i) => byId[i] || null,
    querySelector: (s) => (s === '.viv-layout' ? layout : s === '.viv-main' ? main : null),
    createElement: () => mkEl(''), addEventListener() {},
  };
  globalThis.document = doc;
  globalThis.window = globalThis;
  globalThis.location = { search: '', hash: '' };
  globalThis.localStorage = { getItem: () => null, setItem() {} };
  globalThis.fetch = () => new Promise(() => {});
  globalThis.setInterval = () => 0;
  globalThis.setTimeout = () => 0;
  delete globalThis.CyclePanel; delete globalThis._openCyclePanel;
  const dockCalls = { made: 0, popout: null };
  globalThis.VivPanelDock = { make() { dockCalls.made++; return null; }, popout(k) { dockCalls.popout = k; return { closed: false }; } };
  globalThis.VivSurface = { register(d) { reg.push(d); return surfaceHandle; } };
  delete require.cache[require.resolve(SRC)];
  require(SRC);
  return { reg, byId, head, dockCalls };
}

function fakeCtl() {
  return { _o: false, opens: 0, toggles: 0, closes: 0,
    open() { this._o = true; this.opens++; }, close() { this._o = false; this.closes++; },
    toggle() { this._o = !this._o; this.toggles++; }, isOpen() { return this._o; }, didDrag() { return false; } };
}

let n = 0;
function t(name, fn) { fn(); n++; console.log('ok - ' + name); }

t('registers cycle surface with dock default + dockOpts', () => {
  const ctl = fakeCtl();
  const { reg, head, dockCalls } = load({ id: 'cycle', ctl });
  assert.strictEqual(reg.length, 1);
  const d = reg[0];
  assert.strictEqual(d.id, 'cycle');
  assert.strictEqual(d.group, 'study-tools');
  assert.strictEqual(d.defaultMode, 'dock');
  assert.deepStrictEqual(d.allowedModes, ['page', 'dock', 'window']);
  assert.strictEqual(d.panelSel, '#viv-cycle-panel');
  assert.strictEqual(d.launcherSel, '#viv-cycle-toggle');
  assert.strictEqual(d.label, 'Discovery cycle');
  const o = d.dockOpts;
  assert.ok('ghostIcon' in o);
  assert.deepStrictEqual(o.docks, ['right', 'left', 'bottom', 'top']);
  assert.strictEqual(o.resizeHandle, 'viv-cycle-resize-handle');
  assert.deepStrictEqual(o.dragHandles, [head]);
  assert.strictEqual(o.defaultDock, 'right');
  assert.deepStrictEqual(o.defaultSize, { side: 440, bottom: 340 });
  ['popout', 'onOpen', 'onClose'].forEach((k) => assert.strictEqual(typeof o[k], 'function', k));
  assert.strictEqual(dockCalls.made, 0, 'module itself does not call make');
  // custom popout: pops the window and closes the docked ctl
  o.popout();
  assert.strictEqual(dockCalls.popout, 'cycle');
  assert.strictEqual(ctl.closes, 1);
});

t('ctl wired from h.ctl: _openCyclePanel opens, launcher toggles once', () => {
  const ctl = fakeCtl();
  const { byId } = load({ id: 'cycle', ctl });
  globalThis._openCyclePanel();
  assert.strictEqual(ctl.opens, 1);
  byId['viv-cycle-toggle'].click();
  assert.strictEqual(ctl.toggles, 1);
  assert.strictEqual(globalThis.CyclePanel.isOpen(), ctl.isOpen());
});

t('null ctl (page/window mode): launcher click and API do not throw', () => {
  const { byId } = load({ id: 'cycle', ctl: null });
  byId['viv-cycle-toggle'].click();
  globalThis._openCyclePanel();
  globalThis.CyclePanel.toggle();
  assert.strictEqual(globalThis.CyclePanel.isOpen(), false);
});

t('no direct VivPanelDock.make( in discovery-cycle.js', () => {
  const src = fs.readFileSync(SRC, 'utf8');
  assert.ok(!/VivPanelDock\.make\(/.test(src));
  assert.ok(/VivSurface\.register\(/.test(src));
});

console.log(n + ' passed');
