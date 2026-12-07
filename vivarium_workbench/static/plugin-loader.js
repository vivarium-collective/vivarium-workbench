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

  // Lucide-style rail icons (viewBox 0 0 24 24), matching core's rail links.
  var ICONS = {
    graph: '<circle cx="5" cy="6" r="2.4"/><circle cx="19" cy="6" r="2.4"/><circle cx="12" cy="18" r="2.4"/><path d="M7 7.2l3.6 8.6M17 7.2l-3.6 8.6"/>',
    doc: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    board: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M9 21V9"/>',
    database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
  };

  function iconSvg(name) {
    var inner = ICONS[name] || '<circle cx="12" cy="12" r="9"/>';
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor"'
      + ' stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" class="viv-rail-link-svg">'
      + inner + '</svg>';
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
    icon.innerHTML = iconSvg(spec.icon);        // icon markup is from our own ICONS map
    var label = document.createElement('span');
    label.className = 'viv-rail-link-label';
    label.textContent = spec.title || '';       // plugin-supplied text → textContent
    a.appendChild(icon);
    a.appendChild(label);
    group.appendChild(a);
    return a;
  }

  function makePanel(plugin, spec) {
    var dock = global.VivPanelDock;
    if (!dock || typeof dock.make !== 'function') return null;
    var layout = document.querySelector('.viv-layout');
    var mainEl = document.querySelector('.viv-main');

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
    var launcher = makeLauncher(plugin, spec);
    if (launcher && launcher.addEventListener) {
      launcher.addEventListener('click', function (e) {
        if (e && e.preventDefault) e.preventDefault();
        if (ctl && ctl.toggle) ctl.toggle();      // make() keeps the launcher's active state
      });
    }

    var ctl = dock.make({
      panel: panel, layout: layout, mainEl: mainEl,
      key: spec.id, label: spec.title, launcher: launcher, resizeHandle: grip,
      docks: ['left', 'right', 'bottom', 'top'],
      defaultDock: spec.side || 'left',
      // Pop out into its own window, exactly like core panels (Chat / Code /
      // Studies …). dock.popout opens the index route with ?popout=<spec.id>; the
      // branch below reopens this panel full-window in that popped window. Passing
      // this makes the dock engine render the ↗ control, so a plugin panel is at
      // parity with core panels instead of being the odd one that can't pop out.
      popout: function () { if (typeof dock.popout === 'function') dock.popout(spec.id); },
      onOpen: function () { renderInto(ctx, spec.entry); },
    });
    renderInto(ctx, spec.entry);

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

  // Load one plugin's assets + panels. Each panel is isolated so one bad panel does
  // not stop the plugin's others; the caller isolates one plugin from the next.
  function loadOne(p) {
    (p.css || []).forEach(function (href) { try { injectCss(href); } catch (e) { /* skip */ } });
    // sequential so a plugin's window[entry] globals exist before its panels render
    return (p.js || []).reduce(function (c, src) {
      return c.then(function () { return injectJs(src); });
    }, Promise.resolve()).then(function () {
      (p.panels || []).forEach(function (spec) {
        try { makePanel(p, spec); } catch (e) { /* one panel must not break the rest */ }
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
    module.exports = { loadPlugins: loadPlugins, panelContext: panelContext };
  }
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', loadPlugins);
    } else {
      loadPlugins();
    }
  }
})(typeof window !== 'undefined' ? window : globalThis);
