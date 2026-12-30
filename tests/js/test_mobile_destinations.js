// tests/js/test_mobile_destinations.js — run with: node tests/js/test_mobile_destinations.js
// mobile-destinations.js is the PURE mobile-navigation manifest: it derives the
// ordered list of "places" (pages + views, de-duplicated) from VivRailTabs.TABS,
// filters them by on-screen context, and splits them into the bottom bar's
// inline + More sets. No DOM; require()-able under node.
const assert = require('assert');
const path = require('path');

// Minimal TABS mirror (ids/groups/labels match rail-tabs.js). Search is page-less.
globalThis.VivRailTabs = {
  TABS: [
    { id: 'investigations', group: 'workspace', pageSel: '#page-investigations', label: 'Investigate' },
    { id: 'resources', group: 'workspace', pageSel: '#page-resources', label: 'Resources' },
    { id: 'market', group: 'workspace', pageSel: '#page-market', label: 'Catalog', secondaryOf: ['resources', 'modules'] },
    { id: 'modules', group: 'workspace', pageSel: '#page-modules', label: 'Process' },
    { id: 'simulations', group: 'workspace', pageSel: '#page-simulations', label: 'Runs DB' },
    { id: 'github', group: 'workspace', pageSel: '#page-github', label: 'Branch' },
    { id: 'search', group: 'workspace', pageSel: null, label: 'Search' },
    { id: 'studies', group: 'study-tools', panelSel: '#viv-studies-panel', label: 'Studies' },
    { id: 'study', group: 'study-tools', panelSel: '#viv-study-panel', label: 'Study' },
    { id: 'graph', group: 'study-tools', panelSel: '#viv-graph-panel', label: 'Graph' },
    { id: 'registry', group: 'study-tools', panelSel: '#viv-registry-panel', label: 'Registry' },
    { id: 'cycle', group: 'study-tools', panelSel: '#viv-cycle-panel', label: 'Discovery' },
    { id: 'chat', group: 'study-tools', panelSel: '#viv-ai-panel', label: 'Chat' },
    { id: 'code', group: 'study-tools', panelSel: '#viv-code-rail', label: 'Code' },
  ],
  get(id) { return this.TABS.filter((t) => t.id === id)[0] || null; },
};
globalThis.window = globalThis;

const D = require(path.join(__dirname, '../../vivarium_workbench/static/mobile-destinations.js'));
assert(D && typeof D.destinations === 'function', 'module exposes destinations()');

// ── 1. Manifest: pages + views, de-duplicated, Search excluded ───────────────
const all = D.destinations();
const ids = all.map((d) => d.id);
assert(ids.indexOf('search') < 0, 'Search (page-less action) is not a destination');
// Each id appears exactly once (the de-dup requirement — one entry per surface).
assert.strictEqual(ids.length, new Set(ids).size, 'no duplicate destinations');
assert.deepStrictEqual(
  ids.slice().sort(),
  ['chat', 'code', 'cycle', 'github', 'graph', 'investigations', 'market', 'modules', 'registry', 'resources', 'simulations', 'studies', 'study'].sort(),
  'every page + view is a destination, once'
);
const byId = {}; all.forEach((d) => { byId[d.id] = d; });
assert.strictEqual(byId.investigations.kind, 'page', 'a workspace surface is a page');
assert.strictEqual(byId.market.kind, 'page', 'Catalog is a page destination');
assert.strictEqual(byId.studies.kind, 'view', 'a study-tool is a view');
assert.strictEqual(byId.graph.kind, 'view', 'graph is a view');
assert.strictEqual(byId.studies.label, 'Studies', 'label carried from TABS');

// A fully live rail: every view launcher is available.
const LIVE_VIEWS = ['studies', 'study', 'graph', 'registry', 'cycle', 'chat', 'code'];

// ── 2. Priority ordering: the approved inline set leads (Studies·Graph·Catalog·Chat) ─
const full = { availableViews: LIVE_VIEWS, currentPage: 'investigations', investigationOpen: true, studyOpen: true, openViewKey: '' };
const rel = D.relevantDestinations(full).map((d) => d.id);
assert.deepStrictEqual(rel.slice(0, 4), ['studies', 'graph', 'market', 'chat'],
  'priority order leads with the approved inline four');

// ── 3. Context relevance ─────────────────────────────────────────────────────
// Read-only snapshot: the live agent tools (chat/code/cycle) have no launcher,
// so they are simply not among availableViews — and drop out with no live-guess.
const ro = D.relevantDestinations({ availableViews: ['studies', 'study', 'graph', 'registry'], currentPage: 'investigations', investigationOpen: true, studyOpen: true }).map((d) => d.id);
assert(ro.indexOf('chat') < 0 && ro.indexOf('code') < 0 && ro.indexOf('cycle') < 0, 'unavailable tools hidden in snapshot');
assert(ro.indexOf('graph') >= 0 && ro.indexOf('studies') >= 0, 'pages + context views still present offline');
// A view with no launcher never shows even when live elsewhere.
assert(D.relevantDestinations({ availableViews: [], investigationOpen: true, studyOpen: true }).every((d) => d.kind === 'page'),
  'no available views → only pages');
// Graph only inside an investigation; Study only when a study is open — even when available.
const noInv = D.relevantDestinations({ availableViews: LIVE_VIEWS, currentPage: 'resources', investigationOpen: false, studyOpen: false }).map((d) => d.id);
assert(noInv.indexOf('graph') < 0, 'graph hidden with no investigation open');
assert(noInv.indexOf('study') < 0, 'study hidden with no study open');
assert(noInv.indexOf('market') >= 0 && noInv.indexOf('modules') >= 0, 'pages always relevant');
assert(noInv.indexOf('chat') >= 0 && noInv.indexOf('registry') >= 0, 'ungated available views stay');

// ── 4. barModel: cap split + moreActive ──────────────────────────────────────
const relList = D.relevantDestinations(full);
const m = D.barModel(relList, 'studies', 4);
assert.strictEqual(m.inline.length, 4, 'cap inline items');
assert.deepStrictEqual(m.inline.map((d) => d.id), ['studies', 'graph', 'market', 'chat']);
assert(m.more.length >= 1, 'overflow carries the rest');
assert.strictEqual(m.moreActive, false, 'active is inline here');
const m2 = D.barModel(relList, m.more[0].id, 4);
assert.strictEqual(m2.moreActive, true, 'moreActive true when the active dest is in More');

// ── 5. activeId: an open view wins; else the current page ────────────────────
assert.strictEqual(D.activeId({ openViewKey: 'graph', currentPage: 'investigations' }), 'graph', 'open view is foreground');
assert.strictEqual(D.activeId({ openViewKey: '', currentPage: 'modules' }), 'modules', 'else the current page');

console.log('ok test_mobile_destinations');
