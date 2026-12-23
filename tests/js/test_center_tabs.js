// tests/js/test_center_tabs.js — run with: node tests/js/test_center_tabs.js
// Unit: the central main window as a tab group over page-mode views
// (center-tabs.js). Verifies add/activate/onSwitch/close state, the empty-center
// placeholder toggle (body.viv-center-empty), page-surface gating, and the
// "Investigations" center label — against the REAL rail-tabs registry.
const assert = require('assert');

// ── minimal mock DOM ─────────────────────────────────────────────────────────
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};
function mk(tag) {
  const el = {
    tag, children: [], parentNode: null, dataset: {}, attrs: {}, textContent: '',
    listeners: {}, hidden: false, _cls: new Set(), _html: '',
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(t, f) { this.listeners[t] = f; },
    click() { if (this.listeners.click) this.listeners.click({ stopPropagation() {} }); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  el.classList = {
    add: (...c) => c.forEach((x) => el._cls.add(x)),
    remove: (...c) => c.forEach((x) => el._cls.delete(x)),
    toggle: (c, on) => { const want = on === undefined ? !el._cls.has(c) : on; if (want) el._cls.add(c); else el._cls.delete(c); return want; },
    contains: (c) => el._cls.has(c),
  };
  Object.defineProperty(el, 'className', { get() { return [...el._cls].join(' '); }, set(v) { el._cls = new Set(String(v).split(/\s+/).filter(Boolean)); } });
  Object.defineProperty(el, 'innerHTML', { get() { return el._html; }, set(v) { el._html = v; if (v === '') el.children = []; } });
  return el;
}

const strip = mk('div');
const content = mk('main');
let activePageId = null;                 // the page the SPA currently shows
const pages = {};                        // id -> page section mock
function pageFor(id) { return (pages[id] = pages[id] || mk('section')); }

globalThis.document = {
  createElement: mk,
  body: mk('body'),
  readyState: 'complete',
  addEventListener() {},
  getElementById(id) {
    if (id === 'viv-center-tabs') return strip;
    if (id === 'viv-content') return content;
    if (id.indexOf('page-') === 0) return pageFor(id.slice(5));
    return null;
  },
  querySelector(sel) {
    const m = /^#page-([\w-]+)$/.exec(sel);
    if (m) return pageFor(m[1]);
    return null;
  },
};
content.querySelector = (sel) => {
  if (sel.indexOf(':scope') === 0 && activePageId) { const p = pageFor(activePageId); p.id = 'page-' + activePageId; return p; }
  return null;
};
content.querySelectorAll = () => [];

// real registry + a recording _switchPage
globalThis.VivRailTabs = require('../../vivarium_workbench/static/rail-tabs.js');
const switched = [];
globalThis.window = globalThis;
globalThis._switchPage = (id) => { switched.push(id); activePageId = id; };

const CT = require('../../vivarium_workbench/static/center-tabs.js');

function labels() { return strip.children.map((t) => t.children[0].textContent); }

// 1) add() opens a view in the center and makes it active
CT.add('investigations');
assert.deepStrictEqual(CT.tabs(), ['investigations']);
assert.strictEqual(CT.active(), 'investigations');
assert.strictEqual(document.body.classList.contains('viv-center-empty'), false);
assert.strictEqual(switched[switched.length - 1], 'investigations');

// 2) the center label for Investigate's view is "Investigations", not "Investigate"
assert.deepStrictEqual(labels(), ['Investigation']);

// 3) onSwitch reflects a second page as a new active tab (no _switchPage re-entry)
const before = switched.length;
CT.onSwitch('resources');
assert.deepStrictEqual(CT.tabs(), ['investigations', 'resources']);
assert.strictEqual(CT.active(), 'resources');
assert.strictEqual(switched.length, before, 'onSwitch must not re-enter _switchPage');

// 4) a non-page surface (Search: ⌘K overlay) is never added to the center
CT.add('search');
assert.ok(!CT.has('search'), 'search is not a center-capable surface');

// 5) closing the active tab activates a neighbor; closing the last → placeholder
CT.close('resources');
assert.deepStrictEqual(CT.tabs(), ['investigations']);
assert.strictEqual(CT.active(), 'investigations');
assert.strictEqual(document.body.classList.contains('viv-center-empty'), false);
CT.close('investigations');
assert.deepStrictEqual(CT.tabs(), []);
assert.strictEqual(CT.active(), null);
assert.strictEqual(document.body.classList.contains('viv-center-empty'), true, 'empty center shows the placeholder');

// 6) state persists per workspace+perspective (default perspective here)
CT.add('market');
assert.ok(CT.has('market'));
assert.ok(store['viv.center.tabs.default.default'] && store['viv.center.tabs.default.default'].indexOf('market') >= 0);

// 6b) the center is PER-PERSPECTIVE: switching perspectives swaps the center set,
//     and a built-in perspective centers its own page by default. Resources folds in
//     its merged secondary page (Catalog = market, secondaryOf:'resources').
CT.setPerspective('resources');
assert.deepStrictEqual(CT.tabs(), ['resources', 'market'], 'a perspective centers its own page (+ merged secondaries) by default');
assert.strictEqual(CT.perspective(), 'resources');
// Catalog (market) is a secondary of BOTH Resources and Process (modules), so the
// Process perspective also opens with its own page + a Catalog tab.
CT.setPerspective('modules');
assert.deepStrictEqual(CT.tabs(), ['modules', 'market'], 'Process (modules) also folds in the Catalog secondary');
CT.setPerspective('default');          // back: its own set is restored

// 6b3) a Process center SAVED before the Catalog pairing existed (just ['modules'])
//      folds Catalog in on restore — a built-in perspective always carries its
//      declared secondary pages, consistent with re-centering its own page on load.
store['viv.center.tabs.default.modules'] = JSON.stringify({ tabs: ['modules'], active: 'modules' });
CT.setPerspective('modules');
assert.deepStrictEqual(CT.tabs(), ['modules', 'market'], 'a center saved before the pairing picks up the Catalog secondary');
CT.setPerspective('default');
assert.ok(CT.has('market'), 'returning to a perspective restores its center set');

// 6c) self-heal: a stored EMPTY center for a BUILT-IN perspective re-centers its own
//     page on load, so it is never stranded blank (e.g. after its tab was dragged out).
store['viv.center.tabs.default.resources'] = JSON.stringify({ tabs: [], active: null });
CT.setPerspective('resources');
assert.deepStrictEqual(CT.tabs(), ['resources', 'market'], 'empty stored center self-heals to the perspective page (+ merged secondaries)');
CT.setPerspective('default');

// 6d) self-heal: a stored center that LOST the perspective's own page (e.g. an
//     earlier investigation-open hijack saved [investigations] over the Resources
//     center) is treated as stale and re-seeds the perspective's default, so the
//     Resources perspective never opens showing only the Investigation.
store['viv.center.tabs.default.resources'] = JSON.stringify({ tabs: ['investigations'], active: 'investigations' });
CT.setPerspective('resources');
assert.deepStrictEqual(CT.tabs(), ['resources', 'market'], 'a center missing its own page re-seeds the perspective default');
CT.setPerspective('default');

// 7) dragging a center tab OUT materializes it as a dock panel (VivSurface.place
//    'dock'), removes it from the center, and hands the drag to ctl.beginDrag.
const placed = [];
let began = 0;
const fakeCtl = { beginDrag() { began++; }, open() {} };
globalThis.VivSurface = {
  place(id, mode) { placed.push([id, mode]); },
  controller() { return fakeCtl; },
};
CT.add('investigations');            // back in the center
assert.ok(CT.has('investigations'));
CT._dragOut('investigations', { clientX: 10, clientY: 10 });
assert.deepStrictEqual(placed[placed.length - 1], ['investigations', 'dock'], 'drag-out docks the view');
assert.ok(!CT.has('investigations'), 'dragged-out view leaves the center group');
assert.strictEqual(began, 1, 'drag handed to the real dock drag (ctl.beginDrag)');

// 8) with no dock engine available, a drag-out leaves the view in the center
globalThis.VivSurface = { place() {}, controller() { return null; } };
CT.add('resources');
CT._dragOut('resources', { clientX: 0, clientY: 0 });
assert.ok(CT.has('resources'), 'no dock controller → the view stays in the center');

console.log('test_center_tabs.js: all assertions passed');
