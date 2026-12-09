// tests/js/test_mobile_panels_discovery.js — run with: node tests/js/test_mobile_panels_discovery.js
// mobile-panels.js discovers panels from VivPanelDock.panels() and exposes pure seams
// (_relevant, _openOnly) on window.VivMobilePanels.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

// readyState 'loading' + no-op addEventListener => the IIFE never builds the DOM bar.
globalThis.document = {
  readyState: 'loading', body: null,
  addEventListener() {}, getElementById() { return null; },
  querySelector() { return null; }, querySelectorAll() { return []; },
};
globalThis.window = globalThis;
globalThis.location = { hash: '' };

// Launcher stubs shaped for the real rendered(): present && !hidden && getClientRects().length
const shown = { hidden: false, getClientRects() { return [{}]; } };
const gone = { hidden: false, getClientRects() { return []; } };

function mk(key, launcher, open) {
  const p = { key, label: key, icon: '<svg/>', launcher, calls: [],
    isOpen() { return open; },
    setOpen(v) { this.calls.push(v); open = v; } };
  return p;
}
const chat = mk('chat', shown, false);
const code = mk('code', gone, false);
const study = mk('study', null, true);
const graph = mk('graph', null, false);
const all = [chat, code, study, graph];
globalThis.VivPanelDock = { panels() { return all; } };

require(path.join(__dirname, '../../vivarium_workbench/static/mobile-panels.js'));
const M = globalThis.VivMobilePanels;
assert(M && typeof M._relevant === 'function' && typeof M._openOnly === 'function', 'seams exposed');

const keys = M._relevant(all).map((p) => p.key);
assert.deepStrictEqual(keys, ['chat', 'study']);

M._openOnly('chat');
assert.deepStrictEqual(chat.calls, [true]);
assert.deepStrictEqual(study.calls, [false]);
assert.deepStrictEqual(code.calls, []);
assert.deepStrictEqual(graph.calls, []);

M._openOnly('');
assert.deepStrictEqual(chat.calls, [true, false]);

// Fallback: no panels() => no throw, nothing relevant.
globalThis.VivPanelDock = {};
assert.deepStrictEqual(M._relevant([]), []);
M._openOnly('chat');
M.refresh();
console.log('ok test_mobile_panels_discovery');
