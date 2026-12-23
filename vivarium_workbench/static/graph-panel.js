// graph-panel.js — the investigation graph (study DAG) as a movable/dockable VIEW.
//
// The graph used to live inline at the bottom of the investigation detail. This
// extracts it into its own panel in the VIEWS group: at init it REPARENTS the
// existing #investigation-dag-fs block (toolbar + shell + nodes/edges) into the
// panel body, so all the aig-* rendering in walkthrough.js keeps working (it
// targets elements by id, which are unchanged). The panel is registered through
// VivSurface like the other dock views, and participates in the per-perspective
// view-sets (perspective-views.js) — on by default in the Investigate perspective,
// docked bottom.
(function (global) {
  'use strict';

  var PANEL_ID = 'viv-graph-panel';
  var BODY_ID = 'viv-graph-body';
  var SUBHEAD_ID = 'viv-graph-subhead';
  var TOGGLE_ID = 'viv-graph-toggle';
  var GRAPH_ID = 'investigation-dag-fs';
  var ctl = null;

  function el(id) { return document.getElementById(id); }

  // Fill the small sub-header row with the name of the investigation whose graph is
  // shown (walkthrough.js calls this when an investigation detail loads). An empty
  // title hides the row.
  function setInvestigation(title) {
    var sub = el(SUBHEAD_ID);
    if (!sub) return;
    var t = (title == null) ? '' : String(title).trim();
    if (!t) { sub.hidden = true; sub.textContent = ''; return; }
    sub.innerHTML = '<span class="viv-graph-subhead-label">Investigation:</span> ';
    sub.appendChild(document.createTextNode(t));   // textContent path — never inject title as HTML
    sub.title = t;
    sub.hidden = false;
  }

  // Re-layout the DAG for the panel's current size/dock, then fit it to view.
  function relayoutAndFit() {
    try { if (typeof global._setGraphOrientationForDock === 'function') global._setGraphOrientationForDock(); } catch (e) { /* ignore */ }
    try { if (typeof global._aigFillToScreen === 'function') global._aigFillToScreen(); }
    catch (e) { try { if (typeof global._aigFit === 'function') global._aigFit(); } catch (e2) { /* ignore */ } }
  }

  // Fit the graph to the panel ONCE when a NEW investigation's DAG is shown — NOT on
  // every re-render. _renderInvestigationDag re-wipes/rebuilds the nodes on zoom, a
  // card move/resize, a band change, etc.; re-fitting on those would snap the user's
  // zoom/scroll back to the fit view. walkthrough.js calls fitForInvestigation(slug)
  // only on the fresh per-investigation render (the detail-load path).
  var _fittedInv = null;
  function fitForInvestigation(slug) {
    if (!(ctl && ctl.isOpen && ctl.isOpen())) { _fittedInv = null; return; }
    if (slug && slug === _fittedInv) return;   // already fitted this investigation — leave the user's view
    _fittedInv = slug || null;
    setTimeout(relayoutAndFit, 60);
  }

  function init() {
    var panel = el(PANEL_ID);
    var body = el(BODY_ID);
    var graph = el(GRAPH_ID);
    var layout = document.querySelector('.viv-layout');
    var mainEl = document.querySelector('.viv-main');
    if (!panel || !body || !layout || !mainEl || !global.VivPanelDock || !global.VivSurface) return;

    // Move the graph block out of the investigation detail and into the panel body.
    // (Reparenting OUT of #page-investigations also protects it from detail re-renders.)
    if (graph && graph.parentElement !== body) body.appendChild(graph);
    // The DAG now lives in the Graph PANEL, not in #page-investigations. The legacy
    // "study-open" compaction (style.css .inv-study-open) hid the overview to keep
    // only the inline graph as a nav strip — but the graph is gone from the page, so
    // that rule would blank the center. Mark the detail view so the overview (intro +
    // decision cockpit) stays visible: in this layout the center IS the overview.
    var detailEl = el('investigation-detail-view');
    if (detailEl && detailEl.classList) detailEl.classList.add('inv-graph-paneled');

    var head = panel.querySelector('.viv-graph-head');
    var h = global.VivSurface.register({
      id: 'graph', group: 'study-tools', defaultMode: 'dock', allowedModes: ['page', 'dock', 'window'],
      panelSel: '#' + PANEL_ID, launcherSel: '#' + TOGGLE_ID, label: 'Investigation graph',
      dockOpts: {
        docks: ['left', 'right', 'bottom', 'top'],
        resizeHandle: 'viv-graph-resize-handle',
        dragHandles: head ? [head] : [],
        defaultDock: 'bottom', defaultSize: { side: 420, bottom: 340 },
        // (No pop-out-to-window: the graph docks/moves/resizes in place, which is the ask.)
        // Render the current investigation's DAG to the new footprint on open / dock / resize.
        onOpen: function () { setTimeout(relayoutAndFit, 60); },
        onDock: function () { setTimeout(relayoutAndFit, 60); },
        onResize: function () { relayoutAndFit(); },
        onClose: function () { _fittedInv = null; },   // re-open re-fits the current investigation
      },
    });
    ctl = h && h.ctl;

    // A module that supplies dockOpts owns its own launcher-toggle wiring (viv-surface
    // only auto-binds the no-dockOpts path), so bind the rail Graph button here.
    var tog = el(TOGGLE_ID);
    if (tog) tog.addEventListener('click', function (ev) {
      ev.preventDefault();
      if (!ctl) return;
      if (ctl.didDrag && ctl.didDrag()) return;
      ctl.toggle();
    });

    global.GraphPanel = {
      toggle: function () { if (ctl) ctl.toggle(); },
      open: function () { if (ctl) ctl.open(); },
      close: function () { if (ctl) ctl.close(); },
      isOpen: function () { return !!(ctl && ctl.isOpen && ctl.isOpen()); },
      dockMenu: function (anchor) { if (ctl) ctl.openDockMenu(anchor); },
      collapse: function () { if (ctl) ctl.collapse(); },
      expand: function () { if (ctl) ctl.expand(); },
      relayout: relayoutAndFit,
      fitForInvestigation: fitForInvestigation,
      setInvestigation: setInvestigation,
    };
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
  global._initGraphPanel = init;
})(typeof window !== 'undefined' ? window : globalThis);
