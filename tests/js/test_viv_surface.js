// tests/js/test_viv_surface.js — run with: node tests/js/test_viv_surface.js
// VivSurface registry + deferred placement (Task 1: place() is a recording stub).
const assert = require('assert');
const path = require('path');

const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};

function fresh() {
  Object.keys(store).forEach((k) => delete store[k]);
  delete globalThis._workspaceName;
  delete globalThis.VivSurface;
  const p = path.join(__dirname, '../../vivarium_workbench/static/viv-surface.js');
  delete require.cache[require.resolve(p)];
  return require(p);
}
function spy(S) {
  const calls = [];
  S.place = function (id, mode) { calls.push([id, mode]); };
  return calls;
}

let n = 0;
function t(name, fn) { fn(); n++; console.log('ok - ' + name); }

t('register then surfaces()/get()', () => {
  const S = fresh();
  const h = S.register({ id: 'foo', defaultMode: 'page' });
  assert.ok(h && typeof h === 'object');
  assert.strictEqual(S.surfaces().length, 1);
  assert.strictEqual(S.get('foo').id, 'foo');
  assert.strictEqual(S.get('nope'), null);
});

t('register before _init is placed when _init runs', () => {
  const S = fresh(); const calls = spy(S);
  S.register({ id: 'foo', defaultMode: 'page' });
  assert.deepStrictEqual(calls, []);
  S._init();
  assert.deepStrictEqual(calls, [['foo', 'page']]);
});

t('register after _init is placed immediately', () => {
  const S = fresh(); const calls = spy(S);
  S._init();
  S.register({ id: 'late', defaultMode: 'dock' });
  assert.deepStrictEqual(calls, [['late', 'dock']]);
});

t('_init is idempotent', () => {
  const S = fresh(); const calls = spy(S);
  S.register({ id: 'foo', defaultMode: 'page' });
  S._init(); S._init();
  assert.strictEqual(calls.length, 1);
});

t('stored override wins; else defaultMode', () => {
  let S = fresh(); let calls = spy(S);
  globalThis._workspaceName = 'ws';
  store['viv.rail.placement.ws'] = JSON.stringify({ foo: 'dock' });
  S.register({ id: 'foo', defaultMode: 'page' });
  S._init();
  assert.deepStrictEqual(calls, [['foo', 'dock']]);
  S = fresh(); calls = spy(S);
  S.register({ id: 'foo', defaultMode: 'page' });
  S._init();
  assert.deepStrictEqual(calls, [['foo', 'page']]);
});

t('corrupt storage tolerated', () => {
  const S = fresh(); const calls = spy(S);
  store['viv.rail.placement.default'] = '{not json';
  S.register({ id: 'foo', defaultMode: 'window' });
  S._init();
  assert.deepStrictEqual(calls, [['foo', 'window']]);
});

t('default place stub records calls', () => {
  const S = fresh();
  S.place('x', 'page');
  assert.deepStrictEqual(S._placed, [['x', 'page']]);
});

console.log(n + ' passed');
