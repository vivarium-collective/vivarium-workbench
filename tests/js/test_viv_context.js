// run with: node tests/js/test_viv_context.js
const assert = require('assert');
const listeners = {};
globalThis.window = globalThis;
globalThis.location = { hash: '', pathname: '/' };
globalThis.addEventListener = (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); };
const fire = (ev) => (listeners[ev] || []).forEach((f) => f());
require('../../vivarium_workbench/static/viv-context.js');
const C = globalThis.VivContext;

assert.deepStrictEqual(C.get(), {});
location.hash = '#run-r42'; fire('hashchange');
assert.strictEqual(C.get().run, 'r42');
location.pathname = '/studies/my-study'; location.hash = '#investigations?investigation=inv1&run=r7'; fire('hashchange');
assert.deepStrictEqual(C.get(), { run: 'r7', study: 'my-study', investigation: 'inv1' });

let seen = [];
const off = C.onChange((c) => seen.push(c));
C.set({ run: 'r9' });
assert.strictEqual(seen.length, 1);
assert.strictEqual(seen[0].run, 'r9');
assert.strictEqual(C.get().run, 'r9');
C.set({ run: 'r9' });                       // no change -> no event
assert.strictEqual(seen.length, 1);
off();
C.set({ run: 'r10' });
assert.strictEqual(seen.length, 1);
console.log('ok test_viv_context');
