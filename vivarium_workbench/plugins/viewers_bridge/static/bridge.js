// bridge.js — the viewers-bridge plugin: the workspace's Explore tools as plugin rows.
//
// The plugin's UI manifest sets `viewer_rows: true`, so plugin-loader renders ONE flat rail
// row per viewer the /viewers route returns (discovered in the env worker). Each row uses
// this module's helpers on click:
//   * a "launcher" viewer  -> `ViewersBridge.launch(ctx, viewer)`: POSTs /launch and opens
//     the returned url in a new tab;
//   * an "embed"/"embed-3d"/"embed-simularium" viewer -> `ViewersBridge.embedInto(ctx, v)`:
//     mounts the viewer's declared assets into a dock panel body.
// `isEmbed(kind)` picks between them. Every call is fail-soft: a thrown error is contained so
// it never breaks the host page. The legacy single-panel entry (ViewersBridgePanel) is kept
// for back-compat. See docs/plugins.md.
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

  // POST /launch for a launcher viewer and open the resolved url. Context-aware (ctx.api
  // threads the current study/run). Fail-soft: a worker error resolves to nothing opened.
  function launch(ctx, viewer) {
    if (!ctx || typeof ctx.api !== 'function' || !viewer) return Promise.resolve();
    if (ctx.offline) return Promise.resolve();   // launching needs a live workbench
    return ctx.api('/launch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: viewer.id }),
    }).then(function (res) {
      if (res && res.url && global.open) global.open(res.url, '_blank');
    }).catch(function () { /* launch failure is surfaced by the worker, not thrown */ });
  }

  // Inject the embed viewer's declared asset scripts, once each, into the document head.
  // Best-effort: a missing document or a failed load must not break rendering.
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
      launch(ctx, viewer);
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

  // Mount one embed viewer into ctx.el (the dock-panel body plugin-loader opened for it).
  function embedInto(ctx, viewer) {
    try {
      clear(ctx.el);
      ctx.el.appendChild(makeEmbed(ctx, viewer));
    } catch (e) { /* render must never throw */ }
  }

  // --- Legacy single-panel view: the whole viewers list in one panel body (back-compat). ---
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

  function ViewersBridgePanel(ctx) {
    try {
      renderViewers(ctx);
      if (ctx.onContextChange) {
        ctx.onContextChange(function () { renderViewers(ctx); });
      }
    } catch (e) { /* a plugin panel's render must not break the page */ }
  }

  global.ViewersBridgePanel = ViewersBridgePanel;
  // Helpers plugin-loader's viewer_rows renderer calls per row.
  global.ViewersBridge = {
    launch: launch,
    embedInto: embedInto,
    isEmbed: isEmbed,
    renderViewers: renderViewers,
    ViewersBridgePanel: ViewersBridgePanel,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      launch: launch, embedInto: embedInto, isEmbed: isEmbed,
      renderViewers: renderViewers, ViewersBridgePanel: ViewersBridgePanel,
    };
  }
})(typeof window !== 'undefined' ? window : globalThis);
