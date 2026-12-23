// rail-surface-bootstrap.js — registers the WORKSPACE-group rail tabs (rail-tabs.js) with
// VivSurface. Each is a center page by default; viv-surface leaves a default-mode page
// inert (already materialized by the template + wired by walkthrough.js) and only
// transforms it when the stored placement override is dock/window.
(function (global) {
  'use strict';

  var Tabs = global.VivRailTabs;
  var Surf = global.VivSurface;
  if (typeof require !== 'undefined') {
    if (!Tabs) { try { Tabs = require('./rail-tabs.js'); } catch (e) { /* browser */ } }
    if (!Surf) { try { Surf = require('./viv-surface.js'); } catch (e) { /* browser */ } }
  }

  function bootstrap(tabs, surf) {
    tabs = tabs || Tabs; surf = surf || Surf;
    if (!tabs || !surf || !tabs.TABS || typeof surf.register !== 'function') return 0;
    var n = 0;
    tabs.TABS.forEach(function (tab) {
      if (tab.group !== 'workspace' || !tab.pageSel) return;   // Search has no page: placement-exempt
      var el = null;
      try { el = (tab.pageSel && global.document) ? global.document.querySelector(tab.pageSel) : null; } catch (e) { el = null; }
      surf.register({
        id: tab.id, el: el, group: 'workspace', label: tab.label, centerLabel: tab.centerLabel,
        defaultMode: 'page', allowedModes: tab.allowedModes, launcherSel: tab.railSel
      });
      n++;
    });
    return n;
  }

  var api = { bootstrap: bootstrap };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivRailSurfaceBootstrap = api;
  bootstrap();
})(typeof window !== 'undefined' ? window : globalThis);
