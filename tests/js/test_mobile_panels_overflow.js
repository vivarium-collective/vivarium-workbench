// tests/js/test_mobile_panels_overflow.js — run with: node tests/js/test_mobile_panels_overflow.js
// Core + "More" overflow: _barModel splitter, More-item routing, single-open over ALL panels.
const assert = require('assert');
const path = require('path');

globalThis.document = {
  readyState: 'loading', body: null,
  addEventListener() {}, getElementById() { return null; },
  querySelector() { return null; }, querySelectorAll() { return []; },
};
globalThis.window = globalThis;
globalThis.location = { hash: '' };

const shown = { hidden: false, getClientRects() { return [{}]; } };
function mk(key, launcher, open) {
  return { key, label: key, icon: '<svg/>', launcher, calls: [],
    isOpen() { return open; },
    setOpen(v) { this.calls.push(v); open = v; } };
}
const ps = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'].map((k) => mk(k, shown, false));
const hidden = mk('zz', null, true); // NOT relevant-by-launcher but open
globalThis.VivPanelDock = { panels() { return ps.concat([hidden]); } };

require(path.join(__dirname, '../../vivarium_workbench/static/mobile-panels.js'));
const M = globalThis.VivMobilePanels;
assert(typeof M._barModel === 'function', '_barModel exposed');
assert(typeof M._pickMore === 'function', '_pickMore exposed');

let m = M._barModel(ps, '', 5);
assert.deepStrictEqual(m.inline.map((p) => p.key), ['a', 'b', 'c', 'd', 'e']);
assert.deepStrictEqual(m.more.map((p) => p.key), ['f', 'g', 'h']);
assert.strictEqual(m.moreActive, false);

m = M._barModel(ps, 'g', 5);
assert.strictEqual(m.moreActive, true);
m = M._barModel(ps, 'b', 5);
assert.strictEqual(m.moreActive, false);

// no overflow when within cap
m = M._barModel(ps.slice(0, 3), 'a', 5);
assert.strictEqual(m.more.length, 0);
assert.strictEqual(m.moreActive, false);

// tapping a More item routes to _openOnly(key)
M._pickMore('g');
assert.deepStrictEqual(ps[6].calls, [true]);
assert.deepStrictEqual(hidden.calls, [false]); // open non-relevant panel is closed too

// _openOnly iterates ALL discovered panels (open panel outside the relevant set)
hidden.calls.length = 0;
const h2 = mk('zz2', null, true);
globalThis.VivPanelDock = { panels() { return ps.concat([h2]); } };
M._openOnly('a');
assert.deepStrictEqual(h2.calls, [false]);

// Fit arithmetic: Content + CAP + More buttons at 56px min + 2px gaps + 8px padding <= 360px.
assert.strictEqual(M.CAP, 4);
assert((M.CAP + 2) * 56 + (M.CAP + 1) * 2 + 8 <= 360, 'bar fits 360px phone');

console.log('ok test_mobile_panels_overflow');
