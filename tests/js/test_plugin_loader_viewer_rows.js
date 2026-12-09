// tests/js/test_plugin_loader_viewer_rows.js — run: node tests/js/test_plugin_loader_viewer_rows.js
// A plugin flagged viewer_rows renders ONE FLAT rail row per /viewers entry. Clicking a row
// opens a run-picker popover (search + run list + "Open in panel" / "Open in new tab"); the
// chosen mode resolves the viewer URL (ViewersBridge.resolveUrl) and opens it in a dock-panel
// iframe or a new browser tab.
const assert = require('assert');

function el(tag) {
  return {
    tagName: tag, children: [], parentNode: null, style: {}, dataset: {},
    _dataEmpty: false, _ev: {},
    classList: { _s: {}, add(c) { this._s[c] = true; }, remove(c) { delete this._s[c]; }, contains(c) { return !!this._s[c]; } },
    set innerHTML(v) { if (v === '') this.children.length = 0; this._html = v; }, get innerHTML() { return this._html || ''; },
    setAttribute(k, v) { this[k] = v; },
    removeAttribute(k) { if (k === 'data-empty') this._dataEmpty = false; },
    addEventListener(ev, cb) { this._ev[ev] = cb; },
    removeEventListener() {},
    getBoundingClientRect() { return { left: 10, right: 50, top: 20, bottom: 40, width: 40, height: 20 }; },
    contains(node) {
      if (node === this) return true;
      return (this.children || []).some((c) => c === node || (c.contains && c.contains(node)));
    },
    appendChild(c) {
      c.parentNode = this;
      this.children.push(c);
      if (c.tagName === 'script' && typeof c.onload === 'function') c.onload();
      return c;
    },
    removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentNode = null; return c; },
    querySelector() { return null; },
  };
}

function buildDoc() {
  const ext = el('div');
  ext.id = 'viv-rail-extensions';
  ext._dataEmpty = true;
  const layout = el('div'); const main = el('div'); const body = el('body');
  globalThis.document = {
    head: el('head'), body: body, documentElement: el('html'), readyState: 'complete', createElement: el,
    getElementById(id) { return id === 'viv-rail-extensions' ? ext : null; },
    querySelector(sel) {
      if (sel === '.viv-layout') return layout;
      if (sel === '.viv-main') return main;
      if (sel === '[data-rail-group="extensions"]') return ext;
      return null;
    },
    addEventListener() {}, removeEventListener() {},
  };
  return { ext, body };
}

const flatRows = (ext) => ext.children.filter((c) => /\bviv-plugin-row-flat\b/.test(c.className || ''));
const linkOf = (row) => row.children.find((c) => /\bviv-rail-link\b/.test(c.className || ''));
const labelText = (link) => {
  const l = link.children.find((c) => /\bviv-rail-link-label\b/.test(c.className || ''));
  return l && l.textContent;
};
function findAll(root, pred, out) {
  out = out || [];
  (root.children || []).forEach((c) => { if (pred(c)) out.push(c); findAll(c, pred, out); });
  return out;
}
const hasClass = (name) => (n) => (' ' + (n.className || '') + ' ').indexOf(' ' + name + ' ') >= 0;
const tick = () => new Promise((r) => setTimeout(r, 0));

let dockMake = 0; let lastCtl = null; let lastSpec = null;
globalThis.VivPanelDock = { make(spec) { dockMake++; lastSpec = spec; lastCtl = { _open: 0, open() { this._open++; }, close() {}, toggle() {} }; return lastCtl; },
  popout(kind) { throw new Error('a viewer panel must not pop out by kind (it rebuilds nothing): ' + kind); } };

const { loadPlugins, iconMarkup } = require('../../vivarium_workbench/static/plugin-loader.js');

const iconOf = (link) => link.children.find((c) => /\bviv-rail-link-icon\b/.test(c.className || ''));

