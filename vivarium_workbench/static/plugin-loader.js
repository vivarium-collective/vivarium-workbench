// plugin-loader.js — the one generic frontend seam for workbench plugins.
//
// Fetches /api/plugins/manifest (enabled plugins only), injects each plugin's CSS and
// JS from its namespaced /plugins/<name>/ mount, and registers each declared panel as
// a dockable VivPanelDock panel with a left-rail launcher. A panel's body is rendered
// by the global the plugin's bundle defines (spec.entry), looked up lazily so script
// load order does not matter. No plugins → no-op. See docs/plugins.md.
(function (global) {
  'use strict';

  function injectCss(href) {
    var l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = href;
    (document.head || document.documentElement).appendChild(l);
    return l;
  }

  function injectJs(src) {
    return new Promise(function (resolve) {
      var s = document.createElement('script');
      s.src = src;
      s.async = false;
      s.onload = s.onerror = function () { resolve(); };
      (document.head || document.documentElement).appendChild(s);
    });
  }

  // The context a plugin's panel entry is called with — the one clean surface a
  // plugin renders through, so it never hardcodes its own namespace:
  //   el       the panel body element to render into
  //   name     the plugin name
  //   base     static asset base  ("/plugins/<name>/")
  //   apiBase  API base           ("/api/plugins/<name>")
  //   api(path, opts) -> Promise<json>  fetch under apiBase
  //   context  snapshot {run, study, investigation} (VivContext) at panel open
  //   onContextChange(cb) -> unsubscribe; cb(context) on change
  //   (api() auto-appends the current context as ?study=&run=&investigation=)
  //   host     stable host hooks, so a panel never reaches for window globals:
  //     host.dock              the shared VivPanelDock engine
  //     host.refreshViews(slug) ask the workbench to refresh its views after the
  //                            plugin changed workspace data (no-op if unavailable)
  function ctxSnapshot() {
    try { return global.VivContext ? global.VivContext.get() : {}; } catch (e) { return {}; }
  }

  // Current context as query params (only keys with values), appended to plugin API
  // calls so the backend's scoped accessor sees study/run/investigation.
  function ctxQuery(path) {
    var c = ctxSnapshot();
    var parts = ['study', 'run', 'investigation'].filter(function (k) { return c[k]; })
      .map(function (k) { return k + '=' + encodeURIComponent(c[k]); });
    if (!parts.length) return '';
    return (String(path).indexOf('?') >= 0 ? '&' : '?') + parts.join('&');
  }

  // Published bundle (no live server): plugin endpoints resolve to baked snapshot JSON.
  function ds() { return global.DataSource || (typeof DataSource !== 'undefined' ? DataSource : null); }
  function offline() { var d = ds(); return !!(d && d.isOffline && d.isOffline()); }
  function pUrl(u) { var d = ds(); return (d && d.pluginApiUrl) ? d.pluginApiUrl(u) : u; }

  function panelContext(name, el) {
    var apiBase = '/api/plugins/' + name;
    var off = offline();
    return {
      el: el, name: name, base: pUrl('/plugins/' + name + '/'), apiBase: apiBase, offline: off,
      context: ctxSnapshot(),
      onContextChange: function (cb) {
        return global.VivContext && global.VivContext.onChange ? global.VivContext.onChange(cb) : function () {};
      },
      api: function (path, opts) {
        if (off) {
          // live-only actions (launch / registry:run) degrade view-only in a bundle
          var m = String((opts && opts.method) || 'GET').toUpperCase();
          if (m !== 'GET') return Promise.reject(new Error('offline: ' + path + ' needs a live workbench'));
          return fetch(pUrl(apiBase + path)).then(function (r) {
            if (!r.ok) throw new Error('plugin api ' + path + ' -> ' + r.status);
            return r.json();
          });
        }
        return fetch(apiBase + path + ctxQuery(path), opts).then(function (r) {
          if (!r.ok) throw new Error('plugin api ' + path + ' -> ' + r.status);
          return r.json();
        });
      },
      host: {
        dock: global.VivPanelDock,
        refreshViews: function (slug) {
          if (typeof global._vivRefreshDiscoveryViews === 'function') {
            try { global._vivRefreshDiscoveryViews(slug); } catch (e) { /* host refresh is best-effort */ }
          }
        },
      },
    };
  }

  function renderInto(ctx, entryName) {
    var fn = global[entryName];
    if (typeof fn === 'function') {
      try { fn(ctx); } catch (e) { /* a plugin panel's render must not break the page */ }
    }
  }

  // Lucide-style rail icons (viewBox 0 0 24 24), matching core's rail links. A plugin
  // dev may name any of these in its manifest; see iconMarkup for the other easy forms.
  var ICONS = {
    graph: '<circle cx="5" cy="6" r="2.4"/><circle cx="19" cy="6" r="2.4"/><circle cx="12" cy="18" r="2.4"/><path d="M7 7.2l3.6 8.6M17 7.2l-3.6 8.6"/>',
    doc: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    board: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M9 21V9"/>',
    database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
    chart: '<path d="M3 3v18h18"/><rect x="7" y="10" width="3" height="7"/><rect x="12" y="6" width="3" height="11"/><rect x="17" y="13" width="3" height="4"/>',
    flask: '<path d="M9 2h6M10 2v6l-5 10a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-10V2"/><path d="M7 15h10"/>',
    box: '<path d="M21 8V16a2 2 0 0 1-1 1.73l-7 4a2 2 0 0 1-2 0l-7-4A2 2 0 0 1 3 16V8a2 2 0 0 1 1-1.73l7-4a2 2 0 0 1 2 0l7 4A2 2 0 0 1 21 8Z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>',
    window: '<rect width="18" height="16" x="3" y="4" rx="2"/><path d="M3 9h18"/>',
    page: '<rect width="16" height="18" x="4" y="3" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
    play: '<path d="M6 4l14 8-14 8V4Z"/>',
    link: '<path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/>',
    // Contributed-viewer icons: each viewer may name one of these so its rail row
    // reads as itself (see makeViewerRow). Lucide-style, viewBox 0 0 24 24.
    body: '<circle cx="12" cy="4.5" r="1.6"/><path d="m8 21 4-8 4 8"/><path d="m5 8 7 2.2L19 8"/><path d="M12 10.2V14"/>',       // human figure (anatomy atlas)
    network: '<rect x="9" y="2" width="6" height="6" rx="1"/><rect x="2.5" y="16" width="6" height="6" rx="1"/><rect x="15.5" y="16" width="6" height="6" rx="1"/><path d="M12 8v4m0 0H5.5v4m6.5-4h6.5v4"/>', // hub + linked nodes
    molecule: '<circle cx="7" cy="12" r="3"/><circle cx="17" cy="12" r="3"/><path d="M10 10.5h4M10 13.5h4"/>',                    // two atoms, double bond
    pathway: '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="19" cy="9" r="2"/><path d="M6 8v8M6 12h7a4 4 0 0 0 4-4V9"/>', // branching reaction path
    cell: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.2"/><circle cx="7.3" cy="8" r="1"/><circle cx="16.4" cy="15.2" r="1"/>', // membrane + nucleus + organelles
    library: '<path d="M4 4v16M8 6v14M12 4v16"/><path d="m15.5 6.5 3.4 13.6 2.9-.8-3.4-13.6z"/>',                               // shelved book spines
    notebook: '<path d="M2 7h3M2 11h3M2 15h3M2 19h3"/><rect width="15" height="18" x="5" y="3" rx="2"/><path d="M15 3v18"/>',   // ring-bound notebook
  };

  function iconSvg(name) {
    var inner = ICONS[name] || '<circle cx="12" cy="12" r="9"/>';
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor"'
      + ' stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" class="viv-rail-link-svg">'
      + inner + '</svg>';
  }

  function escAttr(s) {
    return String(s).replace(/[&"'<>]/g, function (c) {
      return { '&': '&amp;', '"': '&quot;', "'": '&#39;', '<': '&lt;', '>': '&gt;' }[c];
    });
  }

  // Resolve a plugin-declared `icon` to rail-icon markup. A plugin dev may set `icon`
  // (in its ui-manifest panel) to whichever form is easiest:
  //   • a built-in name          "board" | "graph" | "chart" | "flask" | "window" | …
  //   • an emoji / short glyph   "🧩" | "P"            (rendered as text)
  //   • an asset in its own dir  "icons/parsimony.svg" (resolved against baseUrl) — or
  //     a root-absolute / remote URL "https://…/i.png"  (rendered as <img>)
  //   • an inline SVG string     "<svg …>…</svg>"       (used verbatim)
  // baseUrl is the plugin's static base ("/plugins/<name>/") for a relative asset path.
  // Never throws and never returns empty — an unknown/missing icon falls back to a dot.
  function iconMarkup(icon, baseUrl) {
    var s = (typeof icon === 'string' ? icon : '').trim();
    if (!s) return iconSvg('');
    if (/^<svg[\s>]/i.test(s)) return s;                                      // inline SVG
    var isUrl = /^https?:\/\//i.test(s) || s.charAt(0) === '/';
    if (isUrl || /\.(svg|png|webp|jpe?g|gif|ico)(\?.*)?$/i.test(s)) {         // asset path / URL
      var abs = isUrl ? s : ((baseUrl || '') + s.replace(/^\.?\//, ''));
      return '<img class="viv-rail-link-img" src="' + escAttr(abs) + '" alt="" aria-hidden="true" />';
    }
    if (Object.prototype.hasOwnProperty.call(ICONS, s)) return iconSvg(s);    // built-in name
    var len = (typeof Array.from === 'function') ? Array.from(s).length : s.length;
    if (len <= 3) return '<span class="viv-rail-link-glyph" aria-hidden="true">' + escAttr(s) + '</span>';
    return iconSvg(s);                                                        // unknown name → default
  }

  // The EXTENSIONS (PLUGINS) rail group — one ROW per plugin (not per panel). The
  // row carries a status dot + the plugin's panel launchers nested inside, so the
  // rail shows plugins as a first-class list: "<plugin> ● [panels]". The group
  // container (#viv-rail-extensions) is in the template (Task 1); it ships
  // data-empty, which we clear once the first row lands.
  function extensionsGroup() {
    return document.getElementById('viv-rail-extensions')
      || document.querySelector('[data-rail-group="extensions"]');
  }

  // Find-or-create the row for one plugin and return its launchers container. We
  // scan the group's own children (not getElementById) so a second panel of the
  // same plugin reuses the existing row instead of making a duplicate.
  function pluginRow(plugin) {
    var grp = extensionsGroup();
    if (!grp || !grp.appendChild) return null;
    if (grp.removeAttribute) grp.removeAttribute('data-empty');   // it has a row now
    var name = (plugin && plugin.name) || 'plugin';
    var kids = grp.children || [];
    for (var i = 0; i < kids.length; i++) {
      if (kids[i].dataset && kids[i].dataset.plugin === name) return kids[i]._panels || kids[i];
    }
    var row = document.createElement('div');
    row.className = 'viv-plugin-row';
    row.dataset.plugin = name;
    var status = document.createElement('span');
    status.className = 'viv-plugin-status';
    // Only ENABLED plugins reach the client (the manifest serves enabled ones),
    // so a present row is an active plugin — the dot states that.
    if (status.setAttribute) status.setAttribute('title', name + ' — active');
    var nameEl = document.createElement('span');
    nameEl.className = 'viv-plugin-row-name';
    nameEl.textContent = (plugin && plugin.label) || name;     // plugin text → textContent
    var panels = document.createElement('div');
    panels.className = 'viv-plugin-row-panels';
    row.appendChild(status);
    row.appendChild(nameEl);
    row.appendChild(panels);
    row._panels = panels;
    grp.appendChild(row);
    return panels;
  }

  function makeLauncher(plugin, spec) {
    var group = pluginRow(plugin);
    if (!group) return null;
    var a = document.createElement('a');
    a.href = '#';
    a.className = 'viv-rail-link';
    a.setAttribute('role', 'button');
    a.setAttribute('aria-pressed', 'false');
    a.title = spec.title;
    a.dataset.pluginPanel = spec.id;
    var icon = document.createElement('span');
    icon.className = 'viv-rail-link-icon';
    icon.innerHTML = iconMarkup(spec.icon, pUrl('/plugins/' + plugin.name + '/'));  // name | glyph | asset | inline svg
    var label = document.createElement('span');
    label.className = 'viv-rail-link-label';
    label.textContent = spec.title || '';       // plugin-supplied text → textContent
    a.appendChild(icon);
    a.appendChild(label);
    group.appendChild(a);
    return a;
  }

  // opts (optional): { launcher } an already-built rail launcher to use instead of the
  // nested pluginRow one (the viewer_rows flat rows pass theirs); { render } a function
  // (ctx)->void to paint the body instead of a named global entry (spec.entry).
  function makePanel(plugin, spec, opts) {
    opts = opts || {};
    var dock = global.VivPanelDock;
    if (!dock || typeof dock.make !== 'function' || !global.VivSurface) return null;
    var layout = document.querySelector('.viv-layout');

    var panel = document.createElement('div');
    panel.className = 'vp-panel viv-plugin-panel';
    panel.id = 'plugin-panel-' + spec.id;
    var bodyEl = document.createElement('div');
    bodyEl.className = 'viv-plugin-panel-body';
    panel.appendChild(bodyEl);
    // The edge grip core panels have (Studies, Chat, Code): drag the side wider or
    // narrower against the main area; the dock engine persists the width per side.
    var grip = document.createElement('div');
    grip.className = 'vp-resize';
    grip.setAttribute('role', 'separator');
    grip.setAttribute('aria-label', 'Resize ' + (spec.title || 'plugin') + ' panel');
    grip.setAttribute('title', 'Drag to resize · double-click to widen');
    grip.tabIndex = 0;
    panel.appendChild(grip);
    if (layout && layout.appendChild) layout.appendChild(panel);

    var ctx = panelContext(plugin.name, bodyEl);
    var render = (typeof opts.render === 'function')
      ? function () { opts.render(ctx); }
      : function () { renderInto(ctx, spec.entry); };
    var launcher = opts.launcher || makeLauncher(plugin, spec);
    // viv-surface resolves the launcher by selector; make sure a caller-supplied one has it.
    if (launcher && launcher.dataset) launcher.dataset.pluginPanel = spec.id;
    var ctl = null;
    if (launcher && launcher.addEventListener) {
      launcher.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        if (ctl && ctl.toggle) ctl.toggle();      // the dock keeps the launcher's active state
      });
    }

    // Placement goes through the shared surface renderer (dockOpts present => viv-surface
    // does not bind its own launcher toggle; the click handler above is the only one).
    var h = global.VivSurface.register({
      id: spec.id, group: 'extensions', defaultMode: 'dock', allowedModes: ['dock'],
      el: panel, launcherSel: '[data-plugin-panel="' + spec.id + '"]', label: spec.title,
      dockOpts: {
        docks: ['left', 'right', 'bottom', 'top'],
        defaultDock: spec.side || 'left',
        resizeHandle: grip,
        // Pop out into its own window, exactly like core panels; the dock engine
        // renders the ↗ control when this is supplied.
        popout: function () { if (typeof dock.popout === 'function') dock.popout(spec.id); },
        onOpen: render,
      },
    });
    ctl = (h && h.ctl) || null;
    render();

    // If THIS window IS the popped-out window for this panel (?popout=<spec.id>),
    // open it full-window. The engine's initPopout() already added body.viv-popout
    // + .viv-popout-<spec.id> for any kind, but its opener loop only knows the core
    // kinds, so a plugin opens itself here. The CSS keys the full-window layout off
    // .viv-plugin-panel.vp-popped.
    try {
      var popKind = new URLSearchParams(window.location.search || '').get('popout');
      if (popKind && popKind === spec.id) {
        panel.classList.add('vp-popped');
        if (ctl && ctl.open) ctl.open();
      }
    } catch (e) { /* not a popout context */ }
    return ctl;
  }

  // mode: "window" — the rail item opens a URL in a new browser tab instead of
  // rendering in-app. The URL comes from a plugin API route (spec.route), called with
  // the current context so it can be per-run/study (e.g. a v2ecoli parsimony viewer);
  // a static spec.url is the fallback when no route is declared. No panel, no dock.
  function makeWindowLauncher(plugin, spec) {
    var a = makeLauncher(plugin, spec);
    if (!a) return null;
    a.classList.add('viv-plugin-window-link');
    if (a.setAttribute) a.setAttribute('title', (spec.title || '') + ' — opens in a new tab');
    if (!global.VivSurface) return a;
    global.VivSurface.register({
      id: spec.id, group: 'extensions', defaultMode: 'window', allowedModes: ['window'],
      launcherSel: '[data-plugin-panel="' + spec.id + '"]', label: spec.title,
      popout: function () {
        function openUrl(u) { if (u && global.open) global.open(u, '_blank', 'noopener'); }
        if (spec.route) {
          var ctx = panelContext(plugin.name, null);        // for ctx.api (context-aware)
          ctx.api(spec.route).then(function (d) { openUrl(d && (d.url || d.href)); })
            .catch(function () { /* best-effort: a failed lookup just opens nothing */ });
        } else {
          openUrl(spec.url);
        }
      },
    });
    return a;
  }

  // mode: "page" — the plugin owns the MAIN content area (like the core Search /
  // Investigate pages), not a side dock. We add a real .page section to #viv-content
  // and a .menu-link launcher so the existing hash router shows/hides it; the plugin's
  // entry renders into the page body (re-rendering on context change).
  function makePageView(plugin, spec) {
    var content = document.getElementById('viv-content') || document.querySelector('.viv-content');
    if (!content || !content.appendChild) return null;
    var pageId = 'plugin-' + spec.id;

    // The id (page-<pageId>), data-page, #viv-content append, __vivPluginPages entry and the
    // launcher's menu-link/hash-nav wiring are all done by VivSurface's page placement.
    var section = document.createElement('section');
    section.className = 'page viv-plugin-page';
    var body = document.createElement('div');
    body.className = 'page-fill viv-plugin-page-body';
    section.appendChild(body);

    makeLauncher(plugin, spec);
    if (global.VivSurface) {
      global.VivSurface.register({
        id: pageId, group: 'extensions', defaultMode: 'page', allowedModes: ['page'],
        el: section, launcherSel: '[data-plugin-panel="' + spec.id + '"]', label: spec.title,
      });
    }

    var ctx = panelContext(plugin.name, body);
    renderInto(ctx, spec.entry);
    if (ctx.onContextChange) ctx.onContextChange(function () { renderInto(ctx, spec.entry); });
    return section;
  }

  // A FLAT rail row: a single .viv-rail-link appended straight into the EXTENSIONS group,
  // not nested under a plugin umbrella row (no status dot, no plugin-name header). Used by
  // the viewer_rows surface so each workspace viewer reads as its own first-class entry.
  function makeFlatLauncher(plugin, spec) {
    var grp = extensionsGroup();
    if (!grp || !grp.appendChild) return null;
    if (grp.removeAttribute) grp.removeAttribute('data-empty');
    var row = document.createElement('div');
    row.className = 'viv-plugin-row viv-plugin-row-flat';
    row.dataset.plugin = plugin.name;
    var a = document.createElement('a');
    a.href = '#';
    a.className = 'viv-rail-link';
    a.setAttribute('role', 'button');
    a.setAttribute('aria-pressed', 'false');
    a.title = spec.title || '';
    a.dataset.pluginPanel = spec.id;
    var icon = document.createElement('span');
    icon.className = 'viv-rail-link-icon';
    icon.innerHTML = iconMarkup(spec.icon, pUrl('/plugins/' + plugin.name + '/'));
    var label = document.createElement('span');
    label.className = 'viv-rail-link-label';
    label.textContent = spec.title || '';     // viewer-supplied text → textContent
    a.appendChild(icon);
    a.appendChild(label);
    row.appendChild(a);
    grp.appendChild(row);
    return a;
  }

  // Open a contributed-viewer URL in a dock panel (an iframe filling the body). One panel per
  // viewer, created lazily and reused: re-picking a run just swaps the iframe src and reopens.
  var _viewerPanels = {};   // viewer.id -> { ctl, frame }

  function popOutViewer(viewer, frame) {
    var url = '';
    try { url = frame.contentWindow && frame.contentWindow.location && frame.contentWindow.location.href; }
    catch (e) { url = ''; }                       // cross-origin frame: its address isn't readable
    if (!url || url === 'about:blank') url = frame.src || '';
    if (url && global.open) {
      global.open(url, 'viv-popout-viewer-' + viewer.id,
        'width=1200,height=860,menubar=no,toolbar=no,location=yes,resizable=yes,scrollbars=yes');
    }
  }
  function openViewerInPanel(plugin, viewer, url, railLink) {
    var dock = global.VivPanelDock;
    if (!dock || typeof dock.make !== 'function' || !url) return;
    var rec = _viewerPanels[viewer.id];
    if (!rec) {
      var layout = document.querySelector('.viv-layout');
      var mainEl = document.querySelector('.viv-main');
      var panel = document.createElement('div');
      panel.className = 'vp-panel viv-plugin-panel viv-viewer-panel';
      panel.id = 'viewer-panel-' + viewer.id;
      var body = document.createElement('div');
      body.className = 'viv-plugin-panel-body viv-viewer-panel-body';
      var frame = document.createElement('iframe');
      frame.className = 'viv-vb-embed-frame';
      frame.setAttribute('title', viewer.title || viewer.id || 'viewer');
      body.appendChild(frame);
      panel.appendChild(body);
      var grip = document.createElement('div');
      grip.className = 'vp-resize';
      grip.setAttribute('role', 'separator');
      grip.tabIndex = 0;
      panel.appendChild(grip);
      if (layout && layout.appendChild) layout.appendChild(panel);
      var ctl = dock.make({
        panel: panel, layout: layout, mainEl: mainEl,
        key: 'viewer-' + viewer.id, label: viewer.title || viewer.id,
        launcher: railLink, resizeHandle: grip,
        docks: ['left', 'right', 'bottom', 'top'], defaultDock: 'left',
        // A viewer panel is a frame on whatever url its picker resolved; ?popout=viewer-<id>
        // can't rebuild it in a new window (it opened empty). Pop out the page itself: the
        // frame's current address (same-origin when hosted under the workbench, so the page
        // the user navigated to), else the url it was opened on.
        popout: function () { popOutViewer(viewer, frame); },
      });
      rec = _viewerPanels[viewer.id] = { ctl: ctl, frame: frame };
    }
    if (rec.frame.src !== url) rec.frame.src = url;
    if (rec.ctl && rec.ctl.open) rec.ctl.open();
  }

  // The same panel, for callers outside the rail (a run row's tool chip in the Simulations DB and a study's runs
  // table): keyed by the viewer's id, so a chip and the viewer's rail entry share one panel, and opening another run
  // re-points it. The rail entry, when the viewer has one, is the panel's launcher (it shows the panel open).
  global.VivViewerPanel = {
    available: function () { return !!(global.VivPanelDock && typeof global.VivPanelDock.make === 'function'); },
    open: function (viewer, url) {
      if (!viewer || !viewer.id || !url || !global.VivViewerPanel.available()) return false;
      var rail = null;
      try { rail = document.querySelector('[data-plugin-panel="viewer-' + String(viewer.id).replace(/["\\]/g, '') + '"]'); } catch (e) { rail = null; }
      openViewerInPanel(null, viewer, url, rail);
      return !!_viewerPanels[viewer.id];
    },
  };

  function openViewerInTab(url) {
    if (url && global.open) global.open(url, '_blank', 'noopener');
  }

  // Open a tab NOW, while the click still allows it, and point it at the viewer once its url
  // is known. A launch can take seconds (it may start the viewer's own server first); a
  // window.open made after that is no longer tied to the click and the browser's pop-up
  // blocker silently drops it, so the first click did nothing and only a second one opened.
  // Returns {go(url), cancel()}; with no tab (opener blocked, tests) go() falls back to
  // openViewerInTab.
  function pendingTab(label) {
    var w = null;
    try { w = global.open ? global.open('', '_blank') : null; } catch (e) { w = null; }
    if (w && w.document) {
      try {
        w.document.title = label;
        if (w.document.body) {
          w.document.body.style.cssText = 'font:14px -apple-system,system-ui,sans-serif;padding:28px;color:#555';
          w.document.body.textContent = label;
        }
      } catch (e) { /* a placeholder only */ }
    }
    function absolute(url) {
      try { return new URL(url, global.location && global.location.href).href; } catch (e) { return url; }
    }
    return {
      go: function (url) {
        if (w && !w.closed) {
          try { w.opener = null; } catch (e) { /* ignore */ }
          w.location.href = absolute(url);
        } else {
          openViewerInTab(url);
        }
      },
      cancel: function () { if (w && !w.closed) { try { w.close(); } catch (e) { /* ignore */ } } },
    };
  }

  // A small popover anchored to the viewer's rail link: a searchable list of runs plus
  // "Open in panel" / "Open in new tab". Selecting a run + a mode resolves the viewer's URL
  // (bundle +?file=<pack> for a 3D viewer, /launch for a launcher) and opens it there.
  var _openPicker = null;   // close any previously-open popover
  function openViewerPicker(plugin, viewer, anchorEl) {
    if (_openPicker) { try { _openPicker(); } catch (e) { /* ignore */ } _openPicker = null; }
    var ctx = panelContext(plugin.name, null);
    var vb = global.ViewersBridge || {};

    var pop = document.createElement('div');
    pop.className = 'viv-viewer-picker';
    pop.setAttribute('role', 'dialog');
    var head = document.createElement('div');
    head.className = 'viv-viewer-picker-head';
    head.textContent = viewer.title || viewer.id || 'Viewer';
    pop.appendChild(head);

    var search = document.createElement('input');
    search.type = 'search';
    search.className = 'viv-viewer-picker-search';
    search.placeholder = 'Search runs…';
    pop.appendChild(search);

    var listEl = document.createElement('div');
    listEl.className = 'viv-viewer-picker-list';
    pop.appendChild(listEl);

    var errEl = document.createElement('div');
    errEl.className = 'viv-viewer-picker-error';
    errEl.style.display = 'none';
    pop.appendChild(errEl);

    var foot = document.createElement('div');
    foot.className = 'viv-viewer-picker-foot';
    var panelBtn = document.createElement('button');
    panelBtn.className = 'viv-viewer-picker-btn';
    panelBtn.textContent = 'Open in panel';
    var tabBtn = document.createElement('button');
    tabBtn.className = 'viv-viewer-picker-btn';
    tabBtn.textContent = 'Open in new tab';
    foot.appendChild(panelBtn);
    foot.appendChild(tabBtn);
    pop.appendChild(foot);

    // Position next to the rail link, clamped inside the viewport so the footer buttons are
    // always reachable (the rail sits low, and the run list can be long). Re-run after the
    // async run list loads, since the popover's height changes then.
    document.body.appendChild(pop);
    function position() {
      try {
        var r = anchorEl.getBoundingClientRect();
        var vw = global.innerWidth || document.documentElement.clientWidth || 1024;
        var vh = global.innerHeight || document.documentElement.clientHeight || 768;
        var pr = pop.getBoundingClientRect();
        var pw = pr.width || 320, ph = pr.height || 300, gap = 8;
        // Prefer to the right of the icon; flip to the left if it would overflow.
        var left = r.right + gap;
        if (left + pw > vw - gap) left = Math.max(gap, r.left - gap - pw);
        // Align the top to the icon, then clamp so the whole popover fits vertically.
        var top = Math.max(gap, Math.min(r.top, vh - ph - gap));
        pop.style.left = Math.round(left) + 'px';
        pop.style.top = Math.round(top) + 'px';
      } catch (e) { /* unpositioned is fine in stubbed/edge cases */ }
    }
    position();

    function close() {
      if (pop.parentNode) pop.parentNode.removeChild(pop);
      document.removeEventListener('mousedown', onDoc, true);
      document.removeEventListener('keydown', onKey, true);
      _openPicker = null;
    }
    function onDoc(ev) { if (!pop.contains(ev.target) && ev.target !== anchorEl) close(); }
    function onKey(ev) { if (ev.key === 'Escape') close(); }
    document.addEventListener('mousedown', onDoc, true);
    document.addEventListener('keydown', onKey, true);
    _openPicker = close;

    var selected = null;   // chosen run item, or null = default/empty
    var allRuns = [];
    // Bundle viewers (e.g. the 3D pack viewer) render nothing without a pack, so
    // they omit the "(default — no run)" option and preselect the first run.
    // Launchers keep it — opening the tool with no run preselected is valid.
    var isBundle = !!(vb.hasBundle && vb.hasBundle(viewer));
    function paint(filter) {
      listEl.innerHTML = '';
      var q = (filter || '').toLowerCase();
      var filtered = allRuns.filter(function (rn) {
        return !q || (rn.label + ' ' + rn.detail).toLowerCase().indexOf(q) >= 0;
      });
      // "default / empty" option first for launchers; omitted for bundle viewers.
      var items = (isBundle ? [] : [{ key: '__default__', label: '(default — no run)', detail: '', _default: true }])
        .concat(filtered);
      items.forEach(function (rn) {
        var it = document.createElement('div');
        it.className = 'viv-viewer-picker-item';
        if ((selected && selected.key === rn.key) || (!selected && rn._default)) it.classList.add('selected');
        var lab = document.createElement('div');
        lab.className = 'viv-viewer-picker-item-label';
        lab.textContent = rn.label;
        it.appendChild(lab);
        if (rn.detail) {
          var det = document.createElement('div');
          det.className = 'viv-viewer-picker-item-detail';
          det.textContent = rn.detail;
          it.appendChild(det);
        }
        it.addEventListener('click', function () {
          selected = rn._default ? null : rn;
          paint(search.value);
        });
        listEl.appendChild(it);
      });
      if (!allRuns.length) {
        var none = document.createElement('div');
        none.className = 'viv-viewer-picker-empty';
        none.textContent = 'No saved runs here — opens the viewer empty.';
        listEl.appendChild(none);
      }
    }
    paint('');
    search.addEventListener('input', function () { paint(search.value); });

    if (vb.listRuns) {
      vb.listRuns(ctx, viewer).then(function (runs) {
        allRuns = runs || [];
        if (isBundle && !selected && allRuns.length) selected = allRuns[0];
        paint(search.value); position();
      })
        .catch(function () { allRuns = []; paint(search.value); position(); });
    }

    function showError(msg) {
      errEl.textContent = msg || 'Could not open this viewer.';
      errEl.style.display = '';
      try { position(); } catch (e) { /* ignore */ }
    }
    function go(mode) {
      errEl.style.display = 'none';
      var tab = mode === 'tab' ? pendingTab('Opening ' + (viewer.title || viewer.id || 'viewer') + '…') : null;
      var resolve = vb.resolveUrl ? vb.resolveUrl(ctx, viewer, selected) : Promise.resolve({ url: null });
      resolve.then(function (res) {
        var url = res && res.url;
        if (url) {
          if (tab) tab.go(url);
          else openViewerInPanel(plugin, viewer, url, anchorEl);
          close();
        } else {
          if (tab) tab.cancel();
          showError(res && res.error);   // keep the popover open so the reason is visible
        }
      }).catch(function () { if (tab) tab.cancel(); showError('Could not open this viewer.'); });
    }
    panelBtn.addEventListener('click', function (e) { if (e && e.preventDefault) e.preventDefault(); go('panel'); });
    tabBtn.addEventListener('click', function (e) { if (e && e.preventDefault) e.preventDefault(); go('tab'); });
    return pop;
  }

  // One flat rail row for one contributed viewer. Clicking opens a run picker (search + run
  // list + "Open in panel" / "Open in new tab"), which resolves the viewer's URL and opens it
  // in a dock-panel iframe or a new browser tab. Uses the plugin's bridge.js helpers.
  function makeViewerRow(plugin, viewer) {
    var vb = global.ViewersBridge || {};
    var embed = !!(vb.isEmbed && vb.isEmbed(viewer.kind));
    var spec = {
      id: 'viewer-' + (viewer.id || ''),
      title: viewer.title || viewer.id || 'Viewer',
      // Honor a viewer-declared icon (built-in name | emoji | asset path | inline
      // svg); fall back to the generic per-kind glyph (embed -> box, launcher ->
      // window) when the contributor names none.
      icon: viewer.icon || (embed ? 'box' : 'window'),
      side: 'left',
    };
    var a = makeFlatLauncher(plugin, spec);
    if (!a) return null;
    a.addEventListener('click', function (e) {
      if (e && e.preventDefault) e.preventDefault();
      try { openViewerPicker(plugin, viewer, a); } catch (x) { /* picker must not break the page */ }
    });
    return a;
  }

  // viewer_rows surface: fetch the plugin's /viewers and render one flat row per viewer.
  // Fail-soft — no viewers (or an unreachable worker) simply yields no rows.
  function makeViewerRows(plugin) {
    var ctx = panelContext(plugin.name, null);
    return ctx.api('/viewers').then(function (viewers) {
      (viewers || []).forEach(function (v) {
        try { makeViewerRow(plugin, v); } catch (e) { /* one viewer must not break the rest */ }
      });
    }).catch(function () { /* no viewers → no rows */ });
  }

  // Load one plugin's assets + panels. Each panel is isolated so one bad panel does
  // not stop the plugin's others; the caller isolates one plugin from the next. A
  // panel's "mode" picks its surface: "dock" (default, a VivPanelDock inset panel),
  // "page" (owns the main content area), or "window" (opens a URL in a new tab). A plugin
  // with "viewer_rows" renders one flat row per /viewers entry instead of static panels.
  function loadOne(p) {
    (p.css || []).forEach(function (href) { try { injectCss(href); } catch (e) { /* skip */ } });
    // sequential so a plugin's window[entry] globals exist before its panels render
    return (p.js || []).reduce(function (c, src) {
      return c.then(function () { return injectJs(src); });
    }, Promise.resolve()).then(function () {
      if (p.viewer_rows) { return makeViewerRows(p); }   // content-driven flat rows
      (p.panels || []).forEach(function (spec) {
        try {
          var mode = (spec && spec.mode) || 'dock';
          if (mode === 'window') makeWindowLauncher(p, spec);
          else if (mode === 'page') makePageView(p, spec);
          else makePanel(p, spec);
        } catch (e) { /* one panel must not break the rest */ }
      });
    });
  }

  // Snapshot manifest asset paths are root-absolute ("/plugins/<n>/x"); prefix the bundle base.
  function rebase(m) {
    if (!Array.isArray(m)) return m;
    return m.map(function (p) {
      return Object.assign({}, p, {
        css: (p.css || []).map(pUrl), js: (p.js || []).map(pUrl),
      });
    });
  }

  function loadPlugins() {
    if (typeof fetch !== 'function') return Promise.resolve();
    var live = offline() ? Promise.reject(new Error('offline')) : fetch('/api/plugins/manifest');
    return live
      .then(function (res) { if (!(res && res.ok)) throw new Error('manifest'); return res; })
      .catch(function () {
        // live manifest unreachable (published bundle) -> the baked snapshot manifest
        var snap = pUrl('/api/plugins/manifest');
        if (snap === '/api/plugins/manifest') throw new Error('no snapshot'); // live mode: nothing to fall back to
        return fetch(snap).then(function (r) {
          if (!(r && r.ok)) throw new Error('no snapshot manifest');
          return r;
        });
      })
      .then(function (res) { return res.json(); })
      .then(function (m) { return offline() ? rebase(m) : m; })
      .then(function (manifest) {
        if (!Array.isArray(manifest)) return;
        // Sequential + per-plugin isolation: one plugin failing never aborts the others.
        return manifest.reduce(function (chain, p) {
          return chain
            .then(function () { return loadOne(p); })
            .catch(function () { /* isolate this plugin's failure from the next */ });
        }, Promise.resolve());
      })
      .then(function () {
        // Rows now exist: let rail-customize recompute the EXTENSIONS overflow and
        // re-apply this workspace's show/hide/order over the freshly-added rows.
        try {
          if (global.VivRailCustomize && global.VivRailCustomize.refresh) global.VivRailCustomize.refresh();
        } catch (e) { /* customize is optional */ }
      })
      .catch(function () { /* manifest unreachable (e.g. static bundle) → no-op */ });
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { loadPlugins: loadPlugins, panelContext: panelContext, iconMarkup: iconMarkup };
  }
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', loadPlugins);
    } else {
      loadPlugins();
    }
  }
})(typeof window !== 'undefined' ? window : globalThis);
