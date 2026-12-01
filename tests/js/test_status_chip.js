// tests/js/test_status_chip.js — run with: node tests/js/test_status_chip.js
// One run state, one word and one colour. The status chip knew four words (completed, running, failed, orphaned) and
// drew every other spelling in grey: "complete", "canceled", "stopped", "queued" and the cloud phases. Loads the real
// static/sim-table.js (no copy) into a minimal browser stand-in and calls its exported statusChip/statusMeta.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'sim-table.js'), 'utf8');
const noop = () => {};
const document = { addEventListener: noop, querySelectorAll: () => [], querySelector: () => null,
                   getElementById: () => null, createElement: () => ({ style: {}, setAttribute: noop }) };
const window = { document, addEventListener: noop, location: { pathname: '/', search: '', hash: '' } };
const ctx = vm.createContext({ window, document, console, setTimeout, clearTimeout, URLSearchParams });
vm.runInContext(SRC, ctx);
const T = window.SimTable;
assert.ok(T && typeof T.statusChip === 'function' && typeof T.statusMeta === 'function', 'SimTable exports');

const GREEN = '#166534', RED = '#991b1b', BLUE = '#1e40af', AMBER = '#92400e', GREY = '#374151';
const word = (html) => html.replace(/<[^>]+>/g, '');
const fg = (html) => (html.match(/color:(#[0-9a-f]{6})/) || [])[1];

// Every spelling of a state reads as the same word, in the same colour.
for (const s of ['completed', 'complete', 'Completed', 'COMPLETE', 'done', 'succeeded']) {
  assert.strictEqual(word(T.statusChip(s)), 'completed', s);
  assert.strictEqual(fg(T.statusChip(s)), GREEN, s);
}
for (const s of ['failed', 'error', 'timeout', 'out_of_memory', 'dispatch-failed']) {
  assert.strictEqual(word(T.statusChip(s)), 'failed', s);
  assert.strictEqual(fg(T.statusChip(s)), RED, s);
}
for (const s of ['cancelled', 'canceled', 'stopped']) {
  assert.strictEqual(word(T.statusChip(s)), 'cancelled', s);
  assert.strictEqual(fg(T.statusChip(s)), AMBER, s);
}
for (const s of ['running', 'started', 'in_progress', 'In Progress']) {
  assert.strictEqual(word(T.statusChip(s)), 'running', s);
  assert.strictEqual(fg(T.statusChip(s)), BLUE, s);
}
for (const s of ['queued', 'pending', 'submitted', 'dispatching']) assert.strictEqual(word(T.statusChip(s)), 'queued', s);

// Unknown or missing: shown as given, grey, never as a known state.
assert.strictEqual(word(T.statusChip('other backend')), 'other backend');
assert.strictEqual(fg(T.statusChip('other backend')), GREY);
assert.strictEqual(word(T.statusChip(null)), '?');
assert.strictEqual(word(T.statusChip(undefined)), '?');
// A chip never injects markup.
assert.ok(!T.statusChip('<img src=x>').includes('<img'), 'escaped');
console.log('ok');
