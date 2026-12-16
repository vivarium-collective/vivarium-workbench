// tests/js/test_sim_table_land_progress.js — run with: node tests/js/test_sim_table_land_progress.js
// A run whose results are copied file by file answers 202 with its progress; "Land results" sends the same request
// again until the copy is complete (docs/backend-compose-api.md). Drives the delegated click handler sim-table.js
// registers on document, with the server's answers and the timer under the test's control.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'sim-table.js'), 'utf8');
const noop = () => {};

async function main() {
  const handlers = [], sent = [], timers = [];
  let refreshed = 0;
  const answers = [
    { status: 202, body: { landing: true, files: 3, files_done: 1, bytes: 9.8e9, bytes_done: 3.2e9 } },
    { status: 202, body: { landing: true, files: 3, files_done: 2, bytes: 9.8e9, bytes_done: 6.5e9 } },
    { status: 200, body: { run_id: 'landed-1' } },
  ];
  const document = { addEventListener: (type, fn) => { if (type === 'click') handlers.push(fn); },
                     querySelectorAll: () => [], querySelector: () => null, getElementById: () => null,
                     createElement: () => ({ style: {}, setAttribute: noop }) };
  const window = { document, addEventListener: noop, location: { pathname: '/', search: '', hash: '' },
                   _initSimulations: () => { refreshed += 1; } };
  const fetch = (url, opts) => {
    sent.push({ url, body: JSON.parse(opts.body) });
    const a = answers[sent.length - 1];
    return Promise.resolve({ ok: a.status < 400, status: a.status, json: () => Promise.resolve(a.body) });
  };
  const ctx = vm.createContext({ window, document, console, clearTimeout, URLSearchParams, fetch,
                                 setTimeout: (fn) => { timers.push(fn); return timers.length; } });
  vm.runInContext(SRC, ctx);

  const attrs = { 'data-run-id': 'remote-pending-compose-7', 'data-remote-sim-id': 'compose-7', 'data-study': 's1' };
  const row = { getAttribute: (n) => (n in attrs ? attrs[n] : null) };
  const button = { textContent: '⬇ Land results', title: '', disabled: false,
                   closest: (sel) => (sel.startsWith('tr') ? row : null) };
  const target = { closest: (sel) => (sel === '.land-viva-btn' ? button : null) };
  for (const h of handlers) h({ target, stopPropagation: noop, preventDefault: noop });
  const settle = () => new Promise((r) => setImmediate(r));

  await settle();
  assert.strictEqual(button.textContent, '… 3.2 of 9.8 GB');
  assert.strictEqual(button.title, '1 of 3 files copied');
  assert.strictEqual(button.disabled, true, 'no second copy can be started while one runs');
  assert.strictEqual(refreshed, 0, 'not landed yet: the table is not redrawn');
  timers.shift()();
  await settle();
  assert.strictEqual(button.textContent, '… 6.5 of 9.8 GB');
  timers.shift()();
  await settle();
  assert.strictEqual(sent.length, 3);
  assert.ok(sent.every((s) => s.url.endsWith('/api/remote-run-land')
                              && s.body.study === 's1' && s.body.simulation_id === 'compose-7'), JSON.stringify(sent));
  assert.strictEqual(button.textContent, '⬇ Land results', 'the label it started with');
  assert.strictEqual(button.disabled, false);
  assert.strictEqual(refreshed, 1);
  assert.strictEqual(timers.length, 0, 'a landed run is not asked for again');
  console.log('test_sim_table_land_progress.js: ok');
}

main().catch((e) => { console.error(e); process.exit(1); });
