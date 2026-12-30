// tests/js/test_mobile_nav_api.js — run with: node tests/js/test_mobile_nav_api.js
//
// mobile-nav.js owns the phone rail drawer (body.viv-mobile-rail-open). It exposes
// VivMobileNav.open/close/toggle so another control — the bottom bar's "More" —
// can open the drawer as the single overflow surface. The API drives the same body
// class the drawer CSS watches, and tolerates being called before/without build().
const assert = require('assert');
const path = require('path');

const cls = new Set();
globalThis.document = {
  readyState: 'loading',
  body: { classList: {
    add(c) { cls.add(c); }, remove(c) { cls.delete(c); },
    toggle(c, on) { if (on === undefined) { cls.has(c) ? cls.delete(c) : cls.add(c); } else if (on) cls.add(c); else cls.delete(c); return cls.has(c); },
    contains(c) { return cls.has(c); },
  } },
  addEventListener() {}, getElementById() { return null; },
  querySelector() { return null; }, querySelectorAll() { return []; },
  createElement() { return { classList: { add() {} }, setAttribute() {}, appendChild() {}, addEventListener() {} }; },
};
globalThis.window = globalThis;

require(path.join(__dirname, '../../vivarium_workbench/static/mobile-nav.js'));
const Nav = globalThis.VivMobileNav;
assert(Nav && typeof Nav.open === 'function' && typeof Nav.close === 'function' && typeof Nav.toggle === 'function',
  'VivMobileNav API exposed');

assert.strictEqual(cls.has('viv-mobile-rail-open'), false, 'starts closed');
Nav.open();
assert.strictEqual(cls.has('viv-mobile-rail-open'), true, 'open() opens the drawer');
Nav.open();
assert.strictEqual(cls.has('viv-mobile-rail-open'), true, 'open() is idempotent');
Nav.close();
assert.strictEqual(cls.has('viv-mobile-rail-open'), false, 'close() closes it');
Nav.toggle();
assert.strictEqual(cls.has('viv-mobile-rail-open'), true, 'toggle() opens from closed');
Nav.toggle();
assert.strictEqual(cls.has('viv-mobile-rail-open'), false, 'toggle() closes from open');

console.log('ok test_mobile_nav_api');
