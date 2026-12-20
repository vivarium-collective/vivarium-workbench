// tests/js/test_dock_collapse_at_zero.js — run with: node tests/js/test_dock_collapse_at_zero.js
// Regression for the "main squeezed out, no click-to-expand bar" bug: two opposing
// docks (Studies left + Study right) wide by their RENDERED width but WITHOUT an
// inline style.width collapse .viv-main to ~0. The old enforceMainFloor read only
// the inline width (0 → nothing to shrink) and computed main = full width, so the
// collapse bar never showed. The fix measures the real (rendered) widths, shrinks
// the docks, and shows the bar — and shows it even when main is at exactly 0.
const assert = require('assert');
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
globalThis.innerWidth = 1400;
globalThis.innerHeight = 900;

function el(extra) {
  const e = {
    style: {}, isConnected: false, hidden: true, _kids: [],
    clientWidth: 0, clientHeight: 0,
    classList: { _s: {}, toggle(c, on) { this._s[c] = !!on; }, add() {}, remove() {} },
    setAttribute() {}, addEventListener() {},
    getBoundingClientRect() { return { width: this._w || 0, height: this._h || 0 }; },
    appendChild(c) { c.isConnected = true; this._kids.push(c); return c; },
  };
  return Object.assign(e, extra || {});
}
const mainEl = el({ clientHeight: 800, _w: 0 });   // main squeezed to zero
const layout = el({ clientWidth: 1400 });
const rail = el({ _w: 200 });
const map = { '.viv-main': mainEl, '.viv-layout': layout };
globalThis.document = {
  readyState: 'complete',
  querySelector: (s) => map[s] || null,
  getElementById: () => null,
  createElement: () => el(),
  addEventListener() {},
  body: el(),
};
globalThis.addEventListener = () => {};

require('../../vivarium_workbench/static/panel-dock.js');
const PD = globalThis.VivPanelDock;
const AVAIL = 1400 - 200;

const STACKS = PD._stacks;
// Wide by RENDERED width, but NO inline style.width (the broken state).
STACKS.left = el({ _w: 1100 });
STACKS.right = el({ _w: 1100 });
layout.children = [rail, STACKS.left, mainEl, STACKS.right];
const REG = PD._registryForTest;
REG.length = 0;
REG.push({ key: 'studies', isOpen: () => true, getDock: () => 'left' });
REG.push({ key: 'study', isOpen: () => true, getDock: () => 'right' });

PD._enforceMainFloor();

const lw = parseFloat(STACKS.left.style.width);
const rw = parseFloat(STACKS.right.style.width);
assert.ok(lw > 0 && rw > 0, 'docks wide by rendered width get an explicit shrunk width (' + lw + ', ' + rw + ')');
assert.ok(lw + rw <= AVAIL - 44, 'docks shrunk to leave the main floor (' + lw + '+' + rw + ' <= ' + (AVAIL - 44) + ')');

const bar = mainEl._kids[0];
assert.ok(bar, 'a bar element was appended to .viv-main');
assert.strictEqual(bar.hidden, false, 'the collapse bar shows even when main was squeezed to 0');
assert.strictEqual(bar.style.display, 'flex', 'the bar is displayed (inline) while collapsed');
assert.strictEqual(mainEl.classList._s['viv-main-collapsed'], true, 'main is flagged collapsed');

console.log('ok test_dock_collapse_at_zero');
