// tests/js/test_dock_main_floor_wiring.js — run with: node tests/js/test_dock_main_floor_wiring.js
// Integration: _enforceMainFloor reads the live dock stacks, shrinks opposing docks that
// would cover .viv-main, and shows the click-to-expand bar; _expandMain reverses it. The
// budget is the layout row MINUS its other children (the nav rail), not the window width —
// otherwise the ~190px rail is ignored and main overflows to zero.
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
const mainEl = el({ clientHeight: 800 });
const layout = el({ clientWidth: 1400 });
const rail = el({ _w: 200 });   // the nav rail: part of the layout row, not available to docks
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
const AVAIL = 1400 - 200;   // layout width minus the rail = space docks + main share

// Two opposing docks, each maxed — the reported bug.
const STACKS = PD._stacks;
STACKS.left = el(); STACKS.left.style.width = '1100px';
STACKS.right = el(); STACKS.right.style.width = '1100px';
// The layout row holds: rail, left dock, main, right dock.
layout.children = [rail, STACKS.left, mainEl, STACKS.right];
const REG = PD._registryForTest;
REG.length = 0;
REG.push({ key: 'studies', isOpen: () => true, getDock: () => 'left' });
REG.push({ key: 'study', isOpen: () => true, getDock: () => 'right' });

PD._enforceMainFloor();

const lw = parseFloat(STACKS.left.style.width);
const rw = parseFloat(STACKS.right.style.width);
assert.ok(lw + rw <= AVAIL - 44, 'docks shrunk to leave the main floor within the rail-excluded budget (' + lw + '+' + rw + ' <= ' + (AVAIL - 44) + ')');
assert.ok(lw > 0 && rw > 0, 'both docks keep a positive width');
assert.strictEqual(mainEl.classList._s['viv-main-collapsed'], true, 'main is flagged collapsed');

const bar = mainEl._kids.find((k) => true);
assert.ok(bar, 'a bar element was appended to .viv-main');
assert.strictEqual(bar.hidden, false, 'the expand bar is shown while collapsed');
assert.strictEqual(bar.style.display, 'flex', 'the bar is displayed (inline) while collapsed');

// Expand gives the main surface ~half the SHARED space back and hides the bar.
PD._expandMain();
const lw2 = parseFloat(STACKS.left.style.width);
const rw2 = parseFloat(STACKS.right.style.width);
assert.ok(lw2 + rw2 <= AVAIL * 0.5 + 2, 'after expand, docks leave main ~half the shared space');
assert.ok(lw2 < lw && rw2 < rw, 'expand shrank the docks further');
assert.strictEqual(bar.hidden, true, 'the expand bar hides once main has room');
assert.strictEqual(bar.style.display, 'none', 'the bar is display:none once main has room');
assert.strictEqual(mainEl.classList._s['viv-main-collapsed'], false, 'collapsed flag cleared');

// Regression guard: one panel open, a wide main → the bar must NOT show, and the lone
// dock is NOT shrunk (it fits within the rail-excluded budget).
REG.length = 0;
REG.push({ key: 'studies', isOpen: () => true, getDock: () => 'left' });
STACKS.left.style.width = '360px';
delete STACKS.right;
layout.children = [rail, STACKS.left, mainEl];
PD._enforceMainFloor();
assert.strictEqual(bar.hidden, true, 'one panel + wide main: bar is hidden');
assert.strictEqual(bar.style.display, 'none', 'one panel + wide main: bar is display:none, not covering main');
assert.strictEqual(parseFloat(STACKS.left.style.width), 360, 'the lone dock keeps its width (fits the budget)');

console.log('ok test_dock_main_floor_wiring');
