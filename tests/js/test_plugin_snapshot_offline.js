// run: node tests/js/test_plugin_snapshot_offline.js
// Offline (snapshot) mode: /api/plugins/* resolves to baked JSON; loader falls back to the snapshot manifest.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const STATIC = path.join(__dirname, '../../vivarium_workbench/static');
const DS = fs.readFileSync(path.join(STATIC, 'data-source.js'), 'utf8');

function ds(config) {
  const win = { __DASH_CONFIG__: config };
  win.window = win;
  vm.createContext(win);
  vm.runInContext(DS, win);
  return win.DataSource;
}

const snap = ds({ mode: 'snapshot', basePath: '/repo' });
assert.strictEqual(snap.pluginApiUrl('/api/plugins/manifest'), '/repo/api/plugins/manifest.json');
assert.strictEqual(snap.pluginApiUrl('/api/plugins/viewers-bridge/saved-visualizations?study=x'),
  '/repo/api/plugins/viewers-bridge/saved-visualizations.json');
assert.strictEqual(snap.pluginApiUrl('/plugins/viewers-bridge/bridge.js'), '/repo/plugins/viewers-bridge/bridge.js');
const live = ds({ mode: 'local-server' });
assert.strictEqual(live.pluginApiUrl('/api/plugins/manifest'), '/api/plugins/manifest');
assert.strictEqual(snap.isOffline(), true);
assert.strictEqual(live.isOffline(), false);

// plugin-loader: live manifest unreachable -> snapshot manifest; POST degrades offline.
(async () => {
  const urls = [];
  globalThis.window = undefined;
  globalThis.DataSource = snap;
  globalThis.fetch = (u, o) => {
    urls.push(u);
    if (u === '/api/plugins/manifest') return Promise.reject(new Error('down'));
    return Promise.resolve({ ok: true, json: () => [] });
  };
  const PL = require(path.join(STATIC, 'plugin-loader.js'));
  await PL.loadPlugins();
  assert.ok(urls.includes('/repo/api/plugins/manifest.json'), 'snapshot manifest fetched: ' + urls);
  const ctx = PL.panelContext('viewers-bridge', {});
  assert.strictEqual(ctx.offline, true);
  await ctx.api('/viewers');
  assert.ok(urls.includes('/repo/api/plugins/viewers-bridge/viewers.json'), urls.join());
  await assert.rejects(() => ctx.api('/launch', { method: 'POST' }), /offline/);
  // live mode: manifest outage -> no panels, no throw
  const live2 = ds({ mode: 'local-server' });
  globalThis.DataSource = live2;
  const seen = [];
  globalThis.fetch = (u) => { seen.push(u); return Promise.reject(new Error('down')); };
  await PL.loadPlugins();   // must resolve, not reject
  assert.deepStrictEqual(seen, ['/api/plugins/manifest'], 'live mode: no snapshot fallback fetch');
  console.log('ok');
})().catch((e) => { console.error(e); process.exit(1); });
