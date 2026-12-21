// tests/js/test_cloud_run_progress.js — run with: node tests/js/test_cloud_run_progress.js
// What a study page shows while a Cloud run goes and when it is over (static/cloud-run-progress.js), from the answers
// lib/remote_run_compose.py gives (tests/test_remote_run_progress_compose.py builds those from a real run's events).
// Each case names what it falsifies.
const assert = require('assert');
const path = require('path');
const CRP = require(path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'cloud-run-progress.js'));

const body = (phase, detail, extra) => Object.assign({ kind: 'chain_progress', phase, terminal: phase === 'done' || phase === 'failed',
  seeds_total: null, detail }, extra);
const detail = (over) => Object.assign({ stage: 'running', elapsed_s: 360, generation: 1, generations_done: 0,
  generations_total: 2, current_fill: null }, over);

// Falsifies: elapsed shown as raw seconds, or hours lost.
assert.strictEqual(CRP.fmtElapsed(872), '14:32');
assert.strictEqual(CRP.fmtElapsed(3725), '1:02:05');
assert.strictEqual(CRP.fmtElapsed(5), '0:05');
assert.strictEqual(CRP.fmtElapsed(null), '');
assert.strictEqual(CRP.fmtElapsed(-1), '');

// Falsifies: the first generation (nothing to measure against) is drawn as a filled fraction instead of pulsing.
let m = CRP.model(body('running', detail()));
assert.deepStrictEqual([m.kind, m.donePct, m.liveLeftPct, m.liveWidthPct, m.liveIndeterminate], ['bar', 0, 0, 50, true]);
assert.strictEqual(m.label, 'generation 1 of 2 · elapsed 6:00');
assert.deepStrictEqual(m.chip, { status: 'running', text: 'running · gen 1/2' });
assert.strictEqual(m.finished, false);

// Falsifies: generation 2's fill is not its share of the bar, or the first generation is not counted done.
m = CRP.model(body('running', detail({ generation: 2, generations_done: 1, current_fill: 0.5, elapsed_s: 700 })));
assert.deepStrictEqual([m.donePct, m.liveLeftPct, m.liveWidthPct, m.liveIndeterminate], [50, 50, 25, false]);
assert.strictEqual(m.label, 'generation 2 of 2 · about 50% of it · elapsed 11:40');

// Falsifies: a running run's bar reaching 100% before compose-api says it is done.
m = CRP.model(body('running', detail({ generation: 2, generations_done: 1, current_fill: 0.95 })));
assert.ok(m.donePct + m.liveWidthPct < 100, 'never full while running');

// Falsifies (reviewer): every generation ended but compose-api not yet done -> the bar read 100% while still running.
m = CRP.model(body('running', detail({ generation: 2, generations_done: 2, current_fill: null, elapsed_s: 1150 })));
assert.ok(m.donePct + m.liveWidthPct <= 100 && m.donePct < 100, 'never full before the status says done');
assert.ok(/saving the results/.test(m.label), m.label);
assert.strictEqual(m.finished, false);

// Falsifies (reviewer): a finished status ahead of its last events froze a wrong 'Finished in 25:22 · 1 generation'.
m = CRP.model(body('done', detail({ stage: 'done', generation: 1, generations_done: 1, elapsed_s: 1522, settled: false })));
assert.strictEqual(m.label, 'Finished — the results are still on the cluster');
m = CRP.model(body('failed', detail({ stage: 'failed', generations_done: 1, elapsed_s: 11908, settled: false }), { error: 'oom' }));
assert.ok(!/after/.test(m.label), m.label);

// Falsifies: a finished run whose records have settled losing its elapsed and count.
m = CRP.model(body('done', detail({ stage: 'done', generation: 2, generations_done: 2, elapsed_s: 1108, settled: true })));
assert.strictEqual(m.label, 'Finished in 18:28 · 2 generations — the results are still on the cluster');

// Falsifies: a finished run still looking like it is running, or forgetting that its results are not landed yet.
m = CRP.model(body('done', detail({ stage: 'done', generation: 2, generations_done: 2, elapsed_s: 1108 })));
assert.deepStrictEqual([m.finished, m.failed, m.kind, m.donePct], [true, false, 'bar', 100]);
assert.deepStrictEqual(m.chip, { status: 'completed', text: 'finished — land results' });
assert.strictEqual(m.label, 'Finished in 18:28 · 2 generations — the results are still on the cluster');

// Falsifies: a failed run drawn as success, or its finished generations lost.
m = CRP.model(body('failed', detail({ stage: 'failed', generations_done: 1, elapsed_s: 600 }), { error: 'out of memory' }));
assert.deepStrictEqual([m.failed, m.finished, m.donePct, m.failPct], [true, false, 50, 50]);
assert.deepStrictEqual(m.chip, { status: 'failed', text: 'failed' });
assert.strictEqual(m.label, 'Failed after 10:00 — out of memory');

