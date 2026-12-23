// rail-tabs.js — the declarative registry of every built-in left-rail tab.
//
// Each descriptor names a tab's content element(s), the rail entry that launches
// it, its default placement mode (matching today's behavior), and which modes it
// may take. Placement lives in viv-surface.js (rail-placement.js is the per-tab store); both it and the
// Settings "Tabs" UI (rail-placement-ui.js) read this registry; it is pure data + lookups so
// it can be required() under node for tests.
//
//   pageSel   CSS selector for the tab's center `.page[data-page]` section, or null.
//   panelSel  CSS selector for the tab's `VivPanelDock` panel element, or null.
//             (A tab may have one, the other, or — e.g. studies — both. A tab with
//              neither for a mode has that representation BUILT by the controller.)
//   railSel   CSS selector for the rail <a> entry (launcher).
//   defaultMode  'page' (PERSPECTIVES pages, group id "workspace") or 'dock'
//             (VIEWS, group id "study-tools") — today's layout. The group ids are
//             unchanged; only the rail LABELS are PERSPECTIVES / VIEWS now.
//   allowedModes subset of ['page','dock','window']; an empty override store ⇒
//             every tab sits at its defaultMode ⇒ the rail is unchanged from today.
(function (global) {
  'use strict';

  var W = 'workspace', S = 'study-tools';
  var ALL = ['page', 'dock', 'window'];

  var TABS = [
    // ── PERSPECTIVES — full-window pages (data-page links → center #page-* sections) ──
    { id: 'investigations', group: W, pageSel: '#page-investigations', panelSel: null,
      railSel: '.viv-rail-link[data-page="investigations"]', label: 'Investigate',
      centerLabel: 'Investigation', defaultMode: 'page', allowedModes: ALL },
    { id: 'resources', group: W, pageSel: '#page-resources', panelSel: null,
      railSel: '#rail-resources', label: 'Resources',
      defaultMode: 'page', allowedModes: ALL },
    // Catalog is MERGED into other perspectives as a second center tab
    // (secondaryOf — a single parent id, or a LIST of them). It keeps a center
    // page + 'Catalog' tab label but is no longer its own perspective (no rail
    // launcher; excluded from the PERSPECTIVES list). It rides along in both the
    // Resources and the Process (modules) perspectives.
    { id: 'market', group: W, pageSel: '#page-market', panelSel: null,
      railSel: '.viv-rail-link[data-page="market"]', label: 'Catalog',
      secondaryOf: ['resources', 'modules'], defaultMode: 'page', allowedModes: ALL },
    // The Process perspective's main window is labeled "Composite" (centerLabel).
    { id: 'modules', group: W, pageSel: '#page-modules', panelSel: null,
      railSel: '.viv-rail-link[data-page="modules"]', label: 'Process',
      centerLabel: 'Composite', defaultMode: 'page', allowedModes: ALL },
    { id: 'simulations', group: W, pageSel: '#page-simulations', panelSel: null,
      railSel: '.viv-rail-link[data-page="simulations"]', label: 'Runs DB',
      defaultMode: 'page', allowedModes: ALL },
    { id: 'github', group: W, pageSel: '#page-github', panelSel: null,
      railSel: '.viv-rail-link[data-page="github"]', label: 'Branch',
      defaultMode: 'page', allowedModes: ALL },
    // Search is a ⌘K overlay with no center page — placement-exempt (page-only, the
    // launcher just opens the palette).
    { id: 'search', group: W, pageSel: null, panelSel: null,
      railSel: '#rail-search', label: 'Search',
      defaultMode: 'page', allowedModes: ['page'] },

    // ── VIEWS (toggles → VivPanelDock panels; per-perspective open-set) ─────────
    // studies has BOTH a #page-studies section and a #viv-studies-panel panel today.
    { id: 'studies', group: S, pageSel: '#page-studies', panelSel: '#viv-studies-panel',
      railSel: '#viv-studies-toggle', label: 'Studies',
      defaultMode: 'dock', allowedModes: ALL },
    // study — the SINGLE open study (an iframe of /studies/<name>). Its own rail
    // tab, paired with Studies (the browser). Dual-rep: a #page-study center page
    // and the #viv-study-panel dock; study-panel.js owns the open/retarget logic.
    { id: 'study', group: S, pageSel: '#page-study', panelSel: '#viv-study-panel',
      railSel: '#viv-study-toggle', label: 'Study',
      defaultMode: 'dock', allowedModes: ALL },
    // graph — the investigation study DAG, extracted from the detail into its own
    // dockable panel (graph-panel.js reparents #investigation-dag-fs into it).
    { id: 'graph', group: S, pageSel: null, panelSel: '#viv-graph-panel',
      railSel: '#viv-graph-toggle', label: 'Graph',
      defaultMode: 'dock', allowedModes: ALL },
    { id: 'registry', group: S, pageSel: null, panelSel: '#viv-registry-panel',
      railSel: '#viv-registry-toggle', label: 'Registry',
      defaultMode: 'dock', allowedModes: ALL },
    { id: 'cycle', group: S, pageSel: null, panelSel: '#viv-cycle-panel',
      railSel: '#viv-cycle-toggle', label: 'Discovery',
      defaultMode: 'dock', allowedModes: ALL },
    { id: 'chat', group: S, pageSel: null, panelSel: '#viv-ai-panel',
      railSel: '#viv-ai-toggle', label: 'Chat',
      defaultMode: 'dock', allowedModes: ALL },
    // code's panel element is #viv-code-rail (process-code.js wires its behavior).
    { id: 'code', group: S, pageSel: null, panelSel: '#viv-code-rail',
      railSel: '#viv-code-toggle', label: 'Code',
      defaultMode: 'dock', allowedModes: ALL },
  ];

  var BY_ID = {};
  TABS.forEach(function (t) { BY_ID[t.id] = t; });

  function get(id) { return (id && BY_ID[id]) || null; }
  function defaultMode(id) { var t = get(id); return t ? t.defaultMode : null; }

  var api = { TABS: TABS, get: get, defaultMode: defaultMode };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivRailTabs = api;
})(typeof window !== 'undefined' ? window : globalThis);
