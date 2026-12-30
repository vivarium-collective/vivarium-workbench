// tests/js/test_mobile_panels_controller.js — run with: node tests/js/test_mobile_panels_controller.js
//
// mobile-panels.js is the phone bottom-bar CONTROLLER over the pure
// VivMobileDestinations manifest. It discovers which VIEW destinations are
// available (launcher rendered / panel open / study pinned), reads the on-screen
// context, and ACTIVATES a destination: a PAGE via window._switchPage (closing any
// open view sheet), a VIEW via the single-open dock primitive (_openOnly). "More"
// opens the drawer. These are the pure seams; DOM rendering is covered at QA.
const assert = require('assert');
const path = require('path');

// Minimal DOM: the IIFE must not build (readyState 'loading'); getElementById
// returns null, so refresh() is inert. querySelector drives currentPage fallback.
globalThis.document = {
  readyState: 'loading', body: { classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } } },
  addEventListener() {}, getElementById() { return null; },
  querySelector() { return null; }, querySelectorAll() { return []; },
};
globalThis.window = globalThis;
globalThis.location = { hash: '' };

// Load the pure manifest first (browser load order: mobile-destinations before mobile-panels).
globalThis.VivRailTabs = {
  TABS: [
    { id: 'investigations', group: 'workspace', pageSel: '#page-investigations', label: 'Investigate' },
    { id: 'market', group: 'workspace', pageSel: '#page-market', label: 'Catalog' },
    { id: 'studies', group: 'study-tools', panelSel: '#viv-studies-panel', label: 'Studies' },
    { id: 'graph', group: 'study-tools', panelSel: '#viv-graph-panel', label: 'Graph' },
    { id: 'chat', group: 'study-tools', panelSel: '#viv-ai-panel', label: 'Chat' },
    { id: 'code', group: 'study-tools', panelSel: '#viv-code-rail', label: 'Code' },
  ],
  get(id) { return this.TABS.filter((t) => t.id === id)[0] || null; },
};
require(path.join(__dirname, '../../vivarium_workbench/static/mobile-destinations.js'));

const shown = { hidden: false, getClientRects() { return [{}]; } };
const gone = { hidden: false, getClientRects() { return []; } };
function mk(key, launcher, open) {
  return { key, label: key, icon: '<svg/>', launcher, calls: [],
    isOpen() { return open; }, setOpen(v) { this.calls.push(v); open = v; } };
}

require(path.join(__dirname, '../../vivarium_workbench/static/mobile-panels.js'));
const M = globalThis.VivMobilePanels;
assert(M && typeof M._availableViews === 'function' && typeof M._activate === 'function' && typeof M._openOnly === 'function',
  'controller seams exposed');

// ── availableViews: launcher rendered OR open; a feature-hidden launcher drops ──
const studies = mk('studies', shown, false);
const graph = mk('graph', shown, false);
const chat = mk('chat', gone, false);   // feature-hidden launcher (snapshot)
const code = mk('code', gone, true);    // hidden launcher but OPEN → still available
let PANELS = [studies, graph, chat, code];
globalThis.VivPanelDock = { panels() { return PANELS; } };
assert.deepStrictEqual(M._availableViews().sort(), ['code', 'graph', 'studies'], 'rendered-or-open views are available');

// ── activate a PAGE: closes any open view sheet, then _switchPage(id) ──────────
let switched = [];
globalThis._switchPage = function (id) { switched.push(id); };
code.calls.length = 0;
M._activate({ id: 'market', kind: 'page' });
assert.deepStrictEqual(switched, ['market'], 'page activation navigates');
assert.deepStrictEqual(code.calls, [false], 'an open view sheet is closed when a page is shown');

// ── activate a VIEW: opens exactly that dock panel, closing others ────────────
studies.calls.length = 0; graph.calls.length = 0;
PANELS = [studies, graph, chat, code]; // code now closed (set above)
M._activate({ id: 'graph', kind: 'view' });
assert.deepStrictEqual(graph.calls.slice(-1), [true], 'view activation opens its panel');
assert.deepStrictEqual(studies.calls, [], 'already-closed sibling untouched');

// ── tap the FOREGROUND view again → back to content (closeAll) ────────────────
// graph is now open; activating it again closes all.
graph.calls.length = 0;
M._activate({ id: 'graph', kind: 'view' });
assert.deepStrictEqual(graph.calls.slice(-1), [false], 'tapping the open view toggles back to content');

// ── fit: CAP inline + More = CAP+1 buttons fit a 360px phone ───────────────────
assert.strictEqual(M.CAP, 4);
assert((M.CAP + 1) * 56 + M.CAP * 2 + 8 <= 360, 'bar fits 360px phone');

console.log('ok test_mobile_panels_controller');
