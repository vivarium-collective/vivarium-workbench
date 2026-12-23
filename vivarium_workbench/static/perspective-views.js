// perspective-views.js — per-perspective VIEW-SET store + resolver.
//
// A PERSPECTIVE is a full-window workspace page (Investigate, Resources, Catalog,
// Process, Runs DB, Branch — the rail's "PERSPECTIVES" group). A VIEW is a
// dockable study tool (Studies, Study, Discovery, Registry, Chat, Code — the
// "VIEWS" group). Each perspective owns its OWN set of open views: switching
// perspectives swaps the view-set instead of carrying panels across (the old
// behavior, where dock panels were global and piled up).
//
// The effective open-set for a perspective resolves through three layers:
//   user-local (localStorage, per browser)   — the user's own adjustments
//     ?? workspace-shared (injected at serve) — committed, follows the workspace
//     ?? built-in default (DEFAULTS below)    — ships in code
//
// This module is a pure STORE + RESOLVER: it opens/closes nothing. The router
// (walkthrough.js) applies the set on a perspective switch via VivPanelDock, and
// the view toggles call toggleView() so an adjustment persists with the
// perspective. It is require()-able under node (tests) and reads the PERSPECTIVE /
// VIEW id lists from the rail-tabs registry so the two never drift.
(function (global) {
  'use strict';

  var VivRailTabs = global.VivRailTabs;
  if (!VivRailTabs && typeof require !== 'undefined') {
    try { VivRailTabs = require('./rail-tabs.js'); } catch (e) { /* browser */ }
  }
  var TABS = (VivRailTabs && VivRailTabs.TABS) || [];

  // PERSPECTIVES = workspace-group tabs that own a center page (Search is page-less
  // and is a top-level action, not a perspective → excluded). VIEWS = study-tools.
  var PERSPECTIVES = TABS
    .filter(function (t) { return t.group === 'workspace' && t.pageSel && !t.secondaryOf; })
    .map(function (t) { return t.id; });
  var VIEWS = TABS
    .filter(function (t) { return t.group === 'study-tools'; })
    .map(function (t) { return t.id; });
  var PERSPECTIVE_SET = {}; PERSPECTIVES.forEach(function (id) { PERSPECTIVE_SET[id] = true; });
  var VIEW_SET = {}; VIEWS.forEach(function (id) { VIEW_SET[id] = true; });

  // ── Built-in defaults: which VIEWS open by default in each PERSPECTIVE. ───────
  // The product decision (user-approved). A perspective absent here opens no views;
  // Study / Discovery / Chat are available everywhere but off until opened.
  var DEFAULTS = {
    investigations: ['studies', 'study', 'graph'],  // Studies (left) + Study (right) + Graph (bottom)
    modules: ['registry'],              // "Process": Registry docked left + Composite in main
    resources: [],                      // Resources + Catalog center tabs; no default side views
    simulations: [],                    // "Runs DB"
    github: [],                         // "Branch"
  };

  // ── Workspace-shared layer (injected at serve time from .pbg/ui/perspectives.json;
  // Phase 4). A plain { perspectiveId: [viewIds] } map, or null when none. ────────
  var shared = null;
  (function () {
    try {
      var inj = global._perspectiveViewsShared;
      if (inj && typeof inj === 'object') shared = inj;
    } catch (e) { /* ignore */ }
  })();

  // ── User-local store: viv.perspective.views.<ws> → { perspectiveId: [viewIds] } ──
  var KEY = function (ws) { return 'viv.perspective.views.' + (ws || 'default'); };
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  function lsDel(k, id) {
    // Remove one perspective's override (not the whole store).
    try {
      var st = load(wsName()); delete st[id]; lsSet(KEY(wsName()), JSON.stringify(st));
    } catch (e) { /* private mode */ }
  }
  function wsName() { return (global._workspaceName) || 'default'; }

  function load(ws) {
    var raw = lsGet(KEY(ws));
    if (!raw) return {};
    try { var o = JSON.parse(raw); return (o && typeof o === 'object') ? o : {}; }
    catch (e) { return {}; }
  }
  function save(ws, state) { lsSet(KEY(ws), JSON.stringify(state || {})); }

  // ── User-created perspectives: viv.perspective.custom.<ws> → { id: {label, views[]} } ──
  // Built-in perspectives come from the rail-tabs registry; these are made at runtime
  // by the "+ new perspective" action. Their ids are prefixed "p-" (no center page).
  var CKEY = function (ws) { return 'viv.perspective.custom.' + (ws || 'default'); };
  function loadCustom(ws) {
    var raw = lsGet(CKEY(ws || wsName()));
    if (!raw) return {};
    try { var o = JSON.parse(raw); return (o && typeof o === 'object') ? o : {}; } catch (e) { return {}; }
  }
  function saveCustom(ws, obj) { lsSet(CKEY(ws || wsName()), JSON.stringify(obj || {})); }
  function slugify(s) {
    return String(s || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'perspective';
  }
  function createPerspective(label) {
    label = (label && String(label).trim()) || 'New perspective';
    var ws = wsName(), custom = loadCustom(ws);
    var base = 'p-' + slugify(label), id = base, n = 2;
    while (custom[id] || PERSPECTIVE_SET[id]) { id = base + '-' + n; n++; }
    custom[id] = { label: label, views: [] };
    saveCustom(ws, custom);
    return { id: id, label: label };
  }
  function removePerspective(id) {
    var ws = wsName(), custom = loadCustom(ws);
    if (custom[id]) { delete custom[id]; saveCustom(ws, custom); }
  }
  function userPerspectives() {
    var custom = loadCustom(wsName());
    return Object.keys(custom).map(function (id) { return { id: id, label: custom[id].label || id }; });
  }
  function isCustom(id) { return !!loadCustom(wsName())[id]; }
  function perspectiveLabel(id) {
    var custom = loadCustom(wsName());
    if (custom[id]) return custom[id].label || id;
    var t = VivRailTabs && VivRailTabs.get ? VivRailTabs.get(id) : null;
    return (t && t.label) || id;
  }

  // Keep only real view ids, in registry order, de-duplicated — defends every layer
  // against stale/garbage entries (a removed plugin, a hand-edited shared file).
  function sanitize(list) {
    if (!Array.isArray(list)) return null;
    var seen = {}, out = [];
    list.forEach(function (id) {
      if (VIEW_SET[id] && !seen[id]) { seen[id] = true; out.push(id); }
    });
    return out;
  }

  // Effective open-set: user-local ?? workspace-shared ?? built-in default.
  // Always a fresh array (never a reference into a layer's own storage).
  function viewsFor(perspectiveId) {
    var custom = loadCustom(wsName());
    if (custom[perspectiveId]) return sanitize(custom[perspectiveId].views) || [];
    if (!PERSPECTIVE_SET[perspectiveId]) return [];
    var local = sanitize(load(wsName())[perspectiveId]);
    if (local) return local;
    var sh = shared ? sanitize(shared[perspectiveId]) : null;
    if (sh) return sh;
    return (DEFAULTS[perspectiveId] || []).slice();
  }

  function isOpen(perspectiveId, viewId) {
    return viewsFor(perspectiveId).indexOf(viewId) >= 0;
  }

  // Persist the full set for one perspective into the user-local layer (or the
  // custom-perspective store for a user-created perspective).
  function setViewsFor(perspectiveId, viewIds) {
    var clean = sanitize(viewIds) || [];
    var custom = loadCustom(wsName());
    if (custom[perspectiveId]) { custom[perspectiveId].views = clean; saveCustom(wsName(), custom); return; }
    if (!PERSPECTIVE_SET[perspectiveId]) return;
    var st = load(wsName());
    st[perspectiveId] = clean;
    save(wsName(), st);
  }

  // Turn one view on/off for one perspective, preserving order. Writes the whole
  // resolved set (so the first adjustment freezes the then-current effective set
  // into the user-local layer, and every later change edits that).
  function toggleView(perspectiveId, viewId, on) {
    if ((!PERSPECTIVE_SET[perspectiveId] && !isCustom(perspectiveId)) || !VIEW_SET[viewId]) return;
    var set = viewsFor(perspectiveId);
    var at = set.indexOf(viewId);
    if (on) { if (at < 0) set.push(viewId); }
    else { if (at >= 0) set.splice(at, 1); }
    setViewsFor(perspectiveId, set);
  }

  // Drop the user-local override for one perspective → fall back through the layers.
  function resetViewsFor(perspectiveId) {
    if (!PERSPECTIVE_SET[perspectiveId]) return;
    lsDel(KEY(wsName()), perspectiveId);
  }

  // Install the workspace-shared layer (Phase 4 injects this).
  function setShared(map) { shared = (map && typeof map === 'object') ? map : null; }

  var api = {
    PERSPECTIVES: PERSPECTIVES, VIEWS: VIEWS, DEFAULTS: DEFAULTS,
    isPerspective: function (id) { return !!PERSPECTIVE_SET[id] || isCustom(id); },
    isView: function (id) { return !!VIEW_SET[id]; },
    viewsFor: viewsFor, isOpen: isOpen,
    setViewsFor: setViewsFor, toggleView: toggleView, resetViewsFor: resetViewsFor,
    setShared: setShared,
    // User-created perspectives (the "+ new perspective" action).
    createPerspective: createPerspective, removePerspective: removePerspective,
    userPerspectives: userPerspectives, isCustom: isCustom, perspectiveLabel: perspectiveLabel,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivPerspectiveViews = api;
})(typeof window !== 'undefined' ? window : globalThis);
