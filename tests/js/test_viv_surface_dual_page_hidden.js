// tests/js/test_viv_surface_dual_page_hidden.js — run with: node tests/js/test_viv_surface_dual_page_hidden.js
//
// Regression: a dual-representation surface (studies) placed in dock/window mode must HIDE
// its separate #page-<id> section, not merely strip its `page` class. The only rule that
// hid inactive pages was `.page { display:none }`; removing the class let the section fall
// back to display:block and render stacked under the active page (the stray "Studies" panel
// with a stuck "Loading studies…" at the bottom of the Investigations view).
const assert = require('assert');
const store = {};
globalThis.localStorage = { getItem(k) { return k in store ? store[k] : null; }, setItem(k, v) { store[k] = String(v); } };

function classList(initial) {
  const set = new Set(initial || []);
  return { contains: (c) => set.has(c), add: (c) => set.add(c), remove: (c) => set.delete(c) };
}
function node(opts) {
  opts = opts || {};
  return {
    id: opts.id || '', classList: classList(opts.classes), dataset: {}, hidden: false,
    _l: {}, addEventListener(t, f) { (this._l[t] = this._l[t] || []).push(f); },
    removeAttribute() {}, setAttribute() {}, getAttribute() { return null; },
    querySelectorAll() { return []; }, parentNode: null,
  };
}

const layout = node(), mainEl = node(), launcher = node();
const panelEl = node({ id: 'viv-studies-panel' });
const pageEl = node({ id: 'page-studies', classes: ['page', 'active'] });
const map = {
  '.viv-layout': layout, '.viv-main': mainEl, '#studies-link': launcher,
  '#viv-studies-panel': panelEl, '#page-studies': pageEl,
};
globalThis.document = {
  readyState: 'complete', querySelector: (s) => map[s] || null,
  getElementById: (id) => map['#' + id] || null, addEventListener() {},
};
globalThis.VivPanelDock = { make() { return { toggle() {}, open() {}, close() {}, isOpen() { return false; } }; }, popout() {} };

const S = require('../../vivarium_workbench/static/viv-surface.js');
S.register({
  id: 'studies', label: 'Studies', panelSel: '#viv-studies-panel', pageSel: '#page-studies',
  launcherSel: '#studies-link', defaultMode: 'dock', side: 'right', build() {},
});
S.place('studies', 'dock');

// The dual-rep #page-studies section must be hidden AND stripped of its page markers.
assert.strictEqual(pageEl.classList.contains('page'), false, 'page class should be stripped');
assert.strictEqual(pageEl.hidden, true, 'neutralized dual-rep page section must be hidden');
console.log('ok test_viv_surface_dual_page_hidden');
