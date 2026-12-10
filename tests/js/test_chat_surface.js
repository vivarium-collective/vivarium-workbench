// tests/js/test_chat_surface.js — run with: node tests/js/test_chat_surface.js
// chat.js registers the 'chat' surface with VivSurface (dockKey 'ai' preserves saved layout),
// tolerates a null ctl (page/window mode), and no longer calls VivPanelDock.make directly.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const SRC = path.join(__dirname, '../../vivarium_workbench/static/chat.js');

assert.ok(!/VivPanelDock\.make\(/.test(fs.readFileSync(SRC, 'utf8')), 'chat.js must not call VivPanelDock.make(');

// Permissive element: any property is a no-op fn/element; known data props behave plainly.
function mkEl(id) {
  const listeners = {};
  const target = { id: id || '', _l: listeners, hidden: false, value: '', style: {}, dataset: {}, children: [],
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener(t, f) { (listeners[t] = listeners[t] || []).push(f); },
    click() { (listeners.click || []).forEach((f) => f({ preventDefault() {}, target: this, stopPropagation() {} })); } };
  const proxy = new Proxy(target, {
    get(t, k) {
      if (k in t) return t[k];
      if (k === 'then' || typeof k === 'symbol') return undefined;
      if (k === 'querySelector' || k === 'closest' || k === 'firstElementChild' || k === 'parentNode') return typeof k === 'string' && k !== 'querySelector' && k !== 'closest' ? mkEl('') : () => mkEl('');
      if (k === 'querySelectorAll' || k === 'getElementsByTagName') return () => [];
      if (k === 'getBoundingClientRect') return () => ({ top: 0, left: 0, width: 0, height: 0, right: 0, bottom: 0 });
      if (k === 'textContent' || k === 'innerHTML' || k === 'className' || k === 'title') return '';
      return function () { return mkEl(''); };
    },
    set(t, k, v) { t[k] = v; return true; },
  });
  return proxy;
}

function load(opts) {
  const byId = {}; const reg = [];
  const get = (i) => (byId[i] = byId[i] || mkEl(i));
  ['viv-ai-panel', 'viv-ai', 'viv-ai-toggle', 'viv-ai-back'].forEach(get);
  const layout = mkEl('layout'), main = mkEl('main');
  globalThis.window = globalThis;
  globalThis.document = { readyState: 'complete', body: mkEl('body'), head: mkEl('head'),
    getElementById: get, querySelector: (s) => (s === '.viv-layout' ? layout : s === '.viv-main' ? main : mkEl('')),
    querySelectorAll: () => [], createElement: () => mkEl(''), addEventListener() {} };
  globalThis.location = { hostname: 'localhost', search: '', hash: '' };
  const mem = {};
  globalThis.localStorage = { getItem: (k) => (k in mem ? mem[k] : null), setItem(k, v) { mem[k] = String(v); }, removeItem(k) { delete mem[k]; } };
  globalThis.sessionStorage = globalThis.localStorage;
  globalThis.fetch = () => new Promise(() => {});
  globalThis.__DASH_CONFIG__ = {};
  globalThis.setTimeout = () => 0; globalThis.setInterval = () => 0;
  globalThis.addEventListener = () => {};
  delete globalThis._openAiPanel; delete globalThis._aiSeedPrompt;
  globalThis.VivChatCore = require('../../vivarium_workbench/static/chat-core.js');
  const dockCalls = { popout: null };
  globalThis.VivPanelDock = { make() { throw new Error('chat must not call make'); }, popout(k) { dockCalls.popout = k; return { closed: false }; } };
  const handle = { id: 'chat', ctl: opts.ctl };
  globalThis.VivSurface = { register(d) { reg.push(d); return handle; } };
  delete require.cache[require.resolve(SRC)];
  require(SRC);
  return { reg, byId, dockCalls };
}

let n = 0;
function t(name, fn) { fn(); n++; }
function ctlFake() {
  return { opens: 0, closes: 0, open() { this.opens++; }, close() { this.closes++; }, toggle() {}, isOpen: () => false, didDrag: () => false };
}

t('registers chat with dockKey ai and preserved dockOpts', () => {
  const { reg } = load({ ctl: ctlFake() });
  assert.strictEqual(reg.length, 1);
  const d = reg[0];
  assert.strictEqual(d.id, 'chat');
  assert.strictEqual(d.defaultMode, 'dock');
  assert.strictEqual(d.panelSel, '#viv-ai-panel');
  assert.strictEqual(d.launcherSel, '#viv-ai-toggle');
  assert.strictEqual(d.dockKey, 'ai');
  const o = d.dockOpts;
  assert.deepStrictEqual(o.docks, ['left', 'right', 'bottom']);
  assert.strictEqual(o.resizeHandle, 'viv-ai-resize');
  assert.ok(o.ghostIcon);
  assert.strictEqual(o.defaultDock, 'right');
  assert.deepStrictEqual(o.defaultSize, { side: 440, bottom: 320 });
  assert.strictEqual(o.layoutEvent, 'viv:ai-layout');
  ['popout', 'onOpen', 'onClose'].forEach((k) => assert.strictEqual(typeof o[k], 'function', k));
});

t('dockKey reaches make as key ai while the surface id stays chat', () => {
  const { reg } = load({ ctl: ctlFake() });
  const made = [];
  globalThis.VivPanelDock = { make(o) { made.push(o); return ctlFake(); }, popout() {} };
  delete require.cache[require.resolve('../../vivarium_workbench/static/viv-surface.js')];
  const S = require('../../vivarium_workbench/static/viv-surface.js');
  S.register(reg[0]);
  S.place('chat', 'dock');
  assert.strictEqual(S.get('chat').id, 'chat');
  assert.ok(made.length >= 1);
  assert.strictEqual(made[made.length - 1].key, 'ai');
});

t('_openAiPanel opens via ctl', () => {
  const c = ctlFake();
  load({ ctl: c });
  window._openAiPanel();
  assert.strictEqual(c.opens, 1);
});

t('_aiSeedPrompt opens via ctl when present', () => {
  const c = ctlFake();
  load({ ctl: c });
  window._aiSeedPrompt('hello');
  assert.strictEqual(c.opens, 1);
});

t('null ctl: launcher click does not toggle the inline panel (viv-surface owns it)', () => {
  const { byId } = load({ ctl: null });
  const p = byId['viv-ai-panel'];
  p.hidden = false;
  byId['viv-ai-toggle'].click();
  assert.strictEqual(p.hidden, false);
});

t('ctl present: launcher click still toggles via setOpen', () => {
  const c = ctlFake();
  const { byId } = load({ ctl: c });
  byId['viv-ai-panel'].hidden = true;
  byId['viv-ai-toggle'].click();
  assert.strictEqual(c.opens, 1);
});

t('null ctl (page/window mode): toggle, _openAiPanel, _aiSeedPrompt do not throw', () => {
  const { byId } = load({ ctl: null });
  window._openAiPanel();
  window._aiSeedPrompt('hello');
  byId['viv-ai-toggle'].click();
  byId['viv-ai-toggle'].click();
});

console.log('ok test_chat_surface (' + n + ' tests)');