// Falsifies: queued/starting/no-detail runs drawn with a made-up bar.
assert.deepStrictEqual([CRP.model(body('queued', null)).kind, CRP.model(body('queued', null)).chip.text], ['text', 'queued']);
m = CRP.model(body('running', detail({ stage: 'starting', elapsed_s: null, generation: null })));
assert.deepStrictEqual([m.kind, m.chip.text], ['indeterminate', 'starting']);
m = CRP.model(body('running', null));
assert.deepStrictEqual([m.kind, m.label], ['text', 'Running']);

// Falsifies: a composite with no generations (or an unknown total) shown as "generation 1 of something".
m = CRP.model(body('running', detail({ generation: null, generations_total: null, elapsed_s: 90 })));
assert.deepStrictEqual([m.kind, m.label], ['indeterminate', 'elapsed 1:30']);
m = CRP.model(body('running', detail({ generation: 2, generations_done: 1, generations_total: null, elapsed_s: 90 })));
assert.deepStrictEqual([m.kind, m.label], ['indeterminate', 'generation 2 · elapsed 1:30']);

// Falsifies: more generations than were declared drawn past the end of the bar, or hidden.
m = CRP.model(body('running', detail({ generation: 3, generations_done: 2, generations_total: 2, elapsed_s: 90 })));
assert.ok(m.donePct <= 100 && m.donePct + m.liveWidthPct <= 100);
assert.ok(/more than the 2 declared/.test(m.label));

// Falsifies: the pulse missing on a running segment (the only sign of life between estimates), or present when over.
assert.strictEqual(CRP.segmentStyles(CRP.model(body('running', detail()))).live.pulse, true);
assert.strictEqual(CRP.segmentStyles(CRP.model(body('done', detail({ generations_done: 2 })))).live.pulse, false);

// Falsifies: the Runs-table row not following the run: the chip of the placeholder row is replaced, only that row's.
const hosts = {};
const doc = { querySelector: (sel) => {
  const mm = /tr\[data-run-id="([^"]*)"\]/.exec(sel);
  if (!mm || !hosts[mm[1]]) return null;
  return { querySelector: (s) => (s === '.run-status-live' ? hosts[mm[1]] : null) };
} };
hosts['remote-pending-compose-14437'] = { innerHTML: '<span>running</span>' };
hosts['remote-pending-compose-1'] = { innerHTML: 'untouched' };
const meta = (s) => ({ completed: { bg: '#dcfce7', fg: '#166534' }, running: { bg: '#dbeafe', fg: '#1e40af' } }[s] || { bg: '#eee', fg: '#333' });
assert.strictEqual(CRP.patchRow(doc, 'compose-14437', CRP.model(body('done', detail({ generations_done: 2 }))), meta), true);
assert.ok(hosts['remote-pending-compose-14437'].innerHTML.includes('finished — land results'));
assert.ok(hosts['remote-pending-compose-14437'].innerHTML.includes('#dcfce7'));
assert.strictEqual(hosts['remote-pending-compose-1'].innerHTML, 'untouched');
assert.strictEqual(CRP.patchRow(doc, 'compose-999', CRP.model(body('done', null)), meta), false, 'no such row');
assert.strictEqual(CRP.patchRow(null, 'compose-1', {}, meta), false);

// Falsifies: text from the server reaching the page as markup.
assert.ok(!CRP.chipHtml({ chip: { status: 'running', text: '<img src=x onerror=1>' } }, meta).includes('<img'));

// Falsifies: polling restarted for runs that are not pending compose-api placeholders (landed runs, other backends).
assert.deepStrictEqual(CRP.pendingRunIds([
  { run_id: 'remote-pending-compose-14437' }, { run_id: 'remote-pending-1234' }, { run_id: 'x__1797860686__b9180a' },
  { run_id: 'remote-pending-compose-abc' }, null, {}]), ['compose-14437']);

// Falsifies: a landing's progress mis-scaled (bytes first, files as the fallback), or a division by zero.
let l = CRP.landing({ files: 27, files_done: 15, bytes: 1042425415, bytes_done: 870260432 });
assert.deepStrictEqual([l.pct, l.text], [83, 'landing 0.9 of 1.0 GB · 15 of 27 files']);
assert.strictEqual(CRP.landing({ files: 4, files_done: 1, bytes: 0, bytes_done: 0 }).pct, 25);
assert.strictEqual(CRP.landing({}).pct, 0);

// ---- the step display (what the page draws instead of a bar) ----
const sig = (m) => m.steps.map((x) => x.text + ':' + x.state).join(' | ');

