// tests/js/test_viewers_bridge_hosted_3d.js — run with: node tests/js/test_viewers_bridge_hosted_3d.js
// A bundle (3D) viewer's run picker lists the workspace's saved 3D scenes from
// /saved-visualizations. A PURE-HOSTED scene (an entry with viewer_url and no local
// pack_url — e.g. a Cloudflare-R2 render) must (a) appear in the picker and (b) open
// its external URL directly, NOT the contributed-bundle route. A local pack (pack_url,
// no viewer_url) still opens through the bundle. This is what keeps the "3D E. coli
// viewer" rail from reading "No saved runs" in a workspace whose only views are hosted.
const assert = require('assert');

const bridge = require('../../vivarium_workbench/plugins/viewers_bridge/static/bridge.js');

(async () => {
  const bundleViewer = { id: '3d', title: '3D E. coli viewer', bundle_package: 'pbg_parsimony' };

  const saved = {
    saved: [
      // Pure-hosted scene: external URL, no local pack.
      { study: 'ecoli-3d', name: 'ecoli-3d', pack_url: null,
        viewer_url: 'https://cdn.example/ecoli-3d/index.html', hosted: true,
        viewer_bundle_package: 'pbg_parsimony' },
      // Local pack: opens through the contributed bundle.
      { study: 'showcase', name: 'ecoli_3d', pack_url: '/studies/showcase/viz/3d/ecoli_3d.pack.json',
        viewer_bundle_package: 'pbg_parsimony' },
    ],
  };
  const ctx = { api: function () { return Promise.resolve(saved); } };

  // --- listRuns surfaces BOTH scenes, carrying the hosted entry's viewerUrl ----
  const runs = await bridge.listRuns(ctx, bundleViewer);
  assert.strictEqual(runs.length, 2, 'both the hosted and the local scene are listed');
  const hosted = runs.find(function (r) { return r.run === 'ecoli-3d'; });
  const local = runs.find(function (r) { return r.run === 'ecoli_3d'; });
  assert.ok(hosted, 'the hosted scene is in the picker (rail is not empty)');
  assert.strictEqual(hosted.viewerUrl, 'https://cdn.example/ecoli-3d/index.html',
    'the hosted run carries its external viewer URL');
  assert.strictEqual(local.viewerUrl, null, 'a local pack carries no viewer URL');

  // --- resolveUrl opens the hosted URL directly (not the contributed bundle) ---
  const openHosted = await bridge.resolveUrl(ctx, bundleViewer, hosted);
  assert.strictEqual(openHosted.url, 'https://cdn.example/ecoli-3d/index.html',
    'a hosted scene opens its external URL directly');
  assert.strictEqual(openHosted.error, null);

  // --- a local pack still opens through /contributed-viewer/<bundle>/ ----------
  const openLocal = await bridge.resolveUrl(ctx, bundleViewer, local);
  assert.ok(/\/contributed-viewer\/pbg_parsimony\//.test(openLocal.url),
    'a local pack opens through the contributed bundle viewer');
  assert.ok(/ecoli_3d\.pack\.json/.test(openLocal.url), 'with its pack threaded in');

  console.log('ok test_viewers_bridge_hosted_3d');
})().catch((e) => { console.error(e); process.exit(1); });
