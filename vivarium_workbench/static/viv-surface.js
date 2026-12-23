// viv-surface.js — one shared renderer for every left-rail tab (registry + deferred
// placement). Each tab registers a descriptor; _init() resolves its effective mode
// (stored override in viv.rail.placement.<ws>, else defaultMode) and calls place().
// place(id,'page'|'dock'|'window') are real; initPopout() rehydrates ?popout=<id>.
(function (global) {
  'use strict';

  var KEY = function (ws) { return 'viv.rail.placement.' + (ws || 'default'); };
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function wsName() { return (global._workspaceName) || 'default'; }
  function load() {
    var raw = lsGet(KEY(wsName()));
    if (!raw) return {};
    try { var o = JSON.parse(raw); return (o && typeof o === 'object') ? o : {}; }
    catch (e) { return {}; }
  }

  var registry = [];
  var inited = false;
  var placedIds = {};
  var handles = {};

  function effectiveMode(desc) {
    var m = load()[desc.id];
    return (m === 'page' || m === 'dock' || m === 'window') ? m : desc.defaultMode;
  }

  // The ?popout=<id> target of this window, or null. initPopout is its SOLE placer.
  function popoutId() {
    try { return new URLSearchParams((global.location && global.location.search) || '').get('popout') || null; }
    catch (e) { return null; }
  }

  function placeOnce(desc) {
    if (placedIds[desc.id]) return;
    placedIds[desc.id] = true;
    try { api.place(desc.id, effectiveMode(desc)); } catch (e) { if (global.console && console.warn) console.warn('VivSurface.place failed for ' + desc.id, e); }
  }

  // The DOM is ready to place into right now (not mid-parse). A study-tool module calls
  // register() from its own ready-time init() and needs handle.ctl synchronously, so when
  // the DOM is ready we place EAGERLY on register — independent of whether _init() has run.
  // placeOnce is idempotent (placedIds), so a later _init won't re-place an eager surface.
  function domReady() {
    return typeof window !== 'undefined' && typeof document !== 'undefined' &&
      document.readyState !== 'loading';
  }

  function register(desc) {
    if (!desc || !desc.id) return {};
    var i;
    for (i = 0; i < registry.length; i++) if (registry[i].id === desc.id) { registry[i] = desc; break; }
    if (i === registry.length) registry.push(desc);
    var h = handles[desc.id] || (handles[desc.id] = { id: desc.id, ctl: null });
    if (inited || domReady()) placeOnce(desc);
    return h;
  }

  function surfaces() { return registry.slice(); }
  function get(id) {
    for (var i = 0; i < registry.length; i++) if (registry[i].id === id) return registry[i];
    return null;
  }

  // A descriptor may carry BOTH a pageSel (its #page-<id> section) and a panelSel (its
  // dockable panel) — a dual-representation surface. Resolve the element per mode: page
  // mode uses the page element, dock/window use the panel element. Single-element surfaces
  // (workspace pages: el/elSelector; cycle/registry/chat/code: panelSel only) still work:
  // the requested kind is preferred, else any element the descriptor has.
  function resolveEl(desc, kind) {
    if (kind === 'page' && desc.pageSel) { var pg = document.querySelector(desc.pageSel); if (pg) return pg; }
    if (kind === 'panel' && desc.panelSel) { var pn = document.querySelector(desc.panelSel); if (pn) return pn; }
    if (desc.el) return desc.el;
    if (desc.elSelector) return document.querySelector(desc.elSelector);
    if (desc.pageSel) return document.querySelector(desc.pageSel);
    if (desc.panelSel) return document.querySelector(desc.panelSel);
    return null;
  }

  // Dual-rep only: when the panel is the active representation (dock/window), the separate
  // #page-<id> section must not stay a routable/active competing page (structurally avoids
  // the old double-render). Strip its page markers without touching any launcher.
  function neutralizeDualPage(desc, panelEl) {
    if (!desc.pageSel || !desc.panelSel) return;
    var pageEl = document.querySelector(desc.pageSel);
    if (pageEl && pageEl !== panelEl) neutralizePage(pageEl, null, desc.id);
  }

  // mode "page": make the surface a real .page section in #viv-content (generalizes
  // plugin-loader.makePageView to an existing element) and wire its rail launcher.
  // A workspace page at its default 'page' mode is already materialized by the template
  // (#page-<id> inside #viv-content) and its rail launcher already has the SPA's own
  // click handler (walkthrough.js). Transforming it again would double-handle clicks.
  function alreadyDefaultPage(desc, el) {
    if (desc.group !== 'workspace' || desc.defaultMode !== 'page' || !el) return false;
    if (typeof el.id !== 'string' || el.id.indexOf('page-') !== 0) return false;
    var p = el.parentNode;
    return !!(p && p.id === 'viv-content');
  }

  function placePage(desc) {
    var id = desc.id;
    var el = resolveEl(desc, 'page');
    // A page shown as a real .page section must never carry the neutralized `hidden`
    // attribute (it would survive a dock→page mode switch and blank the page).
    if (el && el.hidden) el.hidden = false;
    if (alreadyDefaultPage(desc, el)) {
      var pg = (global.__vivPluginPages = global.__vivPluginPages || []);
      if (pg.indexOf(id) < 0) pg.push(id);
      return;
    }
    if (el) {
      var inPlace = typeof el.id === 'string' && el.id.indexOf('page-') === 0;
      if (!inPlace) {
        el.id = 'page-' + id;
        if (el.classList) { el.classList.add('page'); el.classList.remove('vp-has-titlebar'); }
        var tbs = el.querySelectorAll ? el.querySelectorAll('.vp-titlebar') : [];
        for (var i = 0; i < tbs.length; i++) if (tbs[i].parentNode) tbs[i].parentNode.removeChild(tbs[i]);
        var content = document.getElementById('viv-content') || document.querySelector('.viv-content');
        if (content && content.appendChild) content.appendChild(el);
      }
      if (el.dataset) el.dataset.page = id;
      if (el.setAttribute) el.setAttribute('data-page', id);
    }
    var pages = (global.__vivPluginPages = global.__vivPluginPages || []);
    if (pages.indexOf(id) < 0) pages.push(id);
    var sel = desc.launcherSel || desc.railSel;
    var a = sel ? document.querySelector(sel) : null;
    if (a) {
      if (a.classList) a.classList.add('menu-link');
      if (a.dataset) a.dataset.page = id;
      if (a.setAttribute) { a.setAttribute('data-page', id); a.setAttribute('href', '#' + id); }
      if (desc.group !== 'workspace' && !a._vivSurfaceNavBound) {  // SPA owns workspace-page clicks
        a._vivSurfaceNavBound = true;
        a.addEventListener('click', function (e) {
          if (e && e.preventDefault) e.preventDefault();
          // An extension/plugin page opens as a center TAB in the CURRENT perspective
          // (VivCenterTabs → _switchPage with keepViews), so it never takes over or
          // replaces the perspective the user is in — they can drag the tab out to its
          // own window afterwards. Fall back to a plain page switch only if the center
          // tab strip is unavailable.
          if (global.VivCenterTabs && global.VivCenterTabs.add) { global.VivCenterTabs.add(id); return; }
          try { global.location.hash = '#' + id; } catch (x) { /* ignore */ }
          if (typeof global._switchPage === 'function') global._switchPage(id);
        });
      }
    }
  }

  // A page converted to dock/window must stop being a routable page, or the hash router
  // would show it a second time; its launcher stops being a page link.
  function neutralizePage(el, a, id) {
    if (el && el.classList && el.classList.contains && el.classList.contains('page')) {
      el.classList.remove('page'); el.classList.remove('active');
      if (el.removeAttribute) el.removeAttribute('data-page');
      if (el.dataset) delete el.dataset.page;
      // Removing `page` strips the ONLY rule that hid it (`.page{display:none}`); a bare
      // <section> then falls back to display:block and renders stacked under the active
      // page. Hide it explicitly so the demoted #page-<id> section stays out of the flow.
      el.hidden = true;
    }
    if (a) {
      if (a.classList && a.classList.remove) a.classList.remove('menu-link');
      if (a.removeAttribute) {
        a.removeAttribute('data-page');
        if (a.getAttribute && a.getAttribute('href') === '#' + id) a.removeAttribute('href');
      }
      if (a.dataset) delete a.dataset.page;
    }
  }

  // A resolved element is a raw center page section (a #page-* / .page in #viv-content), not a
  // dock panel. A page-only surface (a WORKSPACE tab with no panelSel) has no panel to dock, so
  // dock/window mode must BUILD one around the page (see buildPagePanel) — docking the section
  // itself leaves it the center page with a reserved dock-lane margin (the symptom this fixes).
  function isPageSection(el) {
    if (!el || !el.classList || !el.classList.contains) return false;
    if (el.classList.contains('vp-panel')) return false;          // already a real panel
    if (typeof el.id === 'string' && el.id.indexOf('page-') === 0) return true;
    return el.classList.contains('page');
  }

  // Build the dock-panel representation a page-only surface lacks. Mirrors plugin-loader.makePanel's
  // DOM (vp-panel.viv-plugin-panel > .viv-plugin-panel-body + .vp-resize) so it reuses the proven
  // dockable-panel CSS: the page element becomes the body's content (keeping its id + JS wiring),
  // attached under .viv-layout; VivPanelDock.make adds the titlebar and docks it like any panel.
  // Idempotent per surface (cached on the handle).
  function buildPagePanel(desc, pageEl, launcher) {
    var h = handles[desc.id] || (handles[desc.id] = { id: desc.id, ctl: null });
    if (h.pagePanel) return h.pagePanel;
    var doc = (pageEl && pageEl.ownerDocument) || global.document;
    neutralizePage(pageEl, launcher, desc.id);   // stop the SPA router showing it as a center page
    var wrap = doc.createElement('div');
    wrap.className = 'vp-panel viv-plugin-panel viv-surface-page-panel';
    wrap.id = 'viv-surfpanel-' + desc.id;
    var body = doc.createElement('div');
    body.className = 'viv-plugin-panel-body';
    if (pageEl.parentNode && pageEl.parentNode.removeChild) pageEl.parentNode.removeChild(pageEl);
    if (pageEl.classList && pageEl.classList.add) pageEl.classList.add('viv-surface-page-body');
    body.appendChild(pageEl);
    // neutralizePage() above hides the section (it sets `hidden` so a demoted dual-rep
    // page leaves the center flow). Here the page BECOMES the panel body — its visible
    // representation — so un-hide it, or the docked/windowed panel would render empty.
    pageEl.hidden = false;
    wrap.appendChild(body);
    var grip = doc.createElement('div');
    grip.className = 'vp-resize';
    if (grip.setAttribute) {
      grip.setAttribute('role', 'separator');
      grip.setAttribute('aria-label', 'Resize ' + (desc.label || 'panel') + ' panel');
      grip.setAttribute('title', 'Drag to resize');
    }
    wrap.appendChild(grip);
    var layout = doc.querySelector('.viv-layout');
    if (layout && layout.appendChild) layout.appendChild(wrap);
    h.pagePanel = wrap; h.pageGrip = grip; h.pageBody = body;
    return wrap;
  }

  // mode "dock": wrap the PANEL element as a VivPanelDock panel; the rail launcher toggles it.
  // A module supplies module-specific options via desc.dockOpts (ghostIcon, route, docks,
  // resizeHandle, dragHandles, defaultDock, defaultSize, popout, onOpen, onClose, …); those
  // win. viv-surface always OWNS the base options panel/layout/mainEl/key/label/launcher —
  // dockOpts cannot override them. Legacy single-element surfaces (no dockOpts) keep their
  // desc.resizeHandle/desc.side/desc.build/desc.popout behavior.
  function placeDock(desc) {
    var raw = resolveEl(desc, 'panel');
    var Dock = global.VivPanelDock;
    if (!raw || !Dock || typeof Dock.make !== 'function') return;
    var id = desc.id;
    var h = handles[id] || (handles[id] = { id: id, ctl: null });
    var sel = desc.launcherSel || desc.railSel;
    var a = sel ? document.querySelector(sel) : null;
    // A WORKSPACE page surface is a Perspective. Its Perspective rail link must stay a
    // perspective switcher — it must NOT be demoted (neutralizePage) or carry the
    // view-open highlight. When such a surface is docked as a VIEW, its VIEWS entry
    // (#viv-view-<id>) is the launcher that gets demoted + highlighted + toggled; if the
    // view is put away (no VIEWS entry) there is simply no launcher, and the Perspective
    // link is left untouched.
    if (desc.group === 'workspace') a = document.getElementById('viv-view-' + id) || null;
    // Page-only WORKSPACE surface: build the panel it lacks; else dock the panel element in place.
    var el, pageGrip = null;
    if (desc.group === 'workspace' && isPageSection(raw)) {
      el = buildPagePanel(desc, raw, a);
      pageGrip = h.pageGrip;
    } else {
      el = raw;
      neutralizePage(el, a, id);
      neutralizeDualPage(desc, el);
    }
    var opts = {};
    // Legacy/base defaults — overridable by dockOpts.
    opts.resizeHandle = pageGrip || desc.resizeHandle;
    opts.docks = ['left', 'right', 'bottom', 'top'];
    opts.defaultDock = desc.side || 'left';
    opts.onOpen = desc.build;
    opts.popout = desc.popout || function () { Dock.popout(id); };
    if (desc.dockOpts) { for (var k in desc.dockOpts) if (Object.prototype.hasOwnProperty.call(desc.dockOpts, k)) opts[k] = desc.dockOpts[k]; }
    // Base options viv-surface always owns (set AFTER dockOpts so they can't be overridden).
    opts.panel = el;
    opts.layout = document.querySelector('.viv-layout');
    opts.mainEl = document.querySelector('.viv-main');
    opts.key = desc.dockKey || id;   // dockKey preserves a legacy saved-layout key (e.g. chat: id 'chat', key 'ai')
    // The docked/floating panel title names the VIEW (its noun), so investigations
    // reads "Investigation" here — not "Investigate", which is the PERSPECTIVE verb
    // kept on the rail. centerLabel is the view's name; fall back to label.
    opts.label = desc.centerLabel || desc.label;
    opts.launcher = a;               // a VIEWS entry for a workspace surface, else the rail link
    // A center-capable (page-backed) surface can be docked back INTO the main window as a
    // center tab by dropping it on the central zone. The dock engine calls onCenterDrop on
    // such a drop; here it re-homes the surface to the center and adds its tab.
    if (centerCapable(desc)) {
      opts.onCenterDrop = function () {
        try { toCenter(id); } catch (e) { /* ignore */ }
        if (global.VivCenterTabs && global.VivCenterTabs.add) global.VivCenterTabs.add(id);
      };
    }
    // A PANEL surface (Study/Graph/Chat/Registry/… — not a workspace perspective page)
    // docks into the main window as a real center tab via the engine: the center stack
    // hosts its existing panel element (no rebuild, so no blank tab and no double-layer).
    // Page surfaces keep the page-based center path above (onCenterDrop).
    if (desc.group !== 'workspace') opts.centerDock = true;
    var ctl = Dock.make(opts);
    h.ctl = ctl;
    // A module that supplies dockOpts owns its own launcher-toggle wiring (studies keeps its
    // tog.addEventListener with userToggled/didDrag). viv-surface only auto-binds a toggle for
    // the legacy no-dockOpts path, and never for a workspace page surface — views-rail owns the
    // VIEWS-entry click — so it never double-binds a managed launcher.
    if (a && ctl && !desc.dockOpts && desc.group !== 'workspace' && !a._vivSurfaceDockBound) {
      a._vivSurfaceDockBound = true;
      a.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        if (h.ctl && h.ctl.toggle) h.ctl.toggle();
      });
    }
  }

  // mode "window": the rail launcher becomes a button that pops the surface into its own
  // window; nothing is docked or paged in the main window.
  function placeWindow(desc) {
    var id = desc.id;
    // In this surface's own ?popout window, initPopout already shows it full-window
    // as a page (body.viv-popout-pagemode); don't neutralize the page it activated.
    if (id === popoutId() && document.body && document.body.classList &&
        document.body.classList.contains('viv-popout-pagemode')) return;
    var sel = desc.launcherSel || desc.railSel;
    var a = sel ? document.querySelector(sel) : null;
    // As in placeDock: a WORKSPACE page surface is a Perspective, so its popout launcher
    // is the VIEWS entry (#viv-view-<id>), never the Perspective rail link (which stays a
    // perspective switcher). No VIEWS entry → no launcher, Perspective link untouched.
    if (desc.group === 'workspace') a = document.getElementById('viv-view-' + id) || null;
    var winEl = resolveEl(desc, 'panel');
    neutralizePage(winEl, a, id);
    neutralizeDualPage(desc, winEl);
    if (!a) return;
    if (a.setAttribute) a.setAttribute('role', 'button');
    if (!a._vivSurfaceWinBound) {
      a._vivSurfaceWinBound = true;
      a.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        var po = desc.popout || (desc.dockOpts && desc.dockOpts.popout);
        if (po) po();
        else if (global.VivPanelDock && global.VivPanelDock.popout) global.VivPanelDock.popout(id);
      });
    }
  }

  // In a ?popout=<id> window for a registered surface: rehydrate it. Paged surfaces show
  // as a full page (body.viv-popout-pagemode); panel surfaces open their panel.
  function initPopout() {
    var id;
    try { id = new URLSearchParams((global.location && global.location.search) || '').get('popout'); } catch (e) { return false; }
    var desc = id ? get(id) : null;
    if (!desc || !document.body) return false;
    var paged = effectiveMode(desc) === 'page' || desc.defaultMode === 'page' ||
      !!(document.getElementById && document.getElementById('page-' + id));
    if (paged) {
      document.body.classList.add('viv-popout', 'viv-popout-pagemode');
      if (typeof global._switchPage === 'function') global._switchPage(id);
      return true;
    }
    // Panel surface: like plugin-loader, dock it to get a controller, mark it popped
    // (CSS shows .vp-popped full-window) and open it.
    var h = handles[id];
    if (!(h && h.ctl)) placeDock(desc);
    h = handles[id];
    if (!(h && h.ctl && typeof h.ctl.open === 'function')) return false;
    document.body.classList.add('viv-popout');
    var el = resolveEl(desc, 'panel');
    if (el && el.classList) el.classList.add('vp-popped');
    h.ctl.open();
    return true;
  }

  function place(id, mode) {
    api._placed.push([id, mode]); // always recorded (dock/window transforms land later)
    if (mode === 'page') {
      var desc = get(id);
      if (desc) placePage(desc);
    } else if (mode === 'dock') {
      var d = get(id);
      if (d) placeDock(d);
    } else if (mode === 'window') {
      var w = get(id);
      if (w) placeWindow(w);
    }
  }

  function _init() {
    if (inited) return;
    inited = true;
    registry.slice().forEach(placeOnce);
  }

  // The VivPanelDock controller for a surface once it has been placed in dock mode
  // (null before then). Lets a center tab materialize a page-mode view as a dock
  // panel (place(id,'dock')) and then begin its drag (ctl.beginDrag).
  function controller(id) { var h = handles[id]; return (h && h.ctl) || null; }

  // Can this surface live in the center tab group? Only page-backed surfaces (a
  // #page-<id> section or a pageSel) — the center hosts pages, not bare panels.
  function centerCapable(desc) {
    if (!desc) return false;
    // INTERIM: the page-based center can only safely host a PURE PAGE surface — a
    // workspace-group perspective page (investigations/resources/market/modules/
    // simulations/github) that renders its real content into #page-<id> and has no
    // dock panel of its own. A dual-rep view (studies/study: content renders into the
    // PANEL, its #page-<id> is empty while docked) would show blank, and a panel-only
    // view (graph/registry/chat/code) has no page at all. Hosting those in the main
    // window is the center-as-dock-zone work; until then they do not offer the center
    // drop (no blank tab, no re-dock duplication).
    if (desc.group !== 'workspace') return false;
    return !!((desc.pageSel && document.querySelector(desc.pageSel)) ||
      (document.getElementById && document.getElementById('page-' + desc.id)));
  }

  // Move a center-capable surface OUT of its dock and back into the main window as a
  // routable center page — the inverse of center-tabs.dragOut. The caller then adds it
  // to the center tab strip (VivCenterTabs.add). Two cases:
  //   • page-only surface (buildPagePanel wrapped the page AS the dock body): pull the
  //     page back out into #viv-content and tear the wrapper + its controller down.
  //   • dual-rep surface (studies/study: a separate #page-<id> + a native panel): just
  //     hide the dock; the page already lives in #viv-content. Keep the panel element so
  //     the surface can be re-docked later.
  function toCenter(id) {
    var desc = get(id);
    if (!desc || !centerCapable(desc)) return false;
    var h = handles[id];
    if (h && h.pagePanel) {
      // Reverse buildPagePanel: lift the page out of the wrapper body, drop the wrapper.
      var body = h.pageBody, pageEl = body && body.firstChild;
      if (pageEl) {
        if (pageEl.classList) pageEl.classList.remove('viv-surface-page-body');
        if (pageEl.parentNode) pageEl.parentNode.removeChild(pageEl);
        var content = document.getElementById('viv-content') || document.querySelector('.viv-content');
        if (content && content.appendChild) content.appendChild(pageEl);
      }
      if (h.ctl && h.ctl.remove) { try { h.ctl.remove(true); } catch (e) { /* ignore */ } }
      h.pagePanel = null; h.pageBody = null; h.pageGrip = null; h.ctl = null;
    } else if (h && h.ctl) {
      // Dual-rep: hide the native dock panel but keep it (and its controller) for re-docking.
      try { if (h.ctl.remove) h.ctl.remove(false); else if (h.ctl.setOpen) h.ctl.setOpen(false); } catch (e) { /* ignore */ }
      h.ctl = null;
    }
    placePage(desc);   // restore the routable #page-<id> + its launcher in #viv-content
    return true;
  }

  var api = { register: register, surfaces: surfaces, get: get, place: place, controller: controller, toCenter: toCenter, initPopout: initPopout, _init: _init, _placed: [] };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivSurface = api;

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', _init);
    else _init();
  }
})(typeof window !== 'undefined' ? window : globalThis);
