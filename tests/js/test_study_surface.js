// tests/js/test_study_surface.js — run with: node tests/js/test_study_surface.js
// study-panel.js registers the `study` tab with VivSurface — its own rail launcher
// (#viv-study-toggle), page/dock/window modes, and null-ctl (page/window) safe.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const SRC = path.join(__dirname, '../../vivarium_workbench/static/study-panel.js');

function mkEl(id) {
  const n = { id: id || '', children: [], style: {}, dataset: {}, textContent: '', _cls: new Set(),
    setAttribute() {}, getAttribute() { return null; }, appendChild(c) { return c; },
    querySelector() { return null; }, querySelectorAll() { return []; }, addEventListener() {},
    getBoundingClientRect() { return { height: 100 }; } };
  n.classList = { add: (c) => n._cls.add(c), remove: (c) => n._cls.delete(c), contains: (c) => n._cls.has(c), toggle() {} };
  return n;
}
function load(handle) {
  const reg = []; const byId = {};
  ['viv-study-panel', 'viv-study-frame', 'viv-study-name'].forEach((i) => { byId[i] = mkEl(i); });
  const head = mkEl('head');
  byId['viv-study-panel'].querySelector = (s) => (s === '.viv-study-head' ? head : null);
  const layout = mkEl('layout'), main = mkEl('main');
  globalThis.document = { readyState: 'complete', body: mkEl('body'),
    getElementById: (i) => byId[i] || null,
    querySelector: (s) => (s === '.viv-layout' ? layout : s === '.viv-main' ? main : null),
    addEventListener() {}, removeEventListener() {} };
  globalThis.window = globalThis;
  globalThis.innerHeight = 900;
  delete globalThis.StudyPanel; delete globalThis._openStudyPanel;
  globalThis.VivPanelDock = { make() { throw new Error('make must not be called'); } };
  globalThis.VivSurface = { register(d) { reg.push(d); return handle; } };
  delete require.cache[require.resolve(SRC)];
  require(SRC);
  return { reg, head };
}
function fakeCtl(open) {
  return { _o: !!open, opens: 0, expands: 0, close() { this._o = false; }, open() { this._o = true; this.opens++; },
    toggle() { this._o = !this._o; }, expand() { this.expands++; }, isOpen() { return this._o; },
    getDock() { return 'bottom'; }, openDockMenu() {} };
}
let n = 0;
function t(name, fn) { fn(); n++; console.log('ok - ' + name); }

t('registers study surface with rail launcher + page/dock/window modes', () => {
  const ctl = fakeCtl();
  const { reg, head } = load({ id: 'study', ctl });
  assert.strictEqual(reg.length, 1);
  const d = reg[0];
  assert.strictEqual(d.id, 'study');
  assert.strictEqual(d.defaultMode, 'dock');
  assert.strictEqual(d.panelSel, '#viv-study-panel');
  assert.strictEqual(d.pageSel, '#page-study');
  assert.strictEqual(d.launcherSel, '#viv-study-toggle');
  assert.ok(Array.isArray(d.allowedModes) && d.allowedModes.indexOf('page') >= 0, 'page mode allowed');
  const o = d.dockOpts;
  assert.ok(/^<svg /.test(o.ghostIcon));
  assert.strictEqual(o.docks.length, 4);
  assert.ok(o.docks.includes('bottom'));
  assert.deepStrictEqual(o.dragHandles, [head]);
  assert.strictEqual(o.resizeHandle, 'viv-study-resize-handle');
  assert.strictEqual(o.defaultDock, 'right');
  assert.deepStrictEqual(o.defaultSize, { side: 520, bottom: 440 });
  // onResize/onDock removed: the Study panel no longer coordinates the investigation
  // graph (the graph is its own dockable VIEW now — graph-panel.js).
  ['popout', 'onClose'].forEach((k) => assert.strictEqual(typeof o[k], 'function', k));
});

t('open / _openStudyPanel go through ctl', () => {
  const ctl = fakeCtl();
  load({ id: 'study', ctl });
  assert.strictEqual(ctl.isOpen(), false); // started closed
  StudyPanel.open('s1');
  assert.ok(ctl.opens >= 1 && ctl.expands >= 1);
  assert.strictEqual(StudyPanel.current(), 's1');
  ctl.close(); const before = ctl.opens;
  _openStudyPanel();
  assert.strictEqual(ctl.opens, before + 1);
});

t('null ctl (window mode): setup completes and API does not throw', () => {
  load({ id: 'study', ctl: null });
  StudyPanel.toggle(); StudyPanel.close(); StudyPanel.expand(); StudyPanel.open('x');
  assert.strictEqual(StudyPanel.isOpen(), false);
  _openStudyPanel();
});

t('no VivPanelDock.make( in study-panel.js', () => {
  assert.ok(!/VivPanelDock\.make\(/.test(fs.readFileSync(SRC, 'utf8')));
});
console.log(n + ' passed');
