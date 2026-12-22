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
  var TOGGLE_ID = 'viv-graph-toggle';
  var GRAPH_ID = 'investigation-dag-fs';
  var ctl = null;

  function el(id) { return document.getElementById(id); }

  // Re-layout the DAG for the panel's current size/dock, then fit it to view.
  function relayoutAndFit() {
    try { if (typeof global._setGraphOrientationForDock === 'function') global._setGraphOrientationForDock(); } catch (e) { /* ignore */ }
    try { if (typeof global._aigFillToScreen === 'function') global._aigFillToScreen(); }
    catch (e) { try { if (typeof global._aigFit === 'function') global._aigFit(); } catch (e2) { /* ignore */ } }
  }

  // The DAG renders when an investigation opens — which can be AFTER this panel is
  // open. Watch the nodes container and fit whenever it (re)renders while the panel
  // is open, so a freshly-rendered graph is always fit to the panel instead of
  // overflowing at its natural (large) scale. Debounced.
  var _fitT = null;
  function _scheduleFit() {
    if (!(ctl && ctl.isOpen && ctl.isOpen())) return;
    if (_fitT) { try { clearTimeout(_fitT); } catch (e) { /* ignore */ } }
    _fitT = setTimeout(relayoutAndFit, 90);
  }
  function _observeNodes() {
    var nodes = el('investigation-dag-nodes');
    if (!nodes || !global.MutationObserver) return;
    try { new global.MutationObserver(_scheduleFit).observe(nodes, { childList: true }); }
    catch (e) { /* ignore */ }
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
    };

    _observeNodes();
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
  global._initGraphPanel = init;
})(typeof window !== 'undefined' ? window : globalThis);
