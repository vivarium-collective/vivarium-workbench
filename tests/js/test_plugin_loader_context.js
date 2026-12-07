// run with: node tests/js/test_plugin_loader_context.js
const assert = require('assert');
function el(tag) {
  return { tagName: tag, children: [], style: {}, dataset: {}, classList: { add() {}, remove() {}, contains() { return false; } },
    setAttribute() {}, removeAttribute() {}, appendChild(c) { this.children.push(c); return c; }, querySelector() { return null; } };
}
const listeners = {};
globalThis.window = globalThis;
globalThis.location = { hash: '#run-r1', pathname: '/studies/s1' };
globalThis.addEventListener = (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); };
globalThis.document = { head: el('head'), documentElement: el('html'), readyState: 'complete', createElement: el,
  getElementById() { return null; }, querySelector() { return null; }, addEventListener() {} };
globalThis.fetch = () => Promise.reject(new Error('manifest off'));
require('../../vivarium_workbench/static/viv-context.js');
const panelContext = require('../../vivarium_workbench/static/plugin-loader.js').panelContext;
assert.ok(panelContext, 'loader must export panelContext');
(listeners.hashchange || []).forEach((f) => f());

const urls = [];
globalThis.fetch = (u) => { urls.push(u); return Promise.resolve({ ok: true, json: () => ({}) }); };
const ctx = panelContext('demo', el('div'));
assert.deepStrictEqual(ctx.context, globalThis.VivContext.get());
assert.strictEqual(ctx.context.run, 'r1');
let n = 0;
const off = ctx.onContextChange(() => n++);
globalThis.VivContext.set({ run: 'r2' });
assert.strictEqual(n, 1);
off();
globalThis.VivContext.set({ run: 'r3' });
assert.strictEqual(n, 1);

(async () => {
  await ctx.api('/x');
  assert.strictEqual(urls[0], '/api/plugins/demo/x?study=s1&run=r3');
  await ctx.api('/y?a=1');
  assert.strictEqual(urls[1], '/api/plugins/demo/y?a=1&study=s1&run=r3');
  console.log('ok test_plugin_loader_context');
})().catch((e) => { console.error(e); process.exit(1); });