(async () => {
  const { ext, body } = buildDoc();
  const viewers = [
    { id: 'ptools', title: 'Pathway Tools', kind: 'launcher', icon: 'pathway' },
    { id: 'ecoli-3d', title: '3D E. coli viewer', kind: 'embed-3d', bundle_package: 'pbg_parsimony' },
  ];
  let resolvedWith = null;
  globalThis.ViewersBridge = {
    isEmbed(k) { return typeof k === 'string' && k.indexOf('embed') === 0; },
    listRuns(ctx, v) {
      if (v.id === 'ptools') return Promise.resolve([{ key: 's::r1', label: 'run-one', detail: 'basal' }]);
      return Promise.resolve([{ key: '/p/a.pack.json', label: 'study / scene', detail: '', packUrl: '/p/a.pack.json' }]);
    },
    hasBundle(v) { return !!v.bundle_package; },
    resolveUrl(ctx, v, sel) {
      resolvedWith = { id: v.id, sel: sel };
      if (v._fail) return Promise.resolve({ url: null, error: 'run not on this machine' });
      return Promise.resolve({ url: 'http://x/open?v=' + v.id, error: null });
    },
  };

  globalThis.fetch = async (u) => {
    if (u === '/api/plugins/manifest') {
      return { ok: true, json: async () => ([{ name: 'viewers-bridge', css: [], js: [], viewer_rows: true, panels: [] }]) };
    }
    if (String(u).indexOf('/viewers') >= 0) return { ok: true, json: async () => viewers };
    return { ok: true, json: async () => ({}) };
  };

  await loadPlugins();

  // --- two flat rows, no umbrella ------------------------------------------------
  const rows = flatRows(ext);
  assert.strictEqual(rows.length, 2, 'one flat row per viewer');
  assert.deepStrictEqual(rows.map((r) => labelText(linkOf(r))), ['Pathway Tools', '3D E. coli viewer']);
  rows.forEach((r) => assert.ok(!r.children.some((c) => /\bviv-plugin-status\b/.test(c.className || '')), 'no status dot'));

  // --- each row renders its own icon ---------------------------------------------
  // A viewer-declared `icon` (built-in name) is honored; a viewer with none falls
  // back to the generic per-kind default (embed -> box, launcher -> window).
  assert.strictEqual(iconOf(linkOf(rows[0])).innerHTML, iconMarkup('pathway', ''),
    'launcher with icon:"pathway" renders the pathway icon');
  assert.strictEqual(iconOf(linkOf(rows[1])).innerHTML, iconMarkup('box', ''),
    'embed viewer with no icon falls back to the box icon');
  assert.notStrictEqual(iconOf(linkOf(rows[0])).innerHTML, iconMarkup('window', ''),
    'the pathway icon is not the generic launcher window icon');

  // --- clicking a row opens the run-picker popover -------------------------------
  const launcherLink = linkOf(rows[0]);
  await launcherLink._ev.click({ preventDefault() {} });
  let picker = findAll(body, hasClass('viv-viewer-picker'))[0];
  assert.ok(picker, 'clicking a row opens a picker popover');
  await tick();  // listRuns resolves
  const items = findAll(picker, hasClass('viv-viewer-picker-item'));
  assert.ok(items.length >= 2, 'picker lists the default option + the run(s)');
  assert.ok(items.some((it) => findAll(it, hasClass('viv-viewer-picker-item-label'))[0].textContent === 'run-one'),
    'the launcher run appears in the list');

  // Select the run, then "Open in panel" -> dock panel created + resolveUrl got the run.
  const runItem = items.find((it) => findAll(it, hasClass('viv-viewer-picker-item-label'))[0].textContent === 'run-one');
  runItem._ev.click();
  const panelBtn = findAll(picker, hasClass('viv-viewer-picker-btn')).find((b) => b.textContent === 'Open in panel');
  const dockBefore = dockMake;
  panelBtn._ev.click({ preventDefault() {} });
  await tick();
  assert.strictEqual(dockMake, dockBefore + 1, 'Open in panel creates a dock panel');
  assert.ok(lastCtl && lastCtl._open >= 1, 'the dock panel is opened');

  // --- "pop out" opens the panel's own page in a window (?popout=viewer-<id> rebuilt nothing) ---
  const frame = findAll(lastSpec.panel, (n) => n.tagName === 'iframe')[0];
  assert.ok(frame && frame.src, 'the panel frames the resolved url');
  const popped = [];
  const prevOpen = globalThis.open;
  globalThis.open = (u, name) => { popped.push([u, name]); return null; };
  lastSpec.popout();
  assert.deepStrictEqual(popped.map((p) => p[0]), [frame.src], 'pop out opens the url the panel shows');
  assert.ok(/^viv-popout-viewer-/.test(popped[0][1]), 'in its own named window');
  // after navigating inside the panel (same-origin), pop out follows the page the user is on
  const moved = frame.src + '#lineage=elsewhere';
  frame.contentWindow = { location: { href: moved } };
  popped.length = 0;
  lastSpec.popout();
  assert.deepStrictEqual(popped.map((p) => p[0]), [moved], 'pop out opens the page navigated to');
  delete frame.contentWindow;
  globalThis.open = prevOpen;
  assert.strictEqual(resolvedWith.id, 'ptools', 'resolveUrl called for the viewer');
  assert.strictEqual(resolvedWith.sel && resolvedWith.sel.label, 'run-one', 'resolveUrl got the selected run');
  assert.strictEqual(findAll(body, hasClass('viv-viewer-picker')).length, 0, 'picker closes after choosing');

  // --- "Open in new tab" opens a tab AT THE CLICK and points it at the resolved url --
  // (a window.open made only after the launch returns is dropped by the pop-up blocker)
  const fakeTab = () => ({ closed: false, opener: {}, location: { href: '' },
                           document: { title: '', body: { style: {}, textContent: '' } },
                           close() { this.closed = true; } });
  let opened = null, tab = fakeTab();
  globalThis.open = (u) => { if (u) { opened = u; return null; } return tab; };
  const embedLink = linkOf(rows[1]);
  await embedLink._ev.click({ preventDefault() {} });
  picker = findAll(body, hasClass('viv-viewer-picker'))[0];
  await tick();
  // The bundle (3D) viewer omits the blank "(default — no run)" option and
  // preselects the first run instead.
  const bundleItems = findAll(picker, hasClass('viv-viewer-picker-item'));
  assert.ok(!bundleItems.some((it) => /default — no run/.test(findAll(it, hasClass('viv-viewer-picker-item-label'))[0].textContent)),
    'bundle viewer omits the (default — no run) option');
  assert.ok(bundleItems.some((it) => it.classList && it.classList.contains('selected')),
    'bundle viewer preselects a run');
  const tabBtn = findAll(picker, hasClass('viv-viewer-picker-btn')).find((b) => b.textContent === 'Open in new tab');
  tabBtn._ev.click({ preventDefault() {} });
  assert.ok(tab.document.body.textContent.startsWith('Opening '), 'a placeholder tab is opened at the click');
  await tick();
  assert.strictEqual(tab.location.href, 'http://x/open?v=ecoli-3d', 'the tab is pointed at the resolved url');
  assert.strictEqual(tab.opener, null, 'the viewer tab does not keep a handle on the workbench');
  assert.strictEqual(opened, null, 'no second window is opened');
  assert.ok(resolvedWith.sel && resolvedWith.sel.packUrl === '/p/a.pack.json',
    'bundle viewer resolves with the preselected pack, not the default');

  // --- a failed resolve shows the error and keeps the picker open --------------
  viewers[0]._fail = true;
  opened = null;
  tab = fakeTab();
  await linkOf(rows[0])._ev.click({ preventDefault() {} });
  picker = findAll(body, hasClass('viv-viewer-picker'))[0];
  await tick();
  findAll(picker, hasClass('viv-viewer-picker-btn')).find((b) => b.textContent === 'Open in new tab')._ev.click({ preventDefault() {} });
  await tick();
  assert.strictEqual(opened, null, 'a failed launch opens nothing');
  assert.ok(tab.closed, 'and closes the placeholder tab');
  const err = findAll(picker, hasClass('viv-viewer-picker-error'))[0];
  assert.ok(err && /not on this machine/.test(err.textContent), 'the launch error is shown in the picker');
  assert.ok(findAll(body, hasClass('viv-viewer-picker')).length >= 1, 'picker stays open to show the error');

  console.log('ok test_plugin_loader_viewer_rows');
})().catch((e) => { console.error(e); process.exit(1); });
