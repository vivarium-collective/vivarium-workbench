// tests/js/test_shell_feedback_no_reshow.js — run: node tests/js/test_shell_feedback_no_reshow.js
//
// Hub feedback occlusion regression. When the shell (vivaworkbench.org) opens a
// workspace's study page in a CROSS-ORIGIN iframe, the embed announces it OWNS
// feedback (VivaShellBridge "feedback:owned"); the shell hides its own duplicate
// chrome (toggle + count FAB). The embed then relays its saved feedback store up
// ("feedback:store") so the shell's aggregate export includes it.
//
// Bug: the shell's feedback:store handler called refreshChrome(), which re-showed
// the shell's #fb-fab purely from the (now non-zero) count — UN-hiding the FAB the
// handshake had just hidden. The shell's corner pill then painted over the embed's
// own feedback pill and intercepted the "export" click. It only happened AFTER
// feedback existed (count > 0) — exactly the reported "after I added feedback, an
// extra button on top occludes my feedback".
//
// This loads the real study-feedback.js into a shell (top) window, lets init()
// build the chrome and register the host handlers, then delivers the two bridge
// messages the embed sends and asserts the shell FAB stays hidden.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'study-feedback.js'), 'utf8');

function makeLocalStorage() {
  const m = new Map();
  return {
    get length() { return m.size; },
    key(i) { return Array.from(m.keys())[i] ?? null; },
    getItem(k) { return m.has(k) ? m.get(k) : null; },
    setItem(k, v) { m.set(k, String(v)); },
    removeItem(k) { m.delete(k); },
    _map: m,
  };
}

// A just-enough element: keeps id/style/class/children; getElementById finds any
// element ever appended anywhere (buildChrome appends toggle/fab/tray to body).
function makeShellWindow() {
  const REG = [];
  function el(tag) {
    const n = {
      tag, id: '', type: '', title: '', innerHTML: '', textContent: '', hidden: false,
      style: {}, children: [], _cls: new Set(),
      appendChild(c) { this.children.push(c); REG.push(c); return c; },
      addEventListener() {}, removeEventListener() {},
      setAttribute() {}, getAttribute() { return null; }, removeAttribute() {},
      querySelector() { return null; }, querySelectorAll() { return []; },
      closest() { return null; }, getBoundingClientRect() { return { height: 0 }; },
      remove() {},
    };
    n.classList = {
      add: (c) => n._cls.add(c), remove: (c) => n._cls.delete(c),
      contains: (c) => n._cls.has(c), toggle(c, on) { if (on === undefined ? n._cls.has(c) : !on) n._cls.delete(c); else n._cls.add(c); },
    };
    return n;
  }
  const panelOverview = el('div'); panelOverview.id = 'panel-overview';
  const body = el('body');
  const head = el('head');
  const document = {
    readyState: 'complete', referrer: '',
    body, head,
    createElement: el,
    getElementById(id) {
      if (id === 'panel-overview') return panelOverview;
      for (const n of REG) if (n && n.id === id) return n;
      if (body.id === id) return body;
      return null;
    },
    querySelector(sel) {
      if (sel === '#panel-overview') return panelOverview;
      return null;   // no main.study-page, no fb-style preexisting, etc.
    },
    querySelectorAll() { return []; },
    addEventListener() {}, removeEventListener() {},
  };
  const msgListeners = [];
  const ctx = {
    console, URL,
    setTimeout: (fn) => { return 0; },   // don't run deferred figure sweeps
    clearTimeout() {},
    // No window.MutationObserver → ensureFigObserver + the reHost watcher skip
    // (both are guarded / try-caught); the feedback:owned + feedback:store handlers
    // are registered regardless, which is what this test drives.
    __VIVA_FB_CONFIG__: {
      context: 'study', storeId: 's2',
      regions: [{ sel: '.x', key: () => 'x', label: () => 'x' }],
    },
    location: { origin: 'https://vivaworkbench.org' },
    localStorage: makeLocalStorage(),
    document,
    _origin: 'https://vivaworkbench.org',
  };
  ctx.window = ctx; ctx.self = ctx; ctx.top = ctx; ctx.parent = ctx;
  ctx.addEventListener = (type, fn) => { if (type === 'message') msgListeners.push(fn); };
  ctx.removeEventListener = () => {};
  ctx.postMessage = () => {};
  ctx._deliver = (type, payload) => {
    const ev = { data: { __vivaBridge: 'viva-bridge-1', type, payload }, source: {}, origin: 'https://viva-ecoli-studies.vivaworkbench.org' };
    msgListeners.forEach((fn) => { try { fn(ev); } catch (e) {} });
  };
  ctx._fab = () => document.getElementById('fb-fab');
  ctx._toggle = () => document.getElementById('fb-review-toggle');
  return ctx;
}

function load(ctx) { vm.createContext(ctx); vm.runInContext(SRC, ctx); }

let n = 0;
function t(name, fn) { fn(); n++; console.log('ok - ' + name); }

t('shell FAB does not re-appear when the embed relays feedback after claiming ownership', () => {
  const shell = makeShellWindow();
  load(shell);

  assert.ok(shell._fab(), 'init built the shell FAB');
  assert.ok(shell._toggle(), 'init built the shell review toggle');

  // Embed claims ownership → shell hides its duplicate chrome.
  shell._deliver('feedback:owned', {});
  assert.strictEqual(shell._fab().style.display, 'none', 'FAB hidden after feedback:owned');
  assert.strictEqual(shell._toggle().style.display, 'none', 'toggle hidden after feedback:owned');

  // Embed relays its 4-item store → shell merges it (count becomes 4). The FAB must
  // STAY hidden: the embed owns the visible pill while its study is the surface.
  const entries = { k1: { note: 'a' }, k2: { note: 'b' }, k3: { note: 'c' }, k4: { note: 'd' } };
  shell._deliver('feedback:store', { storeId: 's2', entries, meta: { context: 'study', title: 't' } });

  assert.strictEqual(shell._fab().style.display, 'none',
    'FAB stays hidden after the embed relays feedback (got "' + shell._fab().style.display + '")');
  assert.strictEqual(shell._toggle().style.display, 'none', 'toggle stays hidden too');
});

t('standalone (no embed ownership): FAB still shows itself when there is feedback', () => {
  // Guard against over-correction: on a page where no embed claims ownership, the
  // count-driven FAB must still appear (this is the normal single-surface behavior).
  const shell = makeShellWindow();
  load(shell);
  // Pre-seed a store so the count is non-zero, then trigger a refresh by delivering
  // a store merge WITHOUT a prior feedback:owned (so host chrome was never hidden).
  const entries = { k1: { note: 'a' }, k2: { note: 'b' } };
  shell._deliver('feedback:store', { storeId: 's9', entries, meta: { context: 'study' } });
  assert.strictEqual(shell._fab().style.display, 'flex',
    'FAB shows at count>0 when no embed owns feedback (got "' + shell._fab().style.display + '")');
});

console.log(n + ' passed');
