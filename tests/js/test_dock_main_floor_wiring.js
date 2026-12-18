// tests/js/test_dock_main_floor_wiring.js — run with: node tests/js/test_dock_main_floor_wiring.js
// Integration: _enforceMainFloor reads the live dock stacks, shrinks opposing docks
// that would cover .viv-main, and shows the click-to-expand bar; _expandMain reverses
// it. Exercises the DOM wiring that the pure _fitDocks test does not.
const assert = require('assert');
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
globalThis.innerWidth = 1600;
globalThis.innerHeight = 900;

function el() {
  return {
    style: {}, isConnected: false, hidden: true, _kids: [],
    classList: { _s: {}, toggle(c, on) { this._s[c] = !!on; }, add() {}, remove() {} },
    setAttribute() {}, addEventListener() {},
    appendChild(c) { c.isConnected = true; this._kids.push(c); return c; },
  };
}
const mainEl = el();
const layout = el();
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

const D = require('../../vivarium_workbench/static/panel-dock.js');
const PD = globalThis.VivPanelDock;

// Wire two opposing docks, each maxed near 88% of the window — the reported bug.
const STACKS = PD._stacks;
STACKS.left = el(); STACKS.left.style.width = '1408px';
STACKS.right = el(); STACKS.right.style.width = '1408px';
const REG = PD._registryForTest;
REG.length = 0;
REG.push({ key: 'studies', isOpen: () => true, getDock: () => 'left' });
REG.push({ key: 'study', isOpen: () => true, getDock: () => 'right' });

PD._enforceMainFloor();

const lw = parseFloat(STACKS.left.style.width);
const rw = parseFloat(STACKS.right.style.width);
assert.ok(lw + rw <= 1600 - 44, 'docks shrunk to leave the main floor (' + lw + '+' + rw + ')');
assert.ok(lw > 0 && rw > 0, 'both docks keep a positive width');
assert.strictEqual(mainEl.classList._s['viv-main-collapsed'], true, 'main is flagged collapsed');

// The expand bar was created, is visible, and lives inside .viv-main.
const bar = mainEl._kids.find((k) => true);
assert.ok(bar, 'a bar element was appended to .viv-main');
assert.strictEqual(bar.hidden, false, 'the expand bar is shown while collapsed');

// Clicking expand gives the main surface room back and hides the bar.
PD._expandMain();
const lw2 = parseFloat(STACKS.left.style.width);
const rw2 = parseFloat(STACKS.right.style.width);
assert.ok(lw2 + rw2 <= 1600 * 0.5 + 1, 'after expand, docks leave main ~half the window');
assert.ok(lw2 < lw && rw2 < rw, 'expand shrank the docks further');
assert.strictEqual(bar.hidden, true, 'the expand bar hides once main has room');
assert.strictEqual(mainEl.classList._s['viv-main-collapsed'], false, 'collapsed flag cleared');

console.log('ok test_dock_main_floor_wiring');
