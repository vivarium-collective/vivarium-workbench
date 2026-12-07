// tests/js/test_viewers_bridge_panel.js — run with: node tests/js/test_viewers_bridge_panel.js
// bridge.js renders the workspace's contributed viewers into one plugin panel:
// a launcher viewer becomes a button; an embed viewer mounts its declared assets.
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
  const descriptors = [
    { id: 'ptools', title: 'Pathway Tools', kind: 'launcher' },
    {
      id: 'movie', title: 'Spatial Movie', kind: 'embed',
      assets: { js: ['/plugins/x/movie.js'], mount_id: 'vb-embed-movie', api_prefix: '/p' },
    },
  ];

  const root = el('div');
  let launchedWith = null;
  const ctx = {
    el: root,
    api(path, opts) {
      if (path === '/viewers') return Promise.resolve(descriptors);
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

  // Offline (published bundle): launcher renders disabled, with no click handler.
  const offRoot = el('div');
  let offCalls = 0;
  await render({ el: offRoot, offline: true, api(path) { if (path === '/viewers') return Promise.resolve(descriptors); offCalls++; return Promise.reject(new Error('offline')); },
    onContextChange() { return function () {}; }, context: {} });
  const offBtns = findAll(offRoot, hasClass('viv-vb-launch'));
  assert.strictEqual(offBtns.length, 1);
  assert.ok(offBtns[0].disabled, 'offline launcher is disabled');
  assert.ok(/live workbench/.test(offBtns[0].title), 'offline launcher explains why');
  assert.ok(!(offBtns[0]._ev && offBtns[0]._ev.click), 'offline launcher has no click handler');
  assert.strictEqual(offCalls, 0);

  // --- Saved visualizations panel: pack link + report-card link ---------------
  const savedRoot = el('div');
  const savedCtx = {
    el: savedRoot,
    api(path) {
      if (path === '/saved-visualizations') {
        return Promise.resolve({
          saved: [{ study: 's1', name: 'scene', pack_url: '/workspace/studies/s1/viz/3d/scene.pack.json',
                    viewer_bundle_package: 'viva_parsimony' }],
          report_cards: [{ study: 's1', name: 'cmp', url: '/workspace/studies/s1/viz/report_card/cmp.html', verdict: 'pass' }],
        });
      }
      return Promise.reject(new Error('unexpected ' + path));
    },
    onContextChange() { return function () {}; },
    context: {},
  };
  await bridge.renderSavedVisualizations(savedCtx);
  const links = findAll(savedRoot, (n) => n.tagName === 'a');
  const hrefs = links.map((a) => a.href);
  assert.ok(hrefs.some((h) => h.indexOf('/contributed-viewer/viva_parsimony/') === 0 &&
    h.indexOf('scene.pack.json') >= 0), 'pack link goes through /contributed-viewer/<pkg>/');
  assert.ok(hrefs.indexOf('/workspace/studies/s1/viz/report_card/cmp.html') >= 0, 'report-card link');

  // --- Simularium panel: iframe when a trajectory exists; nothing otherwise ----
  const simRoot = el('div');
  const simTools = [{ id: 'simularium-viewer', title: 'Simularium Viewer', kind: 'embed-simularium',
    matched: [{ ref: 'run-a', trajectories: [{ name: 'run-a', url: '/workspace/studies/run-a/viz/simularium/run-a.simularium' }] }] }];
  const simCtx = (tools, root) => ({ el: root, api: () => Promise.resolve(tools),
    onContextChange() { return function () {}; }, context: {} });
  await bridge.renderSimularium(simCtx(simTools, simRoot));
  const frames = findAll(simRoot, (n) => n.tagName === 'iframe');
  assert.strictEqual(frames.length, 1, 'one simularium iframe');
  assert.ok(frames[0].src.indexOf('/simularium-viewer.html?traj=') === 0, 'iframe targets the bundled player');
  const emptyRoot = el('div');
  await bridge.renderSimularium(simCtx([], emptyRoot));
  assert.strictEqual(findAll(emptyRoot, (n) => n.tagName === 'iframe').length, 0, 'no iframe when no candidates');

  // --- Base-path prefixing (subpath-hosted published bundle) -------------------
  globalThis.window = { __BASE_PATH__: '/sub' };
  const bpRoot = el('div');
  await bridge.renderSavedVisualizations(Object.assign({}, savedCtx, { el: bpRoot }));
  const bpHrefs = findAll(bpRoot, (n) => n.tagName === 'a').map((a) => a.href);
  assert.ok(bpHrefs.some((h) => h.indexOf('/sub/contributed-viewer/viva_parsimony/') === 0 &&
    h.indexOf(encodeURIComponent('/sub/workspace/studies/s1/viz/3d/scene.pack.json')) >= 0), 'pack href prefixed (viewer + file=)');
  assert.ok(bpHrefs.indexOf('/sub/workspace/studies/s1/viz/report_card/cmp.html') >= 0, 'report-card prefixed');
  const bpSim = el('div');
  await bridge.renderSimularium(simCtx(simTools, bpSim));
  assert.ok(findAll(bpSim, (n) => n.tagName === 'iframe')[0].src.indexOf('/sub/simularium-viewer.html?traj=') === 0, 'iframe prefixed');
  // no double prefix: payload URLs already under the base path or absolute http stay as-is
  const dpRoot = el('div');
  await bridge.renderSavedVisualizations({ el: dpRoot, onContextChange() { return function () {}; }, context: {},
    api: () => Promise.resolve({ saved: [], report_cards: [
      { study: 's', name: 'a', url: '/sub/x/a.html' }, { study: 's', name: 'b', url: 'https://h/b.html' }] }) });
  const dp = findAll(dpRoot, (n) => n.tagName === 'a').map((a) => a.href);
  assert.deepStrictEqual(dp, ['/sub/x/a.html', 'https://h/b.html'], 'no double prefix');
  delete globalThis.window;

  console.log('ok test_viewers_bridge_panel');
})().catch((e) => { console.error(e); process.exit(1); });
