// bridge.js — the viewers-bridge plugin panel entry.
//
// Renders the workspace's contributed analysis viewers (served by this plugin's
// /viewers route, which the env worker discovers) into the panel body:
//   * a "launcher" viewer -> a button that POSTs /launch and opens the returned url;
//   * an "embed" / "embed-3d" / "embed-simularium" viewer -> a mount element
//     (its declared assets.mount_id) with its declared assets.js scripts injected.
// Re-renders on ctx.onContextChange. Every render is fail-soft: a thrown error
// is contained so it never breaks the host page. See docs/plugins.md.
(function (global) {
  'use strict';

  function doc(ctx) {
    return (ctx && ctx.el && ctx.el.ownerDocument) || global.document;
  }

  function h(ctx, tag) {
    return doc(ctx).createElement(tag);
  }

  function clear(el) {
    if (!el) return;
    try { el.innerHTML = ''; } catch (e) { /* stub element */ }
    if (el.children && el.children.length) el.children.length = 0;
  }

  function isEmbed(kind) {
    return typeof kind === 'string' && kind.indexOf('embed') === 0;
  }

  // Inject the embed viewer's declared asset scripts, once each, into the document
  // head. Best-effort: a missing document or a failed load must not break rendering.
  function injectAssets(ctx, viewer) {
    var assets = viewer && viewer.assets;
    var srcs = (assets && assets.js) || [];
    var d = doc(ctx);
    if (!d || typeof d.createElement !== 'function') return;
    var head = d.head || d.documentElement;
    if (!head || !head.appendChild) return;
    srcs.forEach(function (src) {
      try {
        var s = d.createElement('script');
        s.src = src;
        s.async = false;
        head.appendChild(s);
      } catch (e) { /* one asset must not break the rest */ }
    });
  }

  function makeLauncher(ctx, viewer) {
    var btn = h(ctx, 'button');
    btn.className = 'viv-vb-launch';
    btn.textContent = viewer.title || viewer.id || 'Open';
    btn.dataset.viewerId = viewer.id;
    if (ctx.offline) {
      // Published bundle: launching needs a live workbench, so render a disabled control.
      btn.disabled = true;
      btn.title = 'Launch needs a live workbench';
      if (btn.setAttribute) { btn.setAttribute('disabled', 'disabled'); btn.setAttribute('aria-disabled', 'true'); }
      return btn;
    }
    btn.addEventListener('click', function (e) {
      if (e && e.preventDefault) e.preventDefault();
      ctx.api('/launch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: viewer.id }),
      }).then(function (res) {
        if (res && res.url && global.open) global.open(res.url, '_blank');
      }).catch(function () { /* launch failure is surfaced by the worker, not thrown */ });
    });
    return btn;
  }

  function makeEmbed(ctx, viewer) {
    var wrap = h(ctx, 'div');
    wrap.className = 'viv-vb-embed';
    var mountId = (viewer.assets && viewer.assets.mount_id) || ('vb-embed-' + viewer.id);
    var mount = h(ctx, 'div');
    mount.id = mountId;
    mount.className = 'viv-vb-embed-mount';
    wrap.appendChild(mount);
    injectAssets(ctx, viewer);
    return wrap;
  }

  function renderList(ctx, viewers) {
    clear(ctx.el);
    var list = h(ctx, 'div');
    list.className = 'viv-vb-list';
    if (!viewers || !viewers.length) {
      var empty = h(ctx, 'div');
      empty.className = 'viv-vb-empty';
      empty.textContent = 'No viewers contributed by this workspace.';
      list.appendChild(empty);
    } else {
      viewers.forEach(function (v) {
        try {
          var row = h(ctx, 'div');
          row.className = 'viv-vb-row';
          var title = h(ctx, 'div');
          title.className = 'viv-vb-title';
          title.textContent = v.title || v.id || '';
          row.appendChild(title);
          row.appendChild(isEmbed(v.kind) ? makeEmbed(ctx, v) : makeLauncher(ctx, v));
          list.appendChild(row);
        } catch (e) { /* one viewer must not break the others */ }
      });
    }
    ctx.el.appendChild(list);
  }

  function renderViewers(ctx) {
    return ctx.api('/viewers').then(function (viewers) {
      renderList(ctx, viewers);
    }).catch(function () {
      try {
        clear(ctx.el);
        var err = h(ctx, 'div');
        err.className = 'viv-vb-error';
        err.textContent = 'Viewers are unavailable right now.';
        ctx.el.appendChild(err);
      } catch (e) { /* render must never throw */ }
    });
  }

  function failSoft(ctx, msg) {
    try {
      clear(ctx.el);
      var err = h(ctx, 'div');
      err.className = 'viv-vb-error';
      err.textContent = msg;
      ctx.el.appendChild(err);
    } catch (e) { /* render must never throw */ }
  }

  // Base path for subpath-hosted bundles; same idiom as walkthrough.js
  // (_render3dVizCard) + sim-table.js. "" in local/root hosting.
  function basePath() {
    var w = global.window || global;
    if (w.DataSource && w.DataSource.basePath) return w.DataSource.basePath() || '';
    return w.__BASE_PATH__ || (w.__DASH_CONFIG__ && w.__DASH_CONFIG__.basePath) || '';
  }

  // Prefix a root-absolute URL with the base path; leave absolute (http, //)
  // and already-prefixed URLs alone.
  function withBase(url) {
    var bp = basePath();
    url = url || '';
    if (!bp || /^https?:|^\/\//.test(url) || url.charAt(0) !== '/') return url;
    if (url === bp || url.indexOf(bp + '/') === 0) return url;
    return bp + url;
  }

  function link(ctx, href, text) {
    var a = h(ctx, 'a');
    a.href = href;
    a.target = '_blank';
    a.rel = 'noopener';
    a.textContent = text;
    return a;
  }

  // --- Built-in Simularium embed: shown only when the workspace has trajectories. ---
  function renderSimularium(ctx) {
    return ctx.api('/simularium').then(function (tools) {
      clear(ctx.el);
      (tools || []).forEach(function (tool) {
        (tool.matched || []).forEach(function (cand) {
          (cand.trajectories || []).forEach(function (traj) {
            try {
              var row = h(ctx, 'div');
              row.className = 'viv-vb-row';
              var title = h(ctx, 'div');
              title.className = 'viv-vb-title';
              title.textContent = (cand.label || cand.ref || '') + ' / ' + (traj.name || '');
              row.appendChild(title);
              var f = h(ctx, 'iframe');
              f.className = 'viv-vb-simularium';
              f.src = withBase('/simularium-viewer.html') + '?traj=' + encodeURIComponent(withBase(traj.url));
              row.appendChild(f);
              ctx.el.appendChild(row);
            } catch (e) { /* one trajectory must not break the others */ }
          });
        });
      });
    }).catch(function () { failSoft(ctx, 'Simularium is unavailable right now.'); });
  }

  // --- Saved visualizations: 3D scene packs + report cards. ---
  function packHref(p) {
    if (p.viewer_url) return p.viewer_url;
    if (p.viewer_bundle_package) {
      return withBase('/contributed-viewer/' + encodeURIComponent(p.viewer_bundle_package) +
        '/index.html') + '?file=' + encodeURIComponent(withBase(p.pack_url));
    }
    return withBase(p.pack_url);
  }

  function renderSavedVisualizations(ctx) {
    return ctx.api('/saved-visualizations').then(function (data) {
      clear(ctx.el);
      var list = h(ctx, 'div');
      list.className = 'viv-vb-list';
      var saved = (data && data.saved) || [];
      var cards = (data && data.report_cards) || [];
      if (!saved.length && !cards.length) {
        var empty = h(ctx, 'div');
        empty.className = 'viv-vb-empty';
        empty.textContent = 'No saved visualizations yet.';
        list.appendChild(empty);
      }
      saved.forEach(function (p) {
        try {
          var row = h(ctx, 'div');
          row.className = 'viv-vb-row viv-vb-pack';
          row.appendChild(link(ctx, packHref(p), (p.study || '') + ' / ' + (p.name || '') + ' (3D scene)'));
          list.appendChild(row);
        } catch (e) { /* one entry must not break the others */ }
      });
      cards.forEach(function (c) {
        try {
          var row = h(ctx, 'div');
          row.className = 'viv-vb-row viv-vb-card';
          var text = (c.study || '') + ' / ' + (c.name || '') + (c.verdict ? ' [' + c.verdict + ']' : '');
          row.appendChild(link(ctx, withBase(c.url), text));
          list.appendChild(row);
        } catch (e) { /* one entry must not break the others */ }
      });
      ctx.el.appendChild(list);
    }).catch(function () { failSoft(ctx, 'Saved visualizations are unavailable right now.'); });
  }

  function mount(render) {
    return function (ctx) {
      try {
        render(ctx);
        if (ctx.onContextChange) ctx.onContextChange(function () { render(ctx); });
      } catch (e) { /* a plugin panel's render must not break the page */ }
    };
  }

  global.ViewersBridgeSimulariumPanel = mount(renderSimularium);
  global.ViewersBridgeSavedPanel = mount(renderSavedVisualizations);

  // The panel entry the manifest names. Renders now and on every context change.
  function ViewersBridgePanel(ctx) {
    try {
      renderViewers(ctx);
      if (ctx.onContextChange) {
        ctx.onContextChange(function () { renderViewers(ctx); });
      }
    } catch (e) { /* a plugin panel's render must not break the page */ }
  }

  global.ViewersBridgePanel = ViewersBridgePanel;

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      renderViewers: renderViewers, ViewersBridgePanel: ViewersBridgePanel,
      renderSimularium: renderSimularium, renderSavedVisualizations: renderSavedVisualizations,
    };
  }
})(typeof window !== 'undefined' ? window : globalThis);
