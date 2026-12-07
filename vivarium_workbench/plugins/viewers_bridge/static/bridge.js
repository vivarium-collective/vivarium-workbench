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
    module.exports = { renderViewers: renderViewers, ViewersBridgePanel: ViewersBridgePanel };
  }
})(typeof window !== 'undefined' ? window : globalThis);