// Falsifies: generation 1 drawn as anything but 'current' with the rest still to do (the grey pulsing bar of 0.6.38).
m = CRP.model(body('running', detail({ updates: 5 })));
assert.strictEqual(sig(m), 'Generation 1:current | Generation 2:todo | Saving results:todo | Finished:todo');
assert.strictEqual(m.statusText, 'generation 1 of 2');
assert.strictEqual(m.elapsedS, 360, 'the page ticks this one second at a time');
assert.strictEqual(m.updates, 5);

// Falsifies: a finished generation not marked done, or the next not current.
m = CRP.model(body('running', detail({ generation: 2, generations_done: 1 })));
assert.strictEqual(sig(m), 'Generation 1:done | Generation 2:current | Saving results:todo | Finished:todo');

// Falsifies: 'saving the results' not shown once every generation ended but the status is not done.
m = CRP.model(body('running', detail({ generation: 2, generations_done: 2 })));
assert.strictEqual(sig(m), 'Generation 1:done | Generation 2:done | Saving results:current | Finished:todo');
assert.ok(/saving the results/.test(m.statusText));

// Falsifies: a finished run's last step not marked finished, or elapsed still ticking after it is over.
m = CRP.model(body('done', detail({ stage: 'done', generation: 2, generations_done: 2, settled: true })));
assert.strictEqual(sig(m), 'Generation 1:done | Generation 2:done | Saving results:done | Finished:current-done');
assert.strictEqual(m.elapsedS, null);

// Falsifies: a failed run looking like it is still going: the open generation is the failed one.
m = CRP.model(body('failed', detail({ stage: 'failed', generation: 2, generations_done: 1 }), { error: 'oom' }));
assert.strictEqual(sig(m), 'Generation 1:done | Generation 2:failed | Saving results:todo | Failed:failed');
assert.strictEqual(m.elapsedS, null);

// Falsifies: many generations drawing dozens of pills, or an unknown total drawing a made-up count.
m = CRP.model(body('running', detail({ generations_total: 12, generation: 4, generations_done: 3 })));
assert.strictEqual(sig(m), 'Generations 3 of 12:current | Saving results:todo | Finished:todo');
m = CRP.model(body('running', detail({ generations_total: null, generation: 2, generations_done: 1 })));
assert.strictEqual(sig(m), 'Generation 2:current | Saving results:todo | Finished:todo');

// ---- reviewer: states that misled ----
// Falsifies: a finished generation shown as to-do when a failed run's counts have not settled.
m = CRP.model(body('failed', detail({ stage: 'failed', generation: 2, generations_done: 1, settled: false })));
assert.strictEqual(sig(m), 'Generation 1:done | Generation 2:failed | Saving results:todo | Failed:failed');
// Falsifies: a queued or starting run showing a pulsing 'current' generation before the job has started.
m = CRP.model(body('queued', detail({ stage: 'queued', generation: null })));
assert.ok(m.steps.every((x) => x.state === 'todo'), sig(m));
m = CRP.model(body('running', detail({ stage: 'starting', generation: null })));
assert.ok(m.steps.every((x) => x.state === 'todo'), sig(m));
// Falsifies: a failure before any generation ran blamed on 'Generation 1' or 'Running'.
m = CRP.model(body('failed', detail({ stage: 'failed', generation: null, generations_done: 0, generations_total: null })));
assert.strictEqual(m.steps[0].text, 'Run');

// ---- the clock: falsifies a time that never advances, a leaked timer, or a clock that cannot be stopped ----
{
  let t = 1000000, timers = [], cleared = 0;
  const env = { now: () => t, setInterval: (f, ms) => { timers.push({ f, ms }); return timers.length; },
                clearInterval: () => { cleared += 1; } };
  const node = { textContent: '' };
  const stop = CRP.tickElapsed(node, 90, env);
  assert.strictEqual(node.textContent, '1:30');
  assert.deepStrictEqual(timers.map((x) => x.ms), [1000], 'one timer, once a second');
  t += 3000; timers[0].f();
  assert.strictEqual(node.textContent, '1:33', 'advances with the clock, from the server value');
  t += 60000; timers[0].f();
  assert.strictEqual(node.textContent, '2:33');
  stop(); stop();
  assert.strictEqual(cleared, 1, 'stopping twice clears once');
}

// ---- the wait before the job's first event: falsifies a static 'Queued/Starting' line with nothing that moves ----
m = CRP.model(body('queued', detail({ stage: 'queued', generation: null })));
assert.strictEqual(m.waiting, true);
m = CRP.model(body('running', detail({ stage: 'starting', generation: null })));
assert.strictEqual(m.waiting, true);
m = CRP.model(body('running', detail()));
assert.strictEqual(m.waiting, false, 'once the job has events the elapsed clock takes over');
m = CRP.model(body('done', detail({ stage: 'done', generation: 2, generations_done: 2 })));
assert.strictEqual(m.waiting, false);

console.log('test_cloud_run_progress.js: all assertions passed');
