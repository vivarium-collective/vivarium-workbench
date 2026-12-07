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

  console.log('ok test_viewers_bridge_panel');
})().catch((e) => { console.error(e); process.exit(1); });
