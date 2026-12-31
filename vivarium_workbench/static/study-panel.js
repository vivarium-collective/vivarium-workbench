// study-panel.js — a dockable Study-detail panel built on VivPanelDock.
//
// Double-clicking a graph node (or a study card / ref link) opens the
// /studies/<name> route in THIS panel's iframe, as a free-floating, redockable
// window (docks left/right/bottom/top, resizes, pops out) that is INDEPENDENT of
// the investigation graph above it — you can move it, redock it, or collapse it
// without disturbing the graph. One reusable panel: each open retargets its iframe.
//
// Entry point: window.StudyPanel.open(name, tab). _openStudyInsideInvestigation
// (walkthrough.js) routes graph-node opens here.
(function (global) {
  'use strict';
  var PANEL_ID = 'viv-study-panel';
  var TOGGLE_ID = 'viv-study-toggle';
  var ctl = null;
  var current = '';

  // The Study tab's effective placement for this load (Page / Panel / Window),
  // chosen in Settings → Tabs. Reloaded on change, so it is fixed per page-load.
  function studyMode() {
    try {
      var m = global.VivRailPlacement && global.VivRailPlacement.modeOf && global.VivRailPlacement.modeOf('study');
      return (m === 'page' || m === 'dock' || m === 'window') ? m : 'dock';
    } catch (e) { return 'dock'; }
  }

  // The Study tab's LANDING, shown when no single study is open: the full list of
  // every study in the workspace, click-to-open — the Study twin of the Investigate
  // list. Reuses the SAME renderer the Investigate page's "Studies" view used
  // (_renderStudyBrowseTable), so the table (Study · Investigation · Status · …) is
  // identical. Rows call _openStudyEmbeddedNewTab → StudyPanel.open (opens detail).
  function renderStudyList(attempt) {
    var host = el('viv-study-list');
    if (!host) return;
    attempt = attempt || 0;
    function paint() {
      if (typeof global._renderStudyBrowseTable === 'function') {
        try { global._renderStudyBrowseTable(host); return; } catch (e) { /* fall through to fallback */ }
      }
      var list = (global._investigations || []);
      host.innerHTML = list.length
        ? list.map(function (s) {
            var name = s.name || s.slug || '';
            return '<button type="button" data-study="' + name.replace(/"/g, '&quot;') + '" ' +
              'style="display:block;width:100%;text-align:left;border:none;border-bottom:1px solid #eef2f7;background:transparent;padding:10px 16px;cursor:pointer;font:inherit">' +
              (s.title || name) + '</button>';
          }).join('')
        : '<div style="padding:28px;text-align:center;color:#64748b">No studies in this workspace yet.</div>';
      Array.prototype.forEach.call(host.querySelectorAll('[data-study]'), function (b) {
        b.addEventListener('click', function () {
          var n = b.getAttribute('data-study');
          if (n && global._openStudyEmbeddedNewTab) global._openStudyEmbeddedNewTab(n);
          else if (n && global.StudyPanel) global.StudyPanel.open(n);
        });
      });
    }
    // The studies array (window._investigations) loads asynchronously after boot.
    // Keep the "Loading studies…" placeholder and RETRY until it's ready, so we
    // never flash "No studies in this workspace yet" before the data arrives.
    function retry() { if (attempt < 25) setTimeout(function () { renderStudyList(attempt + 1); }, 200); else paint(); }
    if (global._investigations && global._investigations.length) { paint(); return; }
    try {
      if (global.DS && typeof global.DS.loadInvestigationsFlat === 'function') {
        global.DS.loadInvestigationsFlat().then(function (lst) {
          if (lst && lst.length && !(global._investigations && global._investigations.length)) global._investigations = lst;
          if (global._investigations && global._investigations.length) paint(); else retry();
        }).catch(retry);
        return;
      }
    } catch (e) { /* fall through */ }
    retry();   // DS not ready yet — retry rather than paint an empty list
  }

  // Toggle the two faces of the Study body: the LIST (no study open) vs the
  // single-study DETAIL (the iframe + the "← Back" bar). Called on every open/back
  // so the dock panel and the #page-study page stay in sync.
  function reflectEmpty() {
    var listEl = el('viv-study-list'), frame = el('viv-study-frame');
    var has = !!current;
    if (frame) frame.style.display = has ? '' : 'none';
    if (listEl) {
      listEl.style.display = has ? 'none' : '';
      if (!has) renderStudyList();
    }
    syncArchiveBtn();
    // When Study is the active center tab, (un)promote its action buttons to the tab
    // strip to match the open/list state — promote on open, drop on back-to-list.
    try {
      if (global.VivCenterTabs && global.VivCenterTabs.active &&
          global.VivCenterTabs.active() === 'study' && global.VivCenterTabs.syncPromoted) {
        global.VivCenterTabs.syncPromoted();
      }
    } catch (e) { /* center tabs optional */ }
  }

  // Dual-representation sync. #viv-study-body (the studies list + the open-study
  // iframe) is a SINGLE element shared between the dock panel and the #page-study
  // center page. The setup-time relocate only covered static 'page' placement, so
  // when Study was shown as a center TAB sharing the strip with another view — or
  // docked into a shared tab group — #page-study went .active but EMPTY (the body
  // was still in the hidden dock panel), rendering blank. Keep the body wherever the
  // active surface is: in #page-study when that page is active, otherwise in the dock
  // panel. Driven by the one-shot viv:page-switch event (see setup) — NOT a
  // MutationObserver on the class, which ping-pongs against neutralizePage.
  function syncStudyBody() {
    var body = el('viv-study-body'); if (!body) return;
    var pageEl = el('page-study');
    var panelEl = el(PANEL_ID);
    var pageActive = !!(pageEl && pageEl.classList.contains('active'));
    if (pageActive && pageEl) {
      // When Study's placement is 'dock' (the default), viv-surface's placeDock ran
      // neutralizePage() on #page-study — it STRIPPED the `page` class and set hidden,
      // so .page.active never matched and the center tab rendered 0×0. Re-promote it to
      // a real page here, since it is the active center surface right now.
      pageEl.classList.add('page');
      if (pageEl.hidden) pageEl.hidden = false;
      if (body.parentNode !== pageEl) { pageEl.appendChild(body); try { pageEl.style.padding = '0'; } catch (e) { /* ignore */ } }
    } else if (panelEl && body.parentNode !== panelEl) {
      panelEl.appendChild(body);   // back to the dock panel (its last child, where the template places it)
    }
    reflectEmpty();
  }

  // Per-investigation Archive/Restore control in the panel header. Visible only
  // when the open study is a member of the currently-open investigation and the
  // backend is live (POST). walkthrough.js owns the state + the action; this just
  // reflects it for the open study.
  function syncArchiveBtn() {
    var isSnap = (global.__DASH_CONFIG__ || {}).mode === 'snapshot';
    var open = !!current;
    // Back / Edit / Shortcuts apply to any open study. Edit is live-only
    // (inline-edit writes to the workspace); Back + Shortcuts work in both modes.
    var back = el('viv-study-back'); if (back) back.style.display = open ? '' : 'none';
    var edit = el('viv-study-edit'); if (edit) edit.style.display = (open && !isSnap) ? '' : 'none';
    var sc = el('viv-study-shortcuts'); if (sc) sc.style.display = open ? '' : 'none';
    var run = el('viv-study-run'); if (run) run.style.display = (open && !isSnap) ? '' : 'none';
    syncNavBtns();   // previous / next study in the open investigation's order
    // Archive/Restore: only when the open study is a member of the current
    // investigation and the backend is live.
    var btn = el('viv-study-archive');
    if (!btn) return;
    var state = (!isSnap && open && typeof global._invArchiveStateFor === 'function')
      ? global._invArchiveStateFor(current) : null;
    if (!state) { btn.style.display = 'none'; return; }
    btn.style.display = '';
    btn.disabled = false;
    if (state === 'archived') {
      btn.textContent = 'Restore';
      btn.title = 'Restore this study to the active graph of this investigation';
    } else {
      btn.textContent = 'Archive';
      btn.title = 'Archive this study (hide it from this investigation\u2019s graph)';
    }
  }
  // ── Previous / next study navigation (in the open investigation's order) ────
  // Neighbors come from the OPEN investigation's ordered studies list, cached per
  // investigation so a click is synchronous. Opening a neighbor reuses the same
  // embedded-open path as clicking the study in the list / graph.
  var _navOrder = [];     // ordered study slugs of _navInv
  var _navInv = null;     // investigation _navOrder was fetched for
  var _navFetching = false;

  function _currentInvestigation() {
    try { if (global._wsStudyTabs && global._wsStudyTabs.investigation) return global._wsStudyTabs.investigation; }
    catch (e) { /* ignore */ }
    return (global._wsInvestigation || null);
  }

  function _ensureNavOrder(cb) {
    var inv = _currentInvestigation();
    if (!inv) { _navOrder = []; _navInv = null; if (cb) cb(); return; }
    if (inv === _navInv) { if (cb) cb(); return; }   // cached
    if (_navFetching) return;
    _navFetching = true;
    function _apply(d) {
      _navFetching = false;
      var studies = (d && (d.studies || d.members)) || [];
      _navOrder = studies.map(function (s) {
        return (typeof s === 'string') ? s : (s && (s.name || s.slug || s.study));
      }).filter(Boolean);
      _navInv = inv;
      if (cb) cb();
    }
    function _fail() { _navFetching = false; if (cb) cb(); }
    // Resolve through the data-source so the neighbor list loads in BOTH modes:
    // local (GET /api/investigation/<id>) AND snapshot, where the published static
    // bundle serves it only at /api/investigation/<id>.json. A raw fetch of the
    // un-suffixed path 404s on a published site, which left prev/next dead there.
    try {
      if (global.DS && typeof global.DS.loadInvestigation === 'function') {
        global.DS.loadInvestigation(inv).then(_apply, _fail);
        return;
      }
    } catch (e) { /* DS unavailable — fall through to the raw fetch */ }
    // No DS on this page (e.g. a published bundle that doesn't ship data-source.js):
    // try the live un-suffixed path first, then the .json snapshot path the static
    // bundle serves it at. Without the .json fallback the 404 left _navOrder empty,
    // so prev/next were permanently disabled on a published hub.
    var base = (global.__BASE_PATH__ || '');
    var url = base + '/api/investigation/' + encodeURIComponent(inv);
    function _get(u) {
      return fetch(u, { headers: { Accept: 'application/json' } })
        .then(function (r) { return r.ok ? r.json() : null; });
    }
    _get(url)
      .then(function (d) { return d != null ? d : _get(url + '.json'); })
      .then(_apply, _fail);
  }

  function _navNeighbor(dir) {
    var i = _navOrder.indexOf(current);
    if (i < 0) return null;
    var j = i + dir;
    return (j >= 0 && j < _navOrder.length) ? _navOrder[j] : null;
  }

  function _openNeighbor(slug) {
    if (!slug || slug === current) return;
    if (typeof global._openStudyEmbeddedNewTab === 'function') global._openStudyEmbeddedNewTab(slug);
    else if (global.StudyPanel && typeof global.StudyPanel.open === 'function') global.StudyPanel.open(slug);
  }

  function syncNavBtns() {
    var prev = el('viv-study-prev'), next = el('viv-study-next');
    if (!prev && !next) return;
    var show = !!current && !!_currentInvestigation();
    if (!show) {
      if (prev) prev.style.display = 'none';
      if (next) next.style.display = 'none';
      return;
    }
    _ensureNavOrder(function () {
      var p = _navNeighbor(-1), n = _navNeighbor(1);
      if (prev) { prev.style.display = ''; prev.disabled = !p; prev.title = p ? ('Previous study: ' + p) : 'No previous study'; }
      if (next) { next.style.display = ''; next.disabled = !n; next.title = n ? ('Next study: ' + n) : 'No next study'; }
    });
  }

  // A "soft hide" (used by the phone bottom bar when you switch to another panel)
  // only hides the sheet; it must keep the study loaded + pinned. onClose checks
  // this so a soft hide does not clear `current` / the graph marker. An explicit
  // close (the sheet's × / dock-menu "Back to inline") runs with it false and
  // forgets the study as before.
  var softHiding = false;

  function el(id) { return document.getElementById(id); }

  function href(name, tab) {
    var h = global._studyHref ? global._studyHref(name) : ('/studies/' + encodeURIComponent(name));
    if (tab) h += (h.indexOf('#') >= 0 ? '' : '#') + tab;
    return h;
  }

  function popoutURL() { return current ? href(current) : ''; }
  function detach(url) {
    if (!url) return;
    if (global._openDetachedWindow) global._openDetachedWindow(url, 1200, 800);
    else global.open(url, '_blank');
  }

  // When this Study window is docked at the BOTTOM (directly below the inline
  // investigation graph), its top resize handle is the single divider between the
  // graph and the study. Dragging it UP grows the study AND collapses the graph to
  // its slim bar once the study fills most of the viewport; dragging it back DOWN
  // reveals the graph again. Hysteresis (66% / 52%) avoids flicker at the boundary.
  var _ctl = null;
  // The investigation graph is now its own dockable VIEW (graph-panel.js), no longer
  // stacked below the Study panel behind a shared divider — so the Study panel no
  // longer coordinates the graph's collapse/expand. Kept as a no-op in case a stale
  // caller remains.
  function _coordinateGraph() { /* no-op: graph is an independent panel now */ }

  function setup() {
    var panel = el(PANEL_ID);
    var layout = document.querySelector('.viv-layout');
    var mainEl = document.querySelector('.viv-main');
    if (!panel || !layout || !mainEl || !global.VivPanelDock || !global.VivSurface) return;
    var head = panel.querySelector('.viv-study-head');

    var h = global.VivSurface.register({
      id: 'study', group: 'study-tools', defaultMode: 'dock', allowedModes: ['page', 'dock', 'window'],
      pageSel: '#page-study', panelSel: '#' + PANEL_ID, launcherSel: '#' + TOGGLE_ID, label: 'Study',
      dockOpts: {
      // Reuse the rail launcher's own icon for the phone bottom bar (single source).
      // A single document with a chart line — one study's detail view.
      ghostIcon: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M8.5 16.5l2.5-2.5 2 2 2.5-3"/></svg>',
      docks: ['left', 'right', 'bottom', 'top'],
      dragHandles: head ? [head] : [],
      resizeHandle: 'viv-study-resize-handle',
      defaultDock: 'right', defaultSize: { side: 520, bottom: 440 },
      // The dock menu's "pop out" opens the study in a detached browser window.
      popout: function () { detach(popoutURL()); },
      // Closing the Study window clears the graph's "open" marker — unless this is
      // a soft hide (phone bar switch-away), which keeps the study pinned/loaded.
      onClose: function () {
        if (softHiding) return;
        current = '';
        reflectEmpty();
        try {
          if (global._wsStudyTabs) global._wsStudyTabs.active = null;
          if (typeof global._wsHighlightActiveDagNode === 'function') global._wsHighlightActiveDagNode(null);
        } catch (e) { /* no graph present — ignore */ }
      },
      },
    });
    ctl = h && h.ctl;
    _ctl = ctl;

    // In dock/window mode VivPanelDock inserts its own slim .vp-titlebar. The study
    // actions (Back / Edit / Shortcuts / Run / Archive) are promoted INTO it so the
    // title bar is the study window's menu bar. In a tab group the engine hides a
    // member's own .vp-titlebar (`.vp-in-tabgroup > .vp-titlebar{display:none}`) in
    // favour of the shared tab strip, so these buttons hide with it — there the
    // study page's own action bar (.study-head-bar, one row under the tab strip
    // inside the iframe) carries them instead, for the FRONT tab only.
    (function relocateStudyActions() {
      var tb = panel.querySelector('.vp-titlebar');
      if (!tb) return;
      var compact = 'margin:0 2px;font:inherit;font-size:11px;line-height:1;'
        + 'padding:3px 9px;border-radius:5px;border:1px solid #cbd5e1;background:#f8fafc;'
        + 'color:#475569;cursor:pointer;white-space:nowrap';
      var pop = tb.querySelector('.vp-tb-pop');
      var close = tb.querySelector('.vp-tb-close');
      var anchor = pop || close || null;
      ['viv-study-back', 'viv-study-prev', 'viv-study-next', 'viv-study-edit', 'viv-study-shortcuts', 'viv-study-run', 'viv-study-archive']
        .forEach(function (id) {
          var b = el(id);
          if (b) { b.style.cssText = compact + ';display:none'; tb.insertBefore(b, anchor); }
        });
    })();

    // Single-panel vs tab-group: the study page needs to know whether its actions
    // live UP in the (visible) dock title bar — then its own in-page bar drops the
    // duplicate buttons and keeps only status — or whether the title bar is hidden
    // (tab group), where its in-page bar is the action row under the tab strip. The
    // signal is `vp-in-tabgroup` on the panel; mirror it onto the same-origin iframe
    // as `dock-titlebar-up`. Re-run whenever the panel is re-docked/tabbed.
    function syncDockActionMode() {
      var up = !panel.classList.contains('vp-in-tabgroup');
      try {
        var f = el('viv-study-frame');
        var doc = f && f.contentDocument;
        if (doc && doc.documentElement) {
          doc.documentElement.classList.toggle('dock-titlebar-up', up);
        }
      } catch (e) { /* cross-frame / not ready — re-runs on frame load */ }
    }
    try {
      new MutationObserver(syncDockActionMode)
        .observe(panel, { attributes: true, attributeFilter: ['class'] });
      var _sf = el('viv-study-frame');
      if (_sf) _sf.addEventListener('load', syncDockActionMode);
    } catch (e) { /* no MutationObserver — best-effort */ }
    syncDockActionMode();

    global.StudyPanel = {
      // Open a study in the panel, retargeting the iframe. When no explicit tab is
      // given, PRESERVE the currently-open study tab (Overview / Visualizations /
      // Model / Simulations / Audit / Conclusions) so clicking a different study in
      // the Studies browser shows the SAME view. The study detail reports its active
      // tab to the parent via postMessage (tracked in window._wsStudyTabs.tab); we
      // re-apply it on the new study's load through the same-origin _setStudyTab.
      open: function (name, tab) {
        if (!name) return;   // ctl may be null in page/window mode — handled below
        var frame = el('viv-study-frame'), nameEl = el('viv-study-name');
        // Preserve the currently-open tab across study switches. Read it straight
        // from the live iframe's active pillar (most reliable), falling back to the
        // last tab the study detail reported via postMessage.
        if (!tab) {
          try {
            var cw = frame && frame.contentWindow;
            var act = cw && cw.document && cw.document.querySelector('.study-pillar.active');
            if (act && act.dataset && act.dataset.kind) tab = act.dataset.kind;
          } catch (e) { /* cross-frame / not ready */ }
          if (!tab) { try { tab = (global._wsStudyTabs && global._wsStudyTabs.tab) || ''; } catch (e) { /* ignore */ } }
        }
        var sameStudy = (current === name);
        current = name;
        if (nameEl) nameEl.textContent = name;
        // Mark this study's node as "open" in the investigation graph — restores the
        // open-marker the old inline-open flow (_wsOpenStudyTab) set. Keep
        // _wsStudyTabs.active in sync so the highlight survives graph re-renders
        // (walkthrough.js re-applies it from .active on every re-render).
        try {
          global._wsStudyTabs = global._wsStudyTabs || {};
          global._wsStudyTabs.active = name;
          if (typeof global._wsHighlightActiveDagNode === 'function') global._wsHighlightActiveDagNode(name);
        } catch (e) { /* no investigation graph present (e.g. snapshot) — ignore */ }
        // The study page's own init reads ?tab=<kind> (study-detail.js _runStudyInit),
        // so carry the tab as a query param — it opens on that tab with no load race.
        var base = href(name);
        var url = tab ? base + (base.indexOf('?') >= 0 ? '&' : '?') + 'tab=' + encodeURIComponent(tab) : base;
        if (frame && !sameStudy) {
          frame.src = url;
        } else if (frame && tab) {
          // Same study already loaded — just switch its tab, no reload.
          try {
            var w = frame.contentWindow;
            if (w && typeof w._setStudyTab === 'function') w._setStudyTab(tab);
          } catch (e) { /* ignore */ }
        }
        // Flip the body from the studies list to the single-study detail (+ Back).
        reflectEmpty();
        if (ctl) {
          // Dock/window placement: open + expand the panel.
          if (!ctl.isOpen()) ctl.open();
          ctl.expand();
        } else {
          // Page placement: open the #page-study surface in the CURRENT
          // perspective's center (keepViews), never a perspective switch.
          try { global.location.hash = '#study'; } catch (e) { /* ignore */ }
          if (typeof global._switchPage === 'function') global._switchPage('study', { keepViews: true });
        }
      },
      // "← Back" from a single study to the studies list, WITHOUT closing the tab
      // (mirrors the investigation detail's Back → investigations list).
      backToList: function () {
        current = '';
        var nameEl = el('viv-study-name'); if (nameEl) nameEl.textContent = 'Study';
        try {
          if (global._wsStudyTabs) global._wsStudyTabs.active = null;
          if (typeof global._wsHighlightActiveDagNode === 'function') global._wsHighlightActiveDagNode(null);
        } catch (e) { /* ignore */ }
        reflectEmpty();
      },
      openTab: function () { detach(popoutURL()); },
      dockMenu: function (anchor) { if (ctl) ctl.openDockMenu(anchor); },
      close: function () { if (ctl) ctl.close(); },
      // Hide the sheet without forgetting the study (phone bar switch-away): the
      // study stays pinned (current() still returns it) so it persists on the bar.
      hideSoft: function () {
        if (!ctl || !ctl.isOpen()) return;
        softHiding = true;
        try { ctl.close(); } finally { softHiding = false; }
      },
      toggle: function () { if (ctl) ctl.toggle(); },
      expand: function () { if (ctl) ctl.expand(); },
      isOpen: function () { return !!(ctl && ctl.isOpen()); },
      current: function () { return current; },
      // Open the previous (dir -1) / next (dir +1) study in the open
      // investigation's order, reusing the embedded-open path.
      navStudy: function (dir) {
        _ensureNavOrder(function () { _openNeighbor(_navNeighbor(dir)); });
      },
      // Refresh the header Archive/Restore button for the open study. Called by
      // walkthrough.js whenever the investigation's archive state changes.
      syncArchiveBtn: function () { syncArchiveBtn(); },
      // Proxy a click into the (same-origin) study iframe's own control by id —
      // lets the title-bar Edit / Shortcuts buttons drive the study page's
      // existing handlers without duplicating their logic.
      proxyClick: function (id) {
        try {
          var f = el('viv-study-frame');
          var w = f && f.contentWindow;
          var b = w && w.document && w.document.getElementById(id);
          if (b) b.click();
        } catch (e) { /* cross-frame / not ready — ignore */ }
      },
      // Archive or restore the open study in the current investigation.
      toggleArchive: function () {
        if (!current || typeof global._invToggleArchive !== 'function') return;
        var btn = el('viv-study-archive');
        if (btn) btn.disabled = true;
        global._invToggleArchive(current).then(function () { syncArchiveBtn(); },
          function () { syncArchiveBtn(); });
      },
    };
    // Used by panel-dock.js initPopout if this page is ever a ?popout=study window.
    global._openStudyPanel = function () { if (ctl) ctl.open(); };

    // Drag-to-restore on the collapsed strip (click already restores via onclick).
    (function bindCollapsedDrag() {
      var btn = panel.querySelector('.viv-study-expand');
      if (!btn || btn._dragWired) return;
      btn._dragWired = true;
      btn.addEventListener('pointerdown', function (ev) {
        if (!ctl || !panel.classList.contains('vp-collapsed')) return;
        var sx = ev.clientX, sy = ev.clientY, moved = false;
        function mv(e) {
          if (!moved && (Math.abs(e.clientX - sx) + Math.abs(e.clientY - sy)) > 5) {
            moved = true; ctl.expand();
          }
        }
        function up() {
          document.removeEventListener('pointermove', mv);
          document.removeEventListener('pointerup', up);
        }
        document.addEventListener('pointermove', mv);
        document.addEventListener('pointerup', up);
      });
    })();

    // Rail "Study" tab toggles the dock panel (like Studies / Chat / Code). In
    // page/window mode ctl is null and viv-surface owns the launcher, so this
    // no-ops there.
    var tog = el(TOGGLE_ID);
    if (tog) tog.addEventListener('click', function (ev) {
      ev.preventDefault();
      if (!ctl) return;                           // page/window mode — viv-surface owns the launcher
      if (ctl.didDrag && ctl.didDrag()) return;   // a drag-to-dock isn't a toggle
      ctl.toggle();
      reflectEmpty();                             // render the studies list when opened empty
    });

    // Keep #viv-study-body wherever the active surface is (dock panel vs #page-study
    // center page) — not only for static 'page' placement, but whenever Study is
    // shown as a center TAB, so it renders in a shared strip instead of going blank.
    // Driven by the one-shot viv:page-switch event (dispatched by _switchPage), NOT a
    // MutationObserver on the class — observing + re-adding the `page` class that
    // viv-surface's neutralizePage strips ping-pongs into an infinite mutation loop.
    if (typeof global.addEventListener === 'function') {
      global.addEventListener('viv:page-switch', function () { syncStudyBody(); });
    }
    syncStudyBody();

    // Render the landing studies list now, so the Study tab shows it immediately
    // (both the dock panel and the #page-study page share this same body).
    reflectEmpty();

    // Start closed (empty): the panel opens on the first study-open, not on load.
    if (ctl && ctl.isOpen()) ctl.close();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup);
  else setup();
})(window);
