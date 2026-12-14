// bridge.js — the viewers-bridge plugin: the workspace's Explore tools as plugin rows.
//
// The plugin's UI manifest sets `viewer_rows: true`, so plugin-loader renders ONE flat rail
// row per viewer the /viewers route returns (discovered in the env worker). Each row uses
// this module's helpers on click:
//   * a "launcher" viewer  -> `ViewersBridge.launch(ctx, viewer)`: POSTs /launch and opens
//     the returned url in a new tab;
//   * an "embed"/"embed-3d"/"embed-simularium" viewer -> `ViewersBridge.embedInto(ctx, v)`:
//     mounts the viewer into a dock panel body. A viewer that declares a `bundle_package`
//     (e.g. the 3D viewer's pbg_parsimony webapp) is shown as an <iframe> of the generic
//     `/contributed-viewer/<bundle_package>/` route; otherwise its declared `assets.js` are
//     injected into a mount element.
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

  // Prefix a root-absolute path with the host base path (subpath-hosted / published
  // bundles), leaving already-prefixed or absolute (http, //) URLs untouched.
  function withBase(path) {
    if (!path || typeof path !== 'string') return path;
    if (/^([a-z]+:)?\/\//i.test(path)) return path;              // absolute
    var base = (global.window && global.window.__BASE_PATH__) || '';
    if (!base) return path;
    if (path === base || path.indexOf(base + '/') === 0) return path;  // already prefixed
    return base.replace(/\/$/, '') + path;
  }

  // The generic contributed-viewer bundle URL for a viewer that declares a bundle_package
  // (served from <bundle_package>/viewer/index.html via /contributed-viewer/<pkg>/ live, and
  // baked under contributed-viewer/<pkg>/ in a published bundle). With a packUrl, append
  // ?file=<pack> so the viewer loads that saved run's 3D scene.
  function bundleUrl(viewer, packUrl) {
    if (!viewer || !viewer.bundle_package) return null;
    var u = withBase('/contributed-viewer/' + encodeURIComponent(viewer.bundle_package) + '/index.html');
    if (packUrl) u += '?file=' + encodeURIComponent(withBase(packUrl));
    return u;
  }

  function hasBundle(viewer) { return !!(viewer && viewer.bundle_package); }

  // Normalize one launcher target/run (descriptor shape) into a picker run item.
  // A target may carry a self-contained static ``href`` (a viewer that IS a standalone
  // page, e.g. studies/<s>/viz/atlas/index.html); carry it through so resolveUrl can open
  // it directly — no /launch, so it works on the published bundle with no live backend.
  function _launcherRun(t) {
    var study = t.study || null, run = (t.run !== undefined ? t.run : null);
    return {
      key: (study || '') + '::' + (run || ''),
      label: t.label || run || study || '(default)',
      detail: t.detail || '',
      study: study, run: run, packUrl: null,
      href: (typeof t.href === 'string' && t.href) ? t.href : null,  // static viewer URL — opens with no /launch
    };
  }

  // The first self-contained static href among a viewer's resolved targets, if any.
  // (The snapshot viewer object carries ``targets`` as a resolved list — see
  // env_worker ``_av_public_spec`` — so this works even with no run picked.)
  function _firstTargetHref(viewer) {
    var targets = viewer && viewer.targets;
    if (!Array.isArray(targets)) return null;
    for (var i = 0; i < targets.length; i++) {
      var h = targets[i] && targets[i].href;
      if (typeof h === 'string' && h) return h;
    }
    return null;
  }

  // Normalize one saved 3D pack (saved-visualizations shape) into a picker run item.
  function _packRun(p) {
    return {
      key: p.pack_url || ((p.study || '') + '/' + (p.name || '')),
      label: (p.study ? p.study + ' / ' : '') + (p.name || p.run || '(scene)'),
      detail: p.detail || p.run || '',
      study: p.study || null, run: p.run || p.name || null, packUrl: p.pack_url || null,
      // A pure-hosted 3D view (saved-visualizations entry with viewer_url and no
      // local pack) opens its external URL directly, not the contributed bundle.
      viewerUrl: (typeof p.viewer_url === 'string' && p.viewer_url) ? p.viewer_url : null,
    };
  }

  // The runs a picker offers for a viewer. A bundle viewer (3D) lists the workspace's saved
  // 3D packs for its bundle_package (from /saved-visualizations); a launcher lists its
  // descriptor targets (falling back to `runs`). Fail-soft: errors resolve to [].
  function listRuns(ctx, viewer) {
    if (!viewer) return Promise.resolve([]);
    if (hasBundle(viewer)) {
      if (!ctx || typeof ctx.api !== 'function') return Promise.resolve([]);
      return ctx.api('/saved-visualizations').then(function (d) {
        var saved = (d && d.saved) || [];
        return saved
          .filter(function (p) { return !p.viewer_bundle_package || p.viewer_bundle_package === viewer.bundle_package; })
          .map(_packRun);
      }).catch(function () { return []; });
    }
    var targets = (viewer.targets && viewer.targets.length) ? viewer.targets : (viewer.runs || []);
    return Promise.resolve((targets || []).map(_launcherRun));
  }

  // Resolve what to open for (viewer, selected run) as ``{url, error}``. A bundle viewer
  // builds the contributed-viewer URL (+?file=<pack> when the run has one); a launcher POSTs
  // /launch with the run's study/run threaded as query params. The launch route resolves the
  // viewer by its UID (``v2ecoli::molecule-browser``), not its short id. A launch that returns
  // no url (e.g. a run that is not on this machine, or a missing cache) surfaces its ``error``
  // so the picker can tell the user why, instead of silently opening nothing.
  function resolveUrl(ctx, viewer, sel) {
    // A hosted run carries its own external viewer URL (e.g. a Cloudflare-R2 render):
    // open it directly, ahead of the contributed-bundle route. withBase leaves an
    // absolute (http / //) URL untouched.
    if (sel && sel.viewerUrl) return Promise.resolve({ url: withBase(sel.viewerUrl), error: null });
    if (hasBundle(viewer)) return Promise.resolve({ url: bundleUrl(viewer, sel && sel.packUrl), error: null });
    // A self-contained static href (the selected run's, else the viewer's first target):
    // open the baked page directly, base-path-prefixed. No /launch, so it resolves offline
    // (published bundle) and online alike.
    var href = (sel && sel.href) || _firstTargetHref(viewer);
    if (href) return Promise.resolve({ url: withBase(href), error: null });
    if (!ctx) return Promise.resolve({ url: null, error: 'No workbench context.' });
    if (ctx.offline) {
      // Published bundle: the live /launch route is gone. A launcher target's static href
      // was already handled by the href path above (it opens offline and online alike), so
      // reaching here means this launcher has no self-contained page to open.
      return Promise.resolve({ url: null, error: 'Launching needs a live workbench.' });
    }
    var q = '';
    if (sel && (sel.study || sel.run)) {
      var parts = [];
      if (sel.study) parts.push('study=' + encodeURIComponent(sel.study));
      if (sel.run) parts.push('run=' + encodeURIComponent(sel.run));
      q = '?' + parts.join('&');
    }
    // Call the launch route directly (ctx.apiBase) so the SELECTED run's study/run go as
    // query params, not ctx.api's auto-appended global context.
    var base = ctx.apiBase || ('/api/plugins/' + (ctx.name || 'viewers-bridge'));
    return fetch(base + '/launch' + q, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: viewer.uid || viewer.id }),
    }).then(function (r) { return r.json().catch(function () { return null; }); })
      .then(function (res) {
        if (res && res.url) return { url: res.url, error: null };
        return { url: null, error: (res && res.error) || 'Could not open this viewer.' };
      })
      .catch(function () { return { url: null, error: 'Could not reach the workbench.' }; });
  }

  // POST /launch for a launcher viewer and open the resolved url. Context-aware (ctx.api
  // threads the current study/run). Fail-soft: a worker error resolves to nothing opened.
  function launch(ctx, viewer) {
    if (!viewer) return Promise.resolve();
    // A self-contained static href opens directly (offline-safe), no /launch call.
    var href = _firstTargetHref(viewer);
    if (href) {
      if (global.open) global.open(withBase(href), '_blank');
      return Promise.resolve();
    }
    if (!ctx || typeof ctx.api !== 'function') return Promise.resolve();
    if (ctx.offline) return Promise.resolve();   // launching needs a live workbench
    return ctx.api('/launch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: viewer.uid || viewer.id }),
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
    if (ctx.offline && !_firstTargetHref(viewer)) {
      // Published bundle: a href-less launcher needs a live workbench, so render disabled.
      // A viewer carrying a self-contained static href stays live (it opens the baked page).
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
    // A bundled viewer (e.g. the 3D viewer's pbg_parsimony webapp) is a self-contained
    // page served at /contributed-viewer/<pkg>/ — show it in an iframe filling the panel,
    // not an empty asset mount.
    var url = bundleUrl(viewer);
    if (url) {
      var frame = h(ctx, 'iframe');
      frame.className = 'viv-vb-embed-frame';
      frame.src = url;
      if (frame.setAttribute) {
        frame.setAttribute('title', viewer.title || viewer.id || 'viewer');
        frame.setAttribute('loading', 'lazy');
      }
      wrap.appendChild(frame);
      return wrap;
    }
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
  // Helpers plugin-loader's viewer_rows renderer + run picker call per row.
  global.ViewersBridge = {
    launch: launch,
    embedInto: embedInto,
    isEmbed: isEmbed,
    hasBundle: hasBundle,
    bundleUrl: bundleUrl,
    listRuns: listRuns,
    resolveUrl: resolveUrl,
    renderViewers: renderViewers,
    ViewersBridgePanel: ViewersBridgePanel,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      launch: launch, embedInto: embedInto, isEmbed: isEmbed,
      hasBundle: hasBundle, bundleUrl: bundleUrl, listRuns: listRuns, resolveUrl: resolveUrl,
      renderViewers: renderViewers, ViewersBridgePanel: ViewersBridgePanel,
    };
  }
})(typeof window !== 'undefined' ? window : globalThis);
