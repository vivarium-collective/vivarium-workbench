// tests/js/test_viv_surface_dock.js — run with: node tests/js/test_viv_surface_dock.js
const assert = require('assert');
const store = {};
globalThis.localStorage = { getItem(k) { return k in store ? store[k] : null; }, setItem(k, v) { store[k] = String(v); } };

function node() { return { _l: {}, addEventListener(t, f) { (this._l[t] = this._l[t] || []).push(f); },
  click() { (this._l.click || []).forEach((f) => f({ preventDefault() {} })); } }; }
const layout = node(), mainEl = node(), panel = node(), launcher = node();
const map = { '.viv-layout': layout, '.viv-main': mainEl, '#studies-link': launcher };
globalThis.document = { readyState: 'complete', querySelector: (s) => map[s] || null, getElementById: () => null, addEventListener() {} };

const made = [];
let toggles = 0;
const ctl = { toggle() { toggles++; }, open() {}, close() {}, isOpen() { return false; } };
globalThis.VivPanelDock = { make(o) { made.push(o); return ctl; }, popout() {} };

const S = require('../../vivarium_workbench/static/viv-surface.js');
const build = function () {};
const h = S.register({ id: 'studies', label: 'Studies', el: panel, launcherSel: '#studies-link',
  defaultMode: 'dock', side: 'right', resizeHandle: 'rh', build });
assert.strictEqual(h.id, 'studies');
assert.strictEqual(h.ctl, null);

S.place('studies', 'dock');
assert.strictEqual(made.length, 1);
const o = made[0];
assert.strictEqual(o.key, 'studies');
assert.strictEqual(o.panel, panel);
assert.strictEqual(o.layout, layout);
assert.strictEqual(o.mainEl, mainEl);
assert.strictEqual(o.label, 'Studies');
assert.strictEqual(o.launcher, launcher);
assert.strictEqual(o.resizeHandle, 'rh');
assert.deepStrictEqual(o.docks, ['left', 'right', 'bottom', 'top']);
assert.strictEqual(o.defaultDock, 'right');
assert.strictEqual(typeof o.popout, 'function');
assert.strictEqual(o.onOpen, build);
assert.strictEqual(h.ctl, ctl);

launcher.click();
assert.strictEqual(toggles, 1);
S.place('studies', 'dock'); // double place must not double-bind
launcher.click();
assert.strictEqual(toggles, 2);
console.log('ok test_viv_surface_dock');

// dockKey: key defaults to id (regression for studies/cycle); an explicit dockKey wins while
// the surface id stays put.
{
  const before = made.length;
  S.register({ id: 'nokey', label: 'N', el: panel, defaultMode: 'dock' });
  S.place('nokey', 'dock');
  assert.strictEqual(made[before].key, 'nokey');
  S.register({ id: 'chat', label: 'Chat', el: panel, defaultMode: 'dock', dockKey: 'ai' });
  S.place('chat', 'dock');
  assert.strictEqual(made[before + 1].key, 'ai');
  assert.strictEqual(S.get('chat').id, 'chat');
  console.log('dockKey ok');
}
