// tests/js/test_recent_runs.js — run with: node tests/js/test_recent_runs.js
//
// Unit tests for the live "Recent runs" data-source seam (static/data-source.js):
//   - recentRunRow: PURE requests/<id> doc → view-model row (db-schema.md shape).
//   - onRecentRuns / loadRecentRuns: FAIL-SOFT no-ops with no recentRuns config
//     or no artifact `db`; live when both are present (fake db + claude.use).
// Loads the REAL static/data-source.js (no copy) into a minimal browser stand-in.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'data-source.js'), 'utf8');

// Build a fresh DataSource bound to a given window config + optional claude global.
function makeDS(config, claude) {
  const window = { __DASH_CONFIG__: config };
  if (claude !== undefined) window.claude = claude;
  const ctx = vm.createContext({ window, fetch: () => Promise.reject(new Error('no net')),
    setTimeout, clearTimeout, URLSearchParams, console });
  vm.runInContext(SRC, ctx);
  return window.DataSource;
}

// ---- recentRunRow: pure mapping (no window/db needed) -----------------------
{
  const DS = makeDS({ mode: 'snapshot' });
  const doc = {
    composite: 'pkg.composites.lv', short: 'lotka-volterra',
    params: { alpha: 1.5 }, steps: 20, requested_at: 1700000000000,
    status: 'done', run_id: 'run-xyz', source: 'viva-local',
    summary: { prey: { max: 9.1, t_at_max: 4.2, min: 0.3, last: 2.2 },
               predator: { max: 3.0, t_at_max: 6.0, min: 0.1, last: 1.1 } },
  };
  const row = DS.recentRunRow('rABC', doc);
  assert.strictEqual(row.run_id, 'run-xyz');
  assert.strictEqual(row.short, 'lotka-volterra');
  assert.strictEqual(row.composite, 'pkg.composites.lv');
  assert.strictEqual(row.status, 'done');
  assert.strictEqual(row.steps, 20);
  assert.strictEqual(row.requested_at, 1700000000000);
  assert.strictEqual(row.params.alpha, 1.5);
  // observables carried per-name, no composite-specific names baked in
  assert.strictEqual(row.observables.length, 2);
  const prey = row.observables.find(o => o.name === 'prey');
  assert.strictEqual(prey.max, 9.1);
  assert.strictEqual(prey.t_at_max, 4.2);
  assert.strictEqual(prey.min, 0.3);
  assert.strictEqual(prey.last, 2.2);

  // Defensive: a minimal / failed doc maps without throwing; id falls back to run_id.
  const bad = DS.recentRunRow('rF', { status: 'failed', error: 'boom' });
  assert.strictEqual(bad.status, 'failed');
  assert.strictEqual(bad.error, 'boom');
  assert.strictEqual(bad.run_id, 'rF');
  assert.strictEqual(bad.observables.length, 0);
  assert.strictEqual(bad.requested_at, null);
  // Non-finite summary numbers are nulled (not NaN) so the renderer shows "—".
  const nan = DS.recentRunRow('rN', { summary: { x: { max: 'oops', last: null } } });
  assert.strictEqual(nan.observables[0].name, 'x');
  assert.strictEqual(nan.observables[0].max, null);
  assert.strictEqual(nan.observables[0].last, null);
  console.log('ok  recentRunRow maps the runner requests/ doc shape');
}

// ---- recentRunsConfig gate --------------------------------------------------
{
  assert.strictEqual(makeDS({ mode: 'snapshot' }).recentRunsConfig(), null,
    'no recentRuns config → null (plain bundle)');
  const DS = makeDS({ mode: 'snapshot', recentRuns: { collection: 'requests' } });
  assert.strictEqual(DS.recentRunsConfig().collection, 'requests');
  console.log('ok  recentRunsConfig gates on the publish-injected config');
}

// ---- FAIL-SOFT: no config / no claude → no-op -------------------------------
(async () => {
  // No recentRuns config at all.
  let DS = makeDS({ mode: 'snapshot' });
  let fired = false;
  const unsub1 = DS.onRecentRuns(() => { fired = true; });
  assert.strictEqual(typeof unsub1, 'function');
  assert.strictEqual((await DS.loadRecentRuns()).length, 0);
  unsub1();

  // Config present but NO claude global (ordinary hosting) → still a no-op.
  DS = makeDS({ mode: 'snapshot', recentRuns: { collection: 'requests' } });
  const unsub2 = DS.onRecentRuns(() => { fired = true; });
  assert.strictEqual((await DS.loadRecentRuns()).length, 0);
  await new Promise(r => setTimeout(r, 5));
  assert.strictEqual(fired, false, 'callback must never fire without a db');
  unsub2();

  // claude.use("db") → null (signed out / not granted) → no-op.
  DS = makeDS({ mode: 'snapshot', recentRuns: { collection: 'requests' } },
    { use: () => Promise.resolve(null) });
  assert.strictEqual((await DS.loadRecentRuns()).length, 0);
  console.log('ok  onRecentRuns/loadRecentRuns are fail-soft no-ops without a db');

  // ---- LIVE: config + a fake artifact db → rows, newest-first ---------------
  const docs = [
    { id: 'r1', data: () => ({ short: 'a', status: 'done', requested_at: 100, summary: {} }) },
    { id: 'r2', data: () => ({ short: 'b', status: 'running', requested_at: 300 }) },
    { id: 'r3', data: () => ({ short: 'c', status: 'queued', requested_at: 200 }) },
  ];
  let snapCb = null;
  const fakeDb = {
    collection: (name) => {
      assert.strictEqual(name, 'requests', 'reads the configured collection');
      return {
        onSnapshot: (cb) => { snapCb = cb; cb({ docs }); return () => { snapCb = null; }; },
        get: () => Promise.resolve({ docs }),
      };
    },
  };
  DS = makeDS({ mode: 'snapshot', recentRuns: { collection: 'requests' } },
    { use: (n) => Promise.resolve(n === 'db' ? fakeDb : null) });

  const got = await DS.loadRecentRuns();
  assert.strictEqual(got.map(r => r.short).join(','), 'b,c,a', 'newest-first by requested_at');

  let received = null;
  const unsub = DS.onRecentRuns((rows) => { received = rows; });
  await new Promise(r => setTimeout(r, 5));
  assert.ok(received, 'onRecentRuns delivered a snapshot');
  assert.strictEqual(received.map(r => r.short).join(','), 'b,c,a');
  assert.strictEqual(typeof unsub, 'function');
  unsub();
  console.log('ok  onRecentRuns/loadRecentRuns read a live artifact db, newest-first');

  console.log('\nAll recent-runs data-source tests passed.');
})().catch((e) => { console.error(e); process.exit(1); });
