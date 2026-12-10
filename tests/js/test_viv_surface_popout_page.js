// tests/js/test_viv_surface_popout_page.js — run with: node tests/js/test_viv_surface_popout_page.js
// In a ?popout=<pageId> window for a workspace page overridden to Window: initPopout (panel-dock's
// DOMContentLoaded) activates the page; the later viv-surface _init() must NOT neutralize it.
const assert = require('assert');
const store = { 'viv.rail.placement.default': JSON.stringify({ simulations: 'window' }) };
globalThis.localStorage = { getItem(k) { return k in store ? store[k] : null; }, setItem(k, v) { store[k] = String(v); }, removeItem(k) { delete store[k]; } };
function el(id) {
  const attrs = { 'data-page': 'simulations' }; const cls = new Set(['page', 'active']);
  return { id, dataset: { page: 'simulations' }, _l: {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    setAttribute(k, v) { attrs[k] = String(v); }, getAttribute(k) { return k in attrs ? attrs[k] : null; },
    removeAttribute(k) { delete attrs[k]; }, addEventListener() {} };
}
const page = el('page-simulations'); const link = el('sim-link');
const bodyCls = new Set();
globalThis.document = { readyState: 'loading',
  body: { classList: { add: (...c) => c.forEach((x) => bodyCls.add(x)), contains: (c) => bodyCls.has(c) } },
  querySelector: (s) => (s === '#sim-link' ? link : s === '#page-simulations' ? page : null),
  getElementById: (i) => (i === 'page-simulations' ? page : null), addEventListener() {} };
globalThis.location = { hash: '', search: '?popout=simulations' };
globalThis._switchPage = () => {};
const S = require('../../vivarium_workbench/static/viv-surface.js');
S.register({ id: 'simulations', launcherSel: '#sim-link', elSelector: '#page-simulations', defaultMode: 'page', allowedModes: ['page', 'window'] });
assert.strictEqual(S.initPopout(), true);
S._init();
assert(page.classList.contains('page') && page.classList.contains('active'), 'popout target page keeps page+active');
assert.strictEqual(page.getAttribute('data-page'), 'simulations');
assert(bodyCls.has('viv-popout-pagemode'));
// a non-target surface is still placed normally
const other = el('page-other'); document.querySelector = (s) => (s === '#page-other' ? other : null);
S.register({ id: 'other', elSelector: '#page-other', defaultMode: 'window' });
S._init();
assert(!other.classList.contains('page'), 'non-target window surface still neutralized');
console.log('ok test_viv_surface_popout_page');
