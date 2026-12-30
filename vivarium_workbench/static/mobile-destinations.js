// mobile-destinations.js — the PURE mobile-navigation manifest.
//
// On a phone (<=640px) the desktop IA (Perspectives / Views / center tabs / dock
// geometry) collapses: everything is a full-screen sheet, so those four concepts
// buy nothing and only overload navigation. This module erases the distinction and
// models the phone as a flat set of "places" (DESTINATIONS), each full-screen:
//
//   - a PAGE destination  = a workspace surface (Investigate, Resources, Catalog,
//     Process, Runs DB, Branch)   → activated via window._switchPage(id)
//   - a VIEW destination  = a study tool   (Studies, Study, Graph, Registry,
//     Discovery, Chat, Code)       → opened as a dock sheet (VivPanelDock)
//
// The single source of truth is VivRailTabs.TABS, so there is exactly ONE entry
// per surface (the desktop drawer duplicates the six surfaces as both a Perspective
// link AND a View launcher; deriving from TABS de-duplicates them structurally).
// Search is a page-less ⌘K action, not a place — excluded.
//
// This is pure logic + lookups (no DOM): the controller (mobile-panels.js) renders
// the bottom bar from relevantDestinations()/barModel() and sources icons from the
// rail. require()-able under node for tests.
(function (global) {
  'use strict';

  // Resolve the registry LAZILY (at call time), so this module is independent of
  // script load order — rail-tabs.js may be included after it in the template.
  function railTabs() {
    var rt = global.VivRailTabs;
    if (!rt && typeof require !== 'undefined') {
      try { rt = require('./rail-tabs.js'); } catch (e) { /* browser */ }
    }
    return rt;
  }

  // Bottom-bar inline preference (the approved default: Studies · Graph · Catalog ·
  // Chat). Destinations not listed fall after these, in registry order.
  var PRIORITY = ['studies', 'graph', 'market', 'chat', 'study', 'registry', 'cycle', 'code'];

  // Extra context gates for VIEW destinations that are available but only
  // meaningful when something is open on screen. (Availability itself — a view's
  // launcher being present/not feature-hidden — is handled by ctx.availableViews,
  // which naturally drops the live-only tools chat/code/cycle in the read-only
  // snapshot without this module guessing whether the backend is live.)
  var VIEW_GATE = {
    graph: function (c) { return !!c.investigationOpen; },
    study: function (c) { return !!c.studyOpen; },
  };

  function tabs() { var rt = railTabs(); return (rt && rt.TABS) || []; }

  // Every "place": a tab with a center page (kind 'page') or a dock panel (kind
  // 'view'). Search (no page, no panel) is excluded. One entry per id.
  function destinations() {
    var out = [], seen = {};
    tabs().forEach(function (t) {
      if (seen[t.id]) return;
      var isView = t.group === 'study-tools';
      var isPage = !isView && !!t.pageSel;
      if (!isView && !isPage) return;          // Search / page-less actions
      seen[t.id] = true;
      out.push({ id: t.id, label: t.label || t.id, kind: isView ? 'view' : 'page' });
    });
    return out;
  }

  function prioritize(list) {
    return list.slice().sort(function (a, b) {
      var ia = PRIORITY.indexOf(a.id); if (ia < 0) ia = PRIORITY.length;
      var ib = PRIORITY.indexOf(b.id); if (ib < 0) ib = PRIORITY.length;
      return ia - ib;                          // stable for equal ranks (registry order)
    });
  }

  // Destinations relevant to the current on-screen context, in bottom-bar order.
  // ctx = { availableViews:[keys], currentPage, investigationOpen, studyOpen, openViewKey }
  //   - PAGE destinations are always relevant (their center section always exists).
  //   - VIEW destinations are relevant only if available (launcher present / not
  //     feature-hidden, or already open) AND their context gate passes.
  function relevantDestinations(ctx) {
    var c = ctx || {};
    var avail = {};
    (c.availableViews || []).forEach(function (k) { avail[k] = true; });
    var keep = destinations().filter(function (d) {
      if (d.kind === 'page') return true;
      if (!avail[d.id]) return false;
      var gate = VIEW_GATE[d.id];
      return gate ? gate(c) : true;
    });
    return prioritize(keep);
  }

  // Split the relevant list into the bar's inline slots + a "More" overflow.
  // "Content" is not a destination, so it never counts against the cap.
  function barModel(relevantList, activeId, cap) {
    var list = relevantList || [];
    var n = cap > 0 ? cap : list.length;
    var inline = list.slice(0, n);
    var more = list.slice(n);
    var moreActive = more.some(function (d) { return d.id === activeId; });
    return { inline: inline, more: more, moreActive: moreActive };
  }

  // Which destination is foreground: an open view-sheet wins over the base page.
  function activeId(ctx) {
    var c = ctx || {};
    return c.openViewKey || c.currentPage || '';
  }

  var api = {
    PRIORITY: PRIORITY,
    destinations: destinations,
    relevantDestinations: relevantDestinations,
    barModel: barModel,
    activeId: activeId,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivMobileDestinations = api;
})(typeof window !== 'undefined' ? window : globalThis);
