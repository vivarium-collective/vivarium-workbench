// tests/js/test_sim_table_land_clock.js — run with: node tests/js/test_sim_table_land_clock.js
// "Land results" shows a clock and the progress track from the click, because the server answers a landing request
// only after copying for ~20-30 s: without them nothing on the page moves until the first answer. Drives the real
// click handler in sim-table.js and the real CloudRunProgress.tickElapsed, with a fake page and fake timers.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const STATIC = path.join(__dirname, '..', '..', 'vivarium_workbench', 'static');
const noop = () => {};

async function main() {
  const handlers = [], sent = [], timers = [], intervals = [], cleared = [];
  let now = 1000000;
  const answers = [
    { status: 202, body: { landing: true, files: 3, files_done: 1, bytes: 9.8e9, bytes_done: 3.2e9 } },
    { status: 200, body: { run_id: 'landed-1' } },
  ];
  // a parent that keeps the nodes inserted after the button, as the DOM would
  const siblings = [];
  const parent = {
    querySelector: (sel) => siblings.find((n) => '.' + n.className === sel) || null,
  };
  const mkNode = () => { const n = { style: {}, className: '', textContent: '', title: '', firstChild: { style: {} },
    setAttribute: noop, remove() { const i = siblings.indexOf(n); if (i >= 0) siblings.splice(i, 1); }, innerHTML: '' }; return n; };
  const document = { addEventListener: (t, fn) => { if (t === 'click') handlers.push(fn); },
                     querySelectorAll: () => [], querySelector: () => null, getElementById: () => null,
                     createElement: mkNode };
  const window = { document, addEventListener: noop, location: { pathname: '/', search: '', hash: '' },
                   _initSimulations: noop };
  const fetch = (url, opts) => {
    sent.push(1);
    const a = answers[sent.length - 1];
    return Promise.resolve({ ok: true, status: a.status, json: () => Promise.resolve(a.body) });
  };
  const ctx = vm.createContext({ window, document, console, clearTimeout, URLSearchParams, fetch,
    Date: { now: () => now },
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
    setInterval: (fn, ms) => { intervals.push({ fn, ms }); return intervals.length; },
    clearInterval: (id) => { cleared.push(id); } });
  // the module the page loads first, so window.CloudRunProgress exists (tickElapsed uses the context's Date/timers)
  vm.runInContext(fs.readFileSync(path.join(STATIC, 'cloud-run-progress.js'), 'utf8'), ctx);
  ctx.window.CloudRunProgress = ctx.CloudRunProgress || vm.runInContext('window.CloudRunProgress', ctx);
  vm.runInContext(fs.readFileSync(path.join(STATIC, 'sim-table.js'), 'utf8'), ctx);

  const attrs = { 'data-run-id': 'remote-pending-compose-7', 'data-remote-sim-id': 'compose-7', 'data-study': 's1' };
  const row = { getAttribute: (n) => (n in attrs ? attrs[n] : null) };
  const button = { textContent: '⬇ Land results', title: '', disabled: false, parentNode: parent,
                   closest: (sel) => (sel.startsWith('tr') ? row : null),
                   insertAdjacentElement: (_pos, node) => { siblings.push(node); } };
  const target = { closest: (sel) => (sel === '.land-viva-btn' ? button : null) };
  for (const h of handlers) h({ target, stopPropagation: noop, preventDefault: noop });

  // Falsifies: nothing on the page moving between the click and the first server answer.
  const clock = siblings.find((n) => n.className === 'land-clock');
  assert.ok(clock, 'a clock is on the page from the click');
  assert.strictEqual(clock.textContent, '0:00');
  assert.ok(siblings.some((n) => n.className === 'land-bar'), 'the progress track is there from the click');
  assert.deepStrictEqual(intervals.map((i) => i.ms), [1000], 'one timer, once a second');
  now += 7000; intervals[0].fn();
  assert.strictEqual(clock.textContent, '0:07', 'it ticks while the request is unanswered');

  const settle = () => new Promise((r) => setImmediate(r));
  await settle();
  // Falsifies: a second clock or bar per 202 (the request is repeated until the copy is done).
  assert.strictEqual(siblings.filter((n) => n.className === 'land-clock').length, 1);
  assert.strictEqual(siblings.filter((n) => n.className === 'land-bar').length, 1);
  assert.strictEqual(intervals.length, 1, 'one timer for the whole landing, not one per request');
  timers.shift()();
  await settle();

  // Falsifies: a clock left ticking (and a track left on the page) after the landing is done.
  assert.strictEqual(siblings.length, 0, 'clock and track are gone once landed');
  assert.deepStrictEqual(cleared, [1], 'the timer is stopped');
  // Falsifies (reviewer): a redraw detaching the button mid-landing leaving the clock ticking for ever.
  {
    const sib2 = [];
    const orphan = { textContent: '', disabled: false, title: '', parentNode: { querySelector: (s) => sib2.find((n) => '.' + n.className === s) || null },
                     closest: (sel) => (sel.startsWith('tr') ? row : null), insertAdjacentElement: (_p, n) => { sib2.push(n); } };
    const before = intervals.length, clearedBefore = cleared.length;
    answers.push({ status: 202, body: { landing: true, files: 3, files_done: 1, bytes: 9.8e9, bytes_done: 3.2e9 } },
                 { status: 200, body: { run_id: 'landed-2' } });
    sent.length = 2;   // the answers above are read by position
    ctx.window._landVivaRun('s1', 'compose-8', orphan);
    assert.strictEqual(intervals.length, before + 1);
    await settle();
    orphan.parentNode = null;            // the table was redrawn: the button is gone from the page
    timers.shift()();
    await settle();
    assert.strictEqual(cleared.length, clearedBefore + 1, 'the clock stops though the button was detached');
  }
  console.log('test_sim_table_land_clock.js: ok');
}
main().catch((e) => { console.error(e); process.exit(1); });
