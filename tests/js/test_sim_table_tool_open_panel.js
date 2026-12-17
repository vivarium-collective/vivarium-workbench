// tests/js/test_sim_table_tool_open_panel.js — run with: node tests/js/test_sim_table_tool_open_panel.js
// A launcher tool's chip on a run row (Runs ⌄ Actions, a study's Tools column), where the workbench can dock a panel
// (window.VivViewerPanel, from plugin-loader.js; or the workbench around a study page shown in its frame), asks where
// to open the viewer: "Open in panel" (the viewer's own dock panel, as its rail entry opens it) or "Open in new tab".
// With no panel host the chip opens a tab straight away (test_sim_table_tool_launch_tab.js).
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'sim-table.js'), 'utf8');
const noop = () => {};
const BASE = 'http://127.0.0.1:8330/';
const LAUNCH = '/api/analysis-viewer/pkg%3A%3Aexplorer/launch?study=s1&run=r1';
const HOSTED = '/api/analysis-viewer/pkg%3A%3Aexplorer/app/k1/#lineage=%2Fruns%2Fr1';

// a DOM element, as much of one as the chip's menu uses
function el(tag) {
  return {
    tag, style: {}, dataset: {}, children: [], attrs: {}, listeners: {}, parentNode: null, textContent: '', className: '',
    setAttribute(k, v) { this.attrs[k] = v; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null; },
    addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); },
    contains(x) { return x === this || this.children.includes(x); },
    getBoundingClientRect() { return { left: 10, top: 10, right: 110, bottom: 30, width: 150, height: 60 }; },
  };
}

function fakeTab() {
  return { closed: false, opener: {}, location: { href: '' },
           document: { title: '', body: { style: {}, textContent: '' } },
           close() { this.closed = true; } };
}

// Load sim-table.js with a panel host (on this window, or on its parent: a study page in the workbench's frame), a
// window.open that returns `tab` for the blank placeholder, and a fetch the test answers when it chooses.
function setup({ panel = true, inParent = false, opened = true, tab = fakeTab() } = {}) {
  const doc = { click: [], mousedown: [], keydown: [] }, opens = [], toasts = [], panels = [];
  let release;
  const fetched = new Promise((r) => { release = r; });
  const body = el('body');
  const document = { body,
                     addEventListener: (type, fn) => { if (doc[type]) doc[type].push(fn); },
                     removeEventListener: (type, fn) => { if (doc[type]) doc[type] = doc[type].filter((f) => f !== fn); },
                     querySelectorAll: () => [], querySelector: () => null,
                     getElementById: () => null, createElement: el };
  const VP = { available: () => panel, open: (viewer, url) => { panels.push([{ ...viewer }, url]); return opened; } };   // copied out of the sandbox's realm
  const window = { document, addEventListener: noop, confirm: () => true, innerWidth: 1200, innerHeight: 800,
                   location: { pathname: '/', search: '', hash: '', href: BASE },
                   open: (url, target, features) => { opens.push([url, target, features]); return url === '' ? tab : null; } };
  if (inParent) window.parent = { VivViewerPanel: VP }; else { window.VivViewerPanel = VP; window.parent = window; }
  vm.runInContext(SRC, vm.createContext({ window, document, console, setTimeout, clearTimeout, URLSearchParams, URL,
                                          _showToast: (m) => toasts.push(m), fetch: () => fetched }));
  const attrs = { 'data-launch-url': LAUNCH, 'data-tool-id': 'pkg::explorer', 'data-tool-label': 'Pkg Explorer' };
  const btn = Object.assign(el('button'), { textContent: 'Pkg Explorer ↗', disabled: false, getAttribute: (k) => attrs[k] || null });
  btn.closest = (sel) => (sel === '.tool-launch-btn' ? btn : null);
  const menu = () => body.children.find((c) => c.className === 'tool-open-menu') || null;
  return {
    opens, toasts, panels, btn, menu, tab,
    click: () => doc.click.forEach((fn) => fn({ target: btn, stopPropagation: noop })),
    pick: (mode) => menu().children.find((b) => b.dataset.mode === mode).listeners.click.forEach((fn) => fn({ stopPropagation: noop })),
    key: (key) => doc.keydown.forEach((fn) => fn({ key })),
    respond: (status, b) => {
      release({ status, text: () => Promise.resolve(JSON.stringify(b)) });
      return new Promise((r) => setTimeout(r, 0));          // let the launch's promise chain finish
    },
  };
}

(async () => {
  // 1. The click asks where: a menu of the two, and nothing opened yet.
  let s = setup();
  s.click();
  assert.ok(s.menu(), 'a menu opens under the chip');
  assert.deepStrictEqual(s.menu().children.map((b) => b.textContent), ['Open in panel', 'Open in new tab']);
  assert.deepStrictEqual(s.opens, [], 'no tab is opened by the first click');

  // 2. "Open in panel": the menu closes, and the resolved url (made absolute) opens in the viewer's own panel,
  //    named by the tool's id and label; no tab.
  s.pick('panel');
  assert.strictEqual(s.menu(), null, 'the menu closes');
  assert.strictEqual(s.btn.textContent, 'Opening…');
  await s.respond(200, { url: HOSTED });
  assert.deepStrictEqual(s.panels, [[{ id: 'pkg::explorer', title: 'Pkg Explorer' }, new URL(HOSTED, BASE).href]]);
  assert.deepStrictEqual(s.opens, []);
  assert.strictEqual(s.btn.textContent, 'Pkg Explorer ↗', 'the button label is restored');

  // 3. "Open in new tab": the tab is opened at that click (pop-up blockers allow it) and pointed at the viewer.
  s = setup();
  s.click();
  s.pick('tab');
  assert.deepStrictEqual(s.opens, [['', '_blank', undefined]]);
  await s.respond(200, { url: HOSTED });
  assert.strictEqual(s.tab.location.href, new URL(HOSTED, BASE).href);
  assert.deepStrictEqual(s.panels, []);

  // 4. A failed launch for the panel says why and opens nothing.
  s = setup();
  s.click();
  s.pick('panel');
  await s.respond(404, { error: 'no ParCa cache at out/cache' });
  assert.deepStrictEqual(s.toasts, ['Launch failed: no ParCa cache at out/cache']);
  assert.deepStrictEqual(s.panels, []);
  assert.strictEqual(s.btn.disabled, false);

  // 5. A panel that could not be made after all: the viewer opens in a tab instead.
  s = setup({ opened: false });
  s.click();
  s.pick('panel');
  await s.respond(200, { url: HOSTED });
  assert.deepStrictEqual(s.opens, [[new URL(HOSTED, BASE).href, '_blank', 'noopener']]);

  // 6. A second click on the chip, or Escape, closes the menu.
  s = setup();
  s.click();
  s.click();
  assert.strictEqual(s.menu(), null, 'a second click closes it');
  s.click();
  s.key('Escape');
  assert.strictEqual(s.menu(), null, 'Escape closes it');

  // 7. A study page in the workbench's frame: the panel host is the workbench around it.
  s = setup({ inParent: true });
  s.click();
  s.pick('panel');
  await s.respond(200, { url: HOSTED });
  assert.strictEqual(s.panels.length, 1, 'opened in the parent workbench\'s panel');

  // 8. No panel host (a study opened on its own, or a workbench with no dock): straight to a tab, no menu.
  s = setup({ panel: false });
  s.click();
  assert.strictEqual(s.menu(), null);
  assert.deepStrictEqual(s.opens, [['', '_blank', undefined]]);

  console.log('ok — launcher tools open in their panel or a new tab, as asked');
})().catch((e) => { console.error(e); process.exit(1); });
