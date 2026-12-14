// tests/js/test_rail_overflow.js — run with: node tests/js/test_rail_overflow.js
// Height-responsive overflow: when the rail is too short to show every entry, the
// tail spills into a single "⋯ More" box so nothing is ever cut off.
const assert = require('assert');
const O = require('../../vivarium_workbench/static/rail-overflow.js');

// --- pure fit math: how many leading entries fit in `available` px ---
assert.deepStrictEqual(O.computeFit([40, 40, 40, 40, 40], 150), { visibleCount: 3 },
  '120<=150<160 -> 3 fit');
assert.deepStrictEqual(O.computeFit([40, 40, 40], 999), { visibleCount: 3 }, 'all fit');
assert.deepStrictEqual(O.computeFit([40, 40, 40], 120), { visibleCount: 3 }, 'exact fit counts');
assert.deepStrictEqual(O.computeFit([40, 40, 40], 0), { visibleCount: 3 },
  'zero-height guard: keep all, never hide everything');
assert.deepStrictEqual(O.computeFit([40, 40, 40], -5), { visibleCount: 3 }, 'negative -> keep all');
assert.deepStrictEqual(O.computeFit([], 100), { visibleCount: 0 }, 'no entries -> 0');
assert.deepStrictEqual(O.computeFit([200], 50), { visibleCount: 0 }, 'first too tall -> 0 fit');

// --- priority-aware fit: EXTENSIONS (keep=true) entries claim the budget first ---
// Five 40px entries, budget 120 (exactly 3 fit). With the LAST two marked keep, the
// two kept entries survive and two of the first three spill instead.
assert.deepStrictEqual(
  O.planFit([40, 40, 40, 40, 40], [false, false, false, true, true], 120),
  [false, true, true, false, false],
  'keep entries are fitted first; the tail that spills is the non-keep overflow');
// No keep flags -> same tail behavior as computeFit (first-3 fit, rest overflow).
assert.deepStrictEqual(
  O.planFit([40, 40, 40, 40, 40], [false, false, false, false, false], 120),
  [false, false, false, true, true], 'no priority -> plain tail overflow');
// All keep -> plain order, tail overflows (priority can still exceed the budget).
assert.deepStrictEqual(
  O.planFit([40, 40, 40], [true, true, true], 80),
  [false, false, true], 'all-priority but over budget -> last spills');
assert.deepStrictEqual(
  O.planFit([40, 40, 40], [true, true, true], 0), [false, false, false],
  'zero-height guard: keep all');

// --- DOM apply: tail entries overflow; hidden entries are not measured/listed ---
// Minimal stub rail: a .viv-rail-scroll with 5 entries of 40px, clientHeight 150.
function stub() {
  function cls(initial) {
    const s = new Set(String(initial || '').split(/\s+/).filter(Boolean));
    return { add: (c) => s.add(c), remove: (c) => s.delete(c), contains: (c) => s.has(c), _s: s };
  }
  function el(tag, className, h) {
    const children = [];
    return {
      tagName: (tag || 'div').toUpperCase(), className: className || '',
      classList: cls(className), children, parentNode: null,
      offsetHeight: h || 0, clientHeight: h || 0, hidden: false, dataset: {},
      style: {}, textContent: '',
      appendChild(c) { c.parentNode = this; children.push(c); return c; },
      insertBefore(c) { c.parentNode = this; children.unshift(c); return c; },
      querySelector(sel) { return find(this, sel)[0] || null; },
      querySelectorAll(sel) { return find(this, sel); },
      cloneNode() { return el(tag, className, h); },
      addEventListener() {}, click() { this._clicked = true; },
      setAttribute() {}, removeAttribute() {},
    };
  }
  function walk(n, acc) { (n.children || []).forEach((c) => { acc.push(c); walk(c, acc); }); return acc; }
  function find(root, sel) {
    const parts = sel.split(',').map((s) => s.trim());
    return walk(root, []).filter((n) => parts.some((p) =>
      p[0] === '.' ? n.classList.contains(p.slice(1)) : n.className === p));
  }
  const rail = el('aside', 'viv-rail');
  const scroll = el('div', 'viv-rail-scroll', 150);
  scroll.clientHeight = 150;
  rail.appendChild(scroll);
  const entries = [];
  for (let i = 0; i < 5; i++) {
    const a = el('a', 'viv-rail-link', 40);
    a.id = 'e' + i;
    scroll.appendChild(a);
    entries.push(a);
  }
  return { rail, scroll, entries };
}

const s = stub();
O.apply(s.rail);
// 3 fit in 150 (minus the reserved More button) -> at least e3,e4 overflow.
assert.ok(s.entries[4].classList.contains('viv-rail-overflowed'), 'last entry overflows');
assert.ok(!s.entries[0].classList.contains('viv-rail-overflowed'), 'first entry stays');

console.log('ok test_rail_overflow');
