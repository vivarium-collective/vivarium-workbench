// Unit test for VivaShellBridge — the reusable shell↔embedded-workspace postMessage
// protocol shipped in static/study-feedback.js. Loads the real source into two
// isolated window contexts (a "host" top window and an "embedded" cross-origin
// child), routes postMessage between them, and asserts the handshake the hub
// feedback fix relies on: an embedded study announces "feedback:owned" to the
// shell, and the shell can address that child back on its own origin.
//
// (scripts/run_js_tests.sh runs tests/js/test_*.js; this file throws on failure.)
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'study-feedback.js'), 'utf8');

const SHELL_ORIGIN = 'https://vivaworkbench.org';
const CHILD_ORIGIN = 'https://vivarium-collective.github.io';

// The window whose bridge code is "currently" running — so a target window's
// postMessage can stamp the correct source/origin on the delivered event, the
// way a browser engine does.
let CURRENT = null;
function asSender(win, fn) { CURRENT = win; try { return fn(); } finally { CURRENT = null; } }

function makeWindow(origin, referrer, isTop) {
  const msgListeners = [];
  const ctx = {
    console,
    URL,
    setTimeout: function () { return 0; },   // don't run deferred work in the test
    clearTimeout: function () {},
    __VIVA_FB_CONFIG__: { context: 'study', regions: [{ sel: '.x', key: function () { return 'x'; }, label: function () { return 'x'; } }] },
    location: { origin: origin },
    document: {
      readyState: 'complete',
      referrer: referrer || '',
      // querySelector returns null so the feedback init() early-returns at its
      // study-page gate — we exercise VivaShellBridge directly, not the chrome.
      querySelector: function () { return null; },
      getElementById: function () { return null; },
      addEventListener: function () {},
    },
    _origin: origin,
    _lastPostTargetOrigin: null,
  };
  ctx.window = ctx;
  ctx.self = ctx;
  ctx.addEventListener = function (type, fn) { if (type === 'message') msgListeners.push(fn); };
  ctx.removeEventListener = function () {};
  ctx.postMessage = function (data, targetOrigin) {
    ctx._lastPostTargetOrigin = targetOrigin;
    const ev = { data: data, source: CURRENT, origin: CURRENT ? CURRENT._origin : '' };
    msgListeners.forEach(function (fn) { try { fn(ev); } catch (e) { /* bridge swallows handler errors */ } });
  };
  ctx._deliverRaw = function (data) {   // deliver an arbitrary (possibly untagged) message
    const ev = { data: data, source: {}, origin: 'https://evil.example' };
    msgListeners.forEach(function (fn) { try { fn(ev); } catch (e) {} });
  };
  // top vs embedded is decided by self === top at load time.
  ctx.top = isTop ? ctx : { __foreignTop: true };
  ctx.parent = isTop ? ctx : null;   // set below for the child
  return ctx;
}

function load(ctx) { vm.createContext(ctx); vm.runInContext(SRC, ctx); }

function assert(cond, msg) { if (!cond) { throw new Error('FAIL: ' + msg); } }

// ── set up a shell (top) and a cross-origin embedded child ──────────────────
const shell = makeWindow(SHELL_ORIGIN, '', true);
const child = makeWindow(CHILD_ORIGIN, SHELL_ORIGIN, false);
child.parent = shell;   // embedded → its parent is the shell

load(shell);
load(child);

assert(shell.VivaShellBridge, 'shell exposes VivaShellBridge');
assert(child.VivaShellBridge, 'child exposes VivaShellBridge');
assert(shell.VivaShellBridge.role === 'host', 'top window role is "host", got ' + shell.VivaShellBridge.role);
assert(child.VivaShellBridge.role === 'embedded', 'framed window role is "embedded", got ' + child.VivaShellBridge.role);

// ── embedded → shell: the "feedback:owned" handshake ────────────────────────
let owned = null;
shell.VivaShellBridge.on('feedback:owned', function (payload, ev) { owned = { payload: payload, origin: ev.origin }; });
asSender(child, function () { child.VivaShellBridge.toParent('feedback:owned', { study: 's1' }); });

assert(owned !== null, 'shell received the child\'s feedback:owned announcement');
assert(owned.payload && owned.payload.study === 's1', 'announcement payload is delivered intact');
assert(owned.origin === CHILD_ORIGIN, 'shell sees the child\'s real (browser-set) origin, got ' + owned.origin);

// ── shell → the child it now knows: addressable back on its own origin ──────
let review = null;
child.VivaShellBridge.on('review:set', function (payload) { review = payload; });
asSender(shell, function () { shell.VivaShellBridge.toChildren('review:set', { on: true }); });

assert(review !== null, 'child received shell→children message after it had spoken');
assert(review.on === true, 'child message payload delivered intact');
assert(child._lastPostTargetOrigin === CHILD_ORIGIN,
  'shell targets the child on its own origin (not a wildcard), got ' + child._lastPostTargetOrigin);

// ── a message without the bridge tag is ignored ─────────────────────────────
let strayFired = false;
shell.VivaShellBridge.on('spoof', function () { strayFired = true; });
shell._deliverRaw({ type: 'spoof', payload: { x: 1 } });              // no __vivaBridge tag
shell._deliverRaw({ __vivaBridge: 'not-ours', type: 'spoof' });       // wrong tag
assert(strayFired === false, 'untagged / wrong-tag messages are ignored');

// ── an embedded page never adopts a child itself (one-way: only top learns) ──
let childLearned = false;
child.VivaShellBridge.on('feedback:owned', function () { childLearned = true; });
// simulate the shell replying to the child (host→child); the child must still
// just fire its handler, not try to broadcast to "children" of its own.
asSender(shell, function () { shell.VivaShellBridge.toChildren('feedback:owned', {}); });
assert(childLearned === true, 'child handles inbound host messages');

console.log('ok - VivaShellBridge handshake + origin targeting + tag filtering');
