// tests/js/test_sim_table_ran_by.js — run with: node tests/js/test_sim_table_ran_by.js
// Phase 0 / P0.1: the Simulations table shows who launched each run (row.ran_by,
// from the runs_meta github_user column) in a "Ran by" column. Loads the real
// static/sim-table.js into a minimal browser stand-in (the remote_where pattern).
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

// The cell renderer: a login renders; nothing recorded renders the em-dash.
assert.ok(T.ranByCell({ ran_by: 'octocat' }).includes('octocat'), 'login shows');
assert.ok(T.ranByCell({}).includes('—'), 'no user -> em-dash so the column can drop');

// A row that recorded a user surfaces it in the per-study wide layout (the
// one that carries the Source column, beside which Ran-by sits).
const withUser = { run_id: 'r1', status: 'completed', study_slug: 's1', ran_by: 'octocat' };
assert.ok(T.renderRow(withUser, { scope: 'study' }).includes('octocat'), 'the row shows who ran it');

// XSS: a hostile login is escaped, never injected as markup.
const hostile = { run_id: 'x', status: 'completed', ran_by: '"><img src=x>' };
assert.ok(!T.ranByCell(hostile).includes('<img'), 'the login is escaped');

console.log('test_sim_table_ran_by.js: ok');
