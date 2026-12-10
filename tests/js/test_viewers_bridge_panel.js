// tests/js/test_viewers_bridge_panel.js — run with: node tests/js/test_viewers_bridge_panel.js
// bridge.js exposes the helpers the viewer_rows surface uses (ViewersBridge.launch /
// embedInto / isEmbed) plus the legacy single-panel renderer (renderViewers). A launcher
// viewer launches via POST /launch; an embed viewer mounts its declared assets.
// DOM-stub (modelled on tests/js/test_plugin_loader_rows.js); ctx.api is stubbed.
const assert = require('assert');

function el(tag) {
  return {
    tagName: tag, children: [], parentNode: null, style: {}, dataset: {},
    _text: '',
    classList: {
      _set: {},
      add(c) { this._set[c] = true; },
      remove(c) { delete this._set[c]; },
      contains(c) { return !!this._set[c]; },
    },
    set innerHTML(v) { if (v === '') this.children.length = 0; this._html = v; },
    get innerHTML() { return this._html || ''; },
    set textContent(v) { this._text = v; },
    get textContent() { return this._text; },
    setAttribute(k, v) { this[k] = v; },
    removeAttribute(k) { delete this[k]; },
    addEventListener(ev, cb) { (this._ev = this._ev || {})[ev] = cb; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
  };
}

globalThis.document = { createElement: el, head: el('head') };

const bridge = require('../../vivarium_workbench/plugins/viewers_bridge/static/bridge.js');
const render = bridge.renderViewers || globalThis.ViewersBridgePanel;

// Collect every descendant element matching a predicate.
function findAll(root, pred, out) {
  out = out || [];
  (root.children || []).forEach((c) => { if (pred(c)) out.push(c); findAll(c, pred, out); });
  return out;
}
const hasClass = (name) => (node) => /\S/.test(node.className || '') &&
  (' ' + node.className + ' ').indexOf(' ' + name + ' ') >= 0;

(async () => {
  const launcher = { id: 'ptools', title: 'Pathway Tools', kind: 'launcher' };
  const embed = {
    id: 'movie', title: 'Spatial Movie', kind: 'embed',
    assets: { js: ['/plugins/x/movie.js'], mount_id: 'vb-embed-movie', api_prefix: '/p' },
  };

  // --- isEmbed ---------------------------------------------------------------
  assert.strictEqual(bridge.isEmbed('launcher'), false);
  assert.strictEqual(bridge.isEmbed('embed'), true);
  assert.strictEqual(bridge.isEmbed('embed-3d'), true);

  // --- legacy single-panel renderer -----------------------------------------
  const root = el('div');
  let launchedWith = null;
  const ctx = {
    el: root,
    api(path, opts) {
      if (path === '/viewers') return Promise.resolve([launcher, embed]);
      if (path === '/launch') { launchedWith = JSON.parse((opts && opts.body) || '{}'); return Promise.resolve({ url: 'http://x/open' }); }
      return Promise.reject(new Error('unexpected ' + path));
    },
    onContextChange() { return function () {}; },
    context: {},
  };

  await render(ctx);

  const buttons = findAll(root, hasClass('viv-vb-launch'));
  assert.strictEqual(buttons.length, 1, 'one launcher button for the launcher viewer');
  assert.strictEqual(buttons[0].textContent, 'Pathway Tools', 'button shows the viewer title');
  const mount = findAll(root, (n) => n.id === 'vb-embed-movie');
  assert.strictEqual(mount.length, 1, 'embed viewer creates its declared mount element');

  // Clicking a launcher POSTs /launch with the viewer id.
  const click = buttons[0]._ev && buttons[0]._ev.click;
  assert.ok(typeof click === 'function', 'launcher has a click handler');
  await click({ preventDefault() {} });
  assert.deepStrictEqual(launchedWith, { id: 'ptools' }, 'click POSTs the viewer id to /launch');

  // --- ViewersBridge.launch(ctx, viewer): the viewer_rows row-click path ------
  let rowLaunch = null;
  const launchCtx = { api(path, opts) { if (path === '/launch') { rowLaunch = JSON.parse(opts.body); return Promise.resolve({ url: 'http://x/y' }); } return Promise.reject(); } };
  await bridge.launch(launchCtx, launcher);
  assert.deepStrictEqual(rowLaunch, { id: 'ptools' }, 'ViewersBridge.launch POSTs the viewer id');
  // Offline launch is a no-op (needs a live workbench).
  let offLaunchCalls = 0;
  await bridge.launch({ offline: true, api() { offLaunchCalls++; return Promise.reject(); } }, launcher);
  assert.strictEqual(offLaunchCalls, 0, 'offline launch does not call the API');

  // --- ViewersBridge.embedInto(ctx, viewer): the embed row dock-panel path ----
  const embedRoot = el('div');
  bridge.embedInto({ el: embedRoot }, embed);
  assert.strictEqual(findAll(embedRoot, (n) => n.id === 'vb-embed-movie').length, 1,
    'embedInto mounts an asset viewer into the panel body');

  // A bundled viewer (bundle_package, e.g. the 3D viewer's pbg_parsimony webapp) renders
  // as an iframe of /contributed-viewer/<pkg>/, NOT an empty asset mount.
  const bundled = { id: 'ecoli-3d', title: '3D E. coli viewer', kind: 'embed-3d', bundle_package: 'pbg_parsimony', assets: null };
  const bundleRoot = el('div');
  bridge.embedInto({ el: bundleRoot }, bundled);
  const frames = findAll(bundleRoot, (n) => n.tagName === 'iframe');
  assert.strictEqual(frames.length, 1, 'bundled viewer renders one iframe');
  assert.strictEqual(frames[0].src, '/contributed-viewer/pbg_parsimony/index.html',
    'iframe targets the contributed-viewer bundle route');
  assert.strictEqual(findAll(bundleRoot, (n) => n.id === 'vb-embed-ecoli-3d').length, 0,
    'bundled viewer does not also create an empty asset mount');

  // Base-path prefixing for subpath-hosted / published bundles.
  global.window = { __BASE_PATH__: '/sub' };
  const bpRoot = el('div');
  bridge.embedInto({ el: bpRoot }, bundled);
  assert.strictEqual(findAll(bpRoot, (n) => n.tagName === 'iframe')[0].src,
    '/sub/contributed-viewer/pbg_parsimony/index.html', 'iframe src is base-path prefixed');
  delete global.window;

  // --- offline launcher in the legacy panel renders disabled, no handler ------
  const offRoot = el('div');
  let offCalls = 0;
  await render({ el: offRoot, offline: true, api(path) { if (path === '/viewers') return Promise.resolve([launcher, embed]); offCalls++; return Promise.reject(new Error('offline')); },
    onContextChange() { return function () {}; }, context: {} });
  const offBtns = findAll(offRoot, hasClass('viv-vb-launch'));
  assert.strictEqual(offBtns.length, 1);
  assert.ok(offBtns[0].disabled, 'offline launcher is disabled');
  assert.ok(/live workbench/.test(offBtns[0].title), 'offline launcher explains why');
  assert.ok(!(offBtns[0]._ev && offBtns[0]._ev.click), 'offline launcher has no click handler');
  assert.strictEqual(offCalls, 0);

  // --- listRuns: a bundle viewer lists saved 3D packs; a launcher lists its targets ------
  const savedApi = {
    api(path) {
      if (path === '/saved-visualizations') return Promise.resolve({ saved: [
        { study: 's1', name: 'scene', pack_url: '/ws/s1/viz/3d/scene.pack.json', viewer_bundle_package: 'pbg_parsimony' },
        { study: 's2', name: 'other', pack_url: '/ws/s2/x.pack.json', viewer_bundle_package: 'other_pkg' },
      ], report_cards: [] });
      return Promise.reject(new Error('unexpected ' + path));
    },
    apiBase: '/api/plugins/viewers-bridge',
  };
  const bundleRuns = await bridge.listRuns(savedApi, bundled);
  assert.strictEqual(bundleRuns.length, 1, 'only packs for this viewer bundle_package are listed');
  assert.strictEqual(bundleRuns[0].packUrl, '/ws/s1/viz/3d/scene.pack.json');
  assert.ok(/s1/.test(bundleRuns[0].label), 'pack run is labelled by study/name');

  const launcherRuns = await bridge.listRuns({}, { id: 'ptools', kind: 'launcher',
    targets: [{ study: 'st', run: 'r1', label: 'run one', detail: 'basal' }] });
  assert.strictEqual(launcherRuns.length, 1);
  assert.deepStrictEqual([launcherRuns[0].study, launcherRuns[0].run, launcherRuns[0].label],
    ['st', 'r1', 'run one'], 'launcher run carries study/run for /launch');

  // --- resolveUrl: bundle viewer -> bundle url +?file=<pack>; launcher -> POST /launch ----
  // resolveUrl returns { url, error }.
  const bundleOpen = await bridge.resolveUrl({}, bundled, bundleRuns[0]);
  assert.strictEqual(bundleOpen.url,
    '/contributed-viewer/pbg_parsimony/index.html?file=' + encodeURIComponent('/ws/s1/viz/3d/scene.pack.json'),
    'bundle viewer opens the contributed viewer with the pack as ?file=');
  const bundleEmpty = await bridge.resolveUrl({}, bundled, null);
  assert.strictEqual(bundleEmpty.url, '/contributed-viewer/pbg_parsimony/index.html',
    'bundle viewer with no run opens the viewer empty');

  // Launcher resolveUrl POSTs /launch (by UID) with the selected run as query params.
  let launchUrl = null; let launchBody = null;
  global.fetch = function (u, opts) {
    launchUrl = u; launchBody = JSON.parse(opts.body);
    assert.strictEqual((opts && opts.method), 'POST');
    return Promise.resolve({ ok: true, json: function () { return Promise.resolve({ url: 'http://x/marimo' }); } });
  };
  const launcherOpen = await bridge.resolveUrl(
    { apiBase: '/api/plugins/viewers-bridge' },
    { id: 'molecule-browser', uid: 'v2ecoli::molecule-browser', kind: 'launcher' },
    { study: 'st', run: 'r1' });
  assert.strictEqual(launcherOpen.url, 'http://x/marimo', 'launcher opens the /launch url');
  assert.deepStrictEqual(launchBody, { id: 'v2ecoli::molecule-browser' },
    'launch is keyed by the viewer UID, not the short id');
  assert.strictEqual(launchUrl, '/api/plugins/viewers-bridge/launch?study=st&run=r1',
    'the selected run is threaded as study/run query params');

  // A launch that returns no url surfaces its error (e.g. run not on this machine).
  global.fetch = function () {
    return Promise.resolve({ ok: false, json: function () { return Promise.resolve({ error: 'no ParCa cache', status: 404 }); } });
  };
  const launchErr = await bridge.resolveUrl({ apiBase: '/x' }, { id: 'm', uid: 'u', kind: 'launcher' }, null);
  assert.strictEqual(launchErr.url, null, 'a failed launch yields no url');
  assert.strictEqual(launchErr.error, 'no ParCa cache', 'the launch error is surfaced to the picker');
  delete global.fetch;

  // --- offline launcher opens its static target href directly (no live /launch) -----------
  const offHref = await bridge.resolveUrl(
    { offline: true },
    { id: 'hra', uid: 'u::hra', kind: 'launcher',
      targets: [{ study: 's', href: '/studies/s/viz/atlas/index.html' }] },
    { study: 's', href: '/studies/s/viz/atlas/index.html' });
  assert.strictEqual(offHref.url, '/studies/s/viz/atlas/index.html',
    'offline launcher opens the selected target href directly');
  assert.strictEqual(offHref.error, null, 'offline href open is not an error');

  // No selected run → falls back to the first target's href; a base path is prefixed.
  global.window = { __BASE_PATH__: '/sub' };
  const offHrefBase = await bridge.resolveUrl(
    { offline: true },
    { id: 'hra', uid: 'u::hra', kind: 'launcher', targets: [{ href: '/studies/s/viz/atlas/index.html' }] },
    null);
  assert.strictEqual(offHrefBase.url, '/sub/studies/s/viz/atlas/index.html',
    'offline launcher base-prefixes the href and falls back to targets[0]');
  delete global.window;

  // A launcher with NO static href still reports it needs a live workbench offline.
  const offNoHref = await bridge.resolveUrl({ offline: true }, { id: 'm', uid: 'u', kind: 'launcher', targets: [] }, null);
  assert.strictEqual(offNoHref.url, null, 'no-href offline launcher yields no url');
  assert.ok(/live workbench/.test(offNoHref.error), 'no-href offline launcher still needs a live workbench');

  console.log('ok test_viewers_bridge_panel');
})().catch((e) => { console.error(e); process.exit(1); });
