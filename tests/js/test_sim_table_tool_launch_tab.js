// tests/js/test_sim_table_tool_launch_tab.js — run with: node tests/js/test_sim_table_tool_launch_tab.js
// A launcher tool's button (Runs ⌄ Actions, a study's Tools column) opens its tab AT THE CLICK, while the
// browser still treats it as the user's action, and points it at the viewer once the launch returns. A launch
// can take seconds (it may start the viewer's own server); a window.open made only after that is dropped by
// the pop-up blocker, so the first click did nothing and only a second one opened.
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

function fakeTab() {
  return { closed: false, opener: {}, location: { href: '' },
           document: { title: '', body: { style: {}, textContent: '' } },
           close() { this.closed = true; } };
}

// Load sim-table.js with a window.open that returns `tab` for the blank placeholder (or null: blocked), and a
// fetch whose response the test releases later, so "at the click" and "after the launch" can be told apart.
function setup(tab) {
  const clicks = [], opens = [], toasts = [];
  let release;
  const fetched = new Promise((r) => { release = r; });
  const document = { addEventListener: (type, fn) => { if (type === 'click') clicks.push(fn); },
                     querySelectorAll: () => [], querySelector: () => null,
                     getElementById: () => null, createElement: () => ({ style: {}, setAttribute: noop }) };
  const window = { document, addEventListener: noop, confirm: () => true,
                   location: { pathname: '/', search: '', hash: '', href: BASE },
                   open: (url, target, features) => { opens.push([url, target, features]); return url === '' ? tab : null; } };
  vm.runInContext(SRC, vm.createContext({ window, document, console, setTimeout, clearTimeout, URLSearchParams, URL,
                                          _showToast: (m) => toasts.push(m), fetch: () => fetched }));
  const btn = { textContent: 'Pkg Explorer ↗', disabled: false,
                getAttribute: (k) => (k === 'data-launch-url' ? LAUNCH : null) };
  btn.closest = (sel) => (sel === '.tool-launch-btn' ? btn : null);
  return {
    opens, toasts, btn,
    click: () => clicks.forEach((fn) => fn({ target: btn, stopPropagation: noop })),
    respond: (status, body) => {
      release({ status, text: () => Promise.resolve(JSON.stringify(body)) });
      return new Promise((r) => setTimeout(r, 0));          // let the launch's promise chain finish
    },
  };
}

(async () => {
  // 1. The tab is opened at the click, before the launch answers, and says what it is waiting for.
  let tab = fakeTab();
  let s = setup(tab);
  s.click();
  assert.deepStrictEqual(s.opens, [['', '_blank', undefined]], 'a blank tab is opened at the click');
  assert.ok(tab.document.body.textContent.startsWith('Opening ') && !tab.closed);
  // ... and pointed at the hosted viewer (made absolute) when the launch returns, with no second window.open.
  await s.respond(200, { url: HOSTED });
  assert.strictEqual(tab.location.href, new URL(HOSTED, BASE).href);
  assert.strictEqual(tab.opener, null, 'the viewer tab does not keep a handle on the workbench');
  assert.strictEqual(s.opens.length, 1);
  assert.strictEqual(s.btn.textContent, 'Pkg Explorer ↗', 'the button label is restored');

  // 2. A failed launch closes the placeholder tab and says why.
  tab = fakeTab();
  s = setup(tab);
  s.click();
  await s.respond(404, { error: 'no ParCa cache at out/cache' });
  assert.ok(tab.closed, 'the placeholder tab is closed');
  assert.deepStrictEqual(s.toasts, ['Launch failed: no ParCa cache at out/cache']);

  // 3. If the placeholder was blocked anyway, the resolved url is opened the old way.
  s = setup(null);
  s.click();
  await s.respond(200, { url: HOSTED });
  assert.deepStrictEqual(s.opens, [['', '_blank', undefined], [HOSTED, '_blank', 'noopener']]);

  console.log('ok — launcher tools open their tab at the click');
})().catch((e) => { console.error(e); process.exit(1); });
