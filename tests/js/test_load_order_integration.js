// tests/js/test_load_order_integration.js — run with: node tests/js/test_load_order_integration.js
// Real script order from index.html.j2: chat-core.js, chat.js (parse) ... viv-surface.js (later),
// then DOMContentLoaded. Uses the REAL viv-surface.js (not a stub); only VivPanelDock.make and the
// DOM are faked. Regression: chat used to build synchronously at parse, when VivSurface was still
// undefined, so it never registered/docked and _openAiPanel/_aiSeedPrompt were never defined.
const assert = require('assert');
const path = require('path');
const S = (f) => path.join(__dirname, '../../vivarium_workbench/static', f);

function mkEl(id) {
  const listeners = {};
  const target = { id: id || '', _l: listeners, hidden: false, value: '', style: {}, dataset: {}, children: [],
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener(t, f) { (listeners[t] = listeners[t] || []).push(f); } };
  return new Proxy(target, {
    get(t, k) {
      if (k in t) return t[k];
      if (k === 'then' || typeof k === 'symbol') return undefined;
      if (k === 'querySelectorAll' || k === 'getElementsByTagName') return () => [];
      if (k === 'querySelector' || k === 'closest') return () => mkEl('');
      if (k === 'getBoundingClientRect') return () => ({ top: 0, left: 0, width: 0, height: 0, right: 0, bottom: 0 });
      if (k === 'textContent' || k === 'innerHTML' || k === 'className' || k === 'title') return '';
      return function () { return mkEl(''); };
    },
    set(t, k, v) { t[k] = v; return true; },
  });
}

const byId = {}; const dcl = [];
const get = (i) => (byId[i] = byId[i] || mkEl(i));
['viv-ai-panel', 'viv-ai', 'viv-ai-toggle', 'viv-ai-back'].forEach(get);
globalThis.window = globalThis;
globalThis.document = { readyState: 'loading', body: mkEl('body'), head: mkEl('head'),
  getElementById: get, querySelector: (s) => (byId[s.replace(/^#/, '')] || mkEl('')),
  querySelectorAll: () => [], createElement: () => mkEl(''),
  addEventListener(t, f) { if (t === 'DOMContentLoaded') dcl.push(f); } };
globalThis.location = { hostname: 'localhost', search: '', hash: '' };
const mem = {};
globalThis.localStorage = { getItem: (k) => (k in mem ? mem[k] : null), setItem(k, v) { mem[k] = String(v); }, removeItem(k) { delete mem[k]; } };
globalThis.sessionStorage = globalThis.localStorage;
globalThis.fetch = () => new Promise(() => {});
globalThis.__DASH_CONFIG__ = {};
globalThis.setTimeout = () => 0; globalThis.setInterval = () => 0;
globalThis.addEventListener = () => {};
let made = 0; const ctlFake = { open() {}, close() {}, toggle() {}, isOpen: () => false, didDrag: () => false };
globalThis.VivPanelDock = { make() { made++; return ctlFake; }, popout() {} };
globalThis.VivChatCore = require(S('chat-core.js'));

assert.strictEqual(globalThis.VivSurface, undefined);
require(S('chat.js'));            // template order: chat.js BEFORE viv-surface.js
require(S('viv-surface.js'));     // real VivSurface (readyState 'loading' -> registers its own DCL _init)
assert.ok(globalThis.VivSurface && typeof VivSurface.register === 'function');

// DOM becomes ready: DOMContentLoaded handlers fire in registration order.
document.readyState = 'interactive';
dcl.slice().forEach((f) => f());

assert.ok(VivSurface.get('chat'), 'chat registered with the real VivSurface');
assert.strictEqual(made, 1, 'chat docked exactly once (eager place on register; _init no-ops)');
assert.strictEqual(typeof window._openAiPanel, 'function');
assert.strictEqual(typeof window._aiSeedPrompt, 'function');
assert.deepStrictEqual(VivSurface._placed.filter((p) => p[0] === 'chat'), [['chat', 'dock']]);
console.log('ok test_load_order_integration');
