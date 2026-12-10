// tests/js/test_viewers_bridge_href.js — run with: node tests/js/test_viewers_bridge_href.js
// A "launcher" viewer whose target carries a self-contained static `href` (a standalone
// page like studies/<s>/viz/atlas/index.html, which the env-worker preserves into the
// snapshot) must OPEN that href directly — offline AND online — instead of POSTing /launch.
// This is how the HRA Atlas / Model-Connectivity viewers work on the static published hub,
// where there is no backend to launch against.
const assert = require('assert');

const bridge = require('../../vivarium_workbench/plugins/viewers_bridge/static/bridge.js');

(async () => {
  const hrefViewer = {
    id: 'hra-atlas-browser', title: 'HRA Computational Model Atlas', kind: 'launcher',
    targets: [
      { study: 'hra-atlas-browser', label: 'Atlas', detail: 'organ browser',
        href: '/studies/hra-atlas-browser/viz/atlas/index.html' },
    ],
  };

  // --- listRuns carries the target's href through to the run item ------------
  const runs = await bridge.listRuns({}, hrefViewer);
  assert.strictEqual(runs.length, 1);
  assert.strictEqual(runs[0].href, '/studies/hra-atlas-browser/viz/atlas/index.html',
    'a launcher run carries its static href');

  // fetch must NEVER be called for an href target (no /launch round-trip).
  global.fetch = function () { throw new Error('resolveUrl must not fetch for an href target'); };

  // --- resolveUrl opens the href directly when the selected run has one -------
  const open = await bridge.resolveUrl({ offline: false }, hrefViewer, runs[0]);
  assert.strictEqual(open.url, '/studies/hra-atlas-browser/viz/atlas/index.html',
    'a selected href run opens its page directly (online)');
  assert.strictEqual(open.error, null);

  // --- works OFFLINE too (the published-bundle case the message complained about) ---
  const offlineOpen = await bridge.resolveUrl({ offline: true }, hrefViewer, runs[0]);
  assert.strictEqual(offlineOpen.url, '/studies/hra-atlas-browser/viz/atlas/index.html',
    'an href target opens offline — no live workbench needed');
  assert.strictEqual(offlineOpen.error, null);

  // --- no explicit run selected → fall back to the viewer's first href target --
  const noSel = await bridge.resolveUrl({ offline: true }, hrefViewer, null);
  assert.strictEqual(noSel.url, '/studies/hra-atlas-browser/viz/atlas/index.html',
    'with no run picked, the first href target opens');

  // --- base-path prefixing for subpath-hosted / published bundles ------------
  global.window = { __BASE_PATH__: '/human-atlas' };
  const based = await bridge.resolveUrl({ offline: true }, hrefViewer, runs[0]);
  assert.strictEqual(based.url, '/human-atlas/studies/hra-atlas-browser/viz/atlas/index.html',
    'the href is prefixed with the hosting base path');
  delete global.window;

  // --- a TRUE launcher (no href) still needs a live workbench offline --------
  delete global.fetch;
  const trueLauncher = { id: 'ptools', uid: 'x::ptools', kind: 'launcher' };
  const blocked = await bridge.resolveUrl({ offline: true }, trueLauncher, null);
  assert.strictEqual(blocked.url, null, 'a href-less launcher still cannot launch offline');
  assert.ok(/live workbench/.test(blocked.error || ''), 'and says why');

  console.log('ok test_viewers_bridge_href');
})().catch((e) => { console.error(e); process.exit(1); });
