// tests/js/test_workspace_picker.js — run with: node tests/js/test_workspace_picker.js
//
// Exercises the pure helpers of static/workspace-picker.js (the sleek header
// workspace switcher): filterWorkspaces() search + current-first sort, and
// statusMeta() status → dot/class mapping. The module short-circuits to
// module.exports in Node, so requiring it does not touch the DOM.
const assert = require('assert');
const wp = require('../../vivarium_workbench/static/workspace-picker.js');

function run() {
  var items = [
    { name: 'ecoli-v2', label: 'ecoli-v2', status: 'stopped' },
    { name: 'increase-demo', label: 'increase-demo', status: 'current' },
    { name: 'glycolysis-sweep', label: 'glycolysis-sweep', status: 'stopped' },
  ];

  // empty query → all, current first.
  var all = wp.filterWorkspaces(items, '');
  assert.strictEqual(all.length, 3, 'empty query returns all');
  assert.strictEqual(all[0].status, 'current', 'current workspace sorts first');
  assert.strictEqual(all[1].name, 'ecoli-v2', 'rest sort alphabetically (ecoli before glycolysis)');

  // substring filter (case-insensitive).
  var g = wp.filterWorkspaces(items, 'GLY');
  assert.strictEqual(g.length, 1, 'filter matches by case-insensitive substring');
  assert.strictEqual(g[0].name, 'glycolysis-sweep', 'filter selects the right workspace');

  // no match → empty.
  assert.strictEqual(wp.filterWorkspaces(items, 'zzz').length, 0, 'no match → empty list');

  // null-safe.
  assert.strictEqual(wp.filterWorkspaces(null, '').length, 0, 'null items → empty');

  // statusMeta → dot + class.
  assert.strictEqual(wp.statusMeta('current').cls, 'ready', 'current → ready');
  assert.strictEqual(wp.statusMeta('running').cls, 'ready', 'running → ready');
  assert.strictEqual(wp.statusMeta('stopped').cls, 'stopped', 'stopped → stopped');
  assert.strictEqual(wp.statusMeta('stale').cls, 'stale', 'stale → stale');
  assert.strictEqual(wp.statusMeta('missing').cls, 'missing', 'missing → missing');
  assert.strictEqual(wp.statusMeta('bogus').cls, 'stopped', 'unknown → stopped fallback');
  assert.strictEqual(typeof wp.statusMeta('current').dot, 'string', 'meta carries a dot glyph');
  assert.strictEqual(wp.statusMeta('remote').cls, 'remote', 'remote → remote (purple cloud dot)');

  // normalizeRemoteBuilds — reduces sms-api's flat build history to one row
  // per distinct repo (its most recent build), previously reachable only
  // through the separate Source panel.
  var builds = [
    { simulator_id: 1, repo: 'v2ecoli', branch: 'main', commit: 'aaa1111', created_at: '2026-01-01T00:00:00' },
    { simulator_id: 2, repo: 'v2ecoli', branch: 'main', commit: 'bbb2222', created_at: '2026-02-01T00:00:00' },
    { simulator_id: 3, repo: 'sms-ecoli', branch: 'pilot/x', commit: 'ccc3333', created_at: '2026-01-15T00:00:00' },
  ];
  var remote = wp.normalizeRemoteBuilds(builds);
  assert.strictEqual(remote.length, 2, 'one row per distinct repo');
  var v2 = remote.filter(function (r) { return r.path === 'remote:v2ecoli'; })[0];
  assert.ok(v2, 'v2ecoli row present');
  assert.strictEqual(v2.simulator_id, 2, 'picks the LATEST build for the repo (by created_at), not the first');
  assert.strictEqual(v2.kind, 'remote', 'tagged kind: remote');
  assert.strictEqual(v2.status, 'remote', 'status: remote (drives the purple cloud dot)');
  assert.strictEqual(v2.name, null, 'no bindable ?workspace= name — remote builds use ?build=<id>');
  assert.ok(v2.label.indexOf('v2ecoli') !== -1 && v2.label.indexOf('#2') !== -1,
    'label mentions the repo and build number');

  assert.strictEqual(wp.normalizeRemoteBuilds([]).length, 0, 'empty builds → empty list');
  assert.strictEqual(wp.normalizeRemoteBuilds(null).length, 0, 'null builds → empty list, not a crash');
  assert.strictEqual(
    wp.normalizeRemoteBuilds([{ simulator_id: 1, repo: null }]).length, 0,
    'a build record with no repo is skipped, not crashed on'
  );

  // collapseByRepo — one row per repo (first of each group), current always kept.
  var rows = [
    { name: 'a', repo: 'r1', status: 'current', path: '/a' },
    { name: 'b', repo: 'r1', status: 'stopped', path: '/b' },
    { name: 'c', repo: 'r1', status: 'stopped', path: '/c' },
    { name: 'd', repo: 'r2', status: 'stopped', path: '/d' },
  ];
  var col = wp.collapseByRepo(rows);
  assert.strictEqual(col.rows.length, 2, 'two repos → two rows');
  assert.strictEqual(col.hidden, 2, 'two extra r1 worktrees hidden');
  assert.ok(col.rows.some(function (w) { return w.path === '/a'; }), 'current r1 worktree kept');
  assert.ok(col.rows.some(function (w) { return w.path === '/d'; }), 'r2 kept');
  // repoKey falls back to remote:<repo> path, then name
  assert.strictEqual(wp.repoKey({ path: 'remote:foo' }), 'foo', 'remote path → repo key');
  assert.strictEqual(wp.repoKey({ name: 'bar' }), 'bar', 'name fallback');

  // ── Hub-directory switcher (vivaworkbench.org/app) ─────────────────────────
  // hubSwitchHref: a CORS bundle → shared frontend ?data= (trailing slash trimmed,
  // url-encoded); a subdomain-only entry → ?ws=<slug>.
  assert.strictEqual(
    wp.hubSwitchHref({ slug: 'viva-genesis', data: 'https://x.github.io/viva-genesis/workbench/' }),
    '/app/?data=' + encodeURIComponent('https://x.github.io/viva-genesis/workbench'),
    'data entry → /app/?data=<trimmed,encoded url>');
  assert.strictEqual(
    wp.hubSwitchHref({ slug: 'viva-genesis' }),
    '/app/?ws=viva-genesis',
    'no data → /app/?ws=<slug>');

  // hubRows: maps directory entries to switcher rows, marking the current one.
  var dir = [
    { slug: 'viva-genesis', name: 'Viva Genesis', description: 'origins', data: 'https://x.github.io/viva-genesis/workbench', avatar: 'https://x/g.png' },
    { slug: 'spatio-flux', name: 'Spatio Flux', data: 'https://x.github.io/spatio-flux/workbench' },
  ];
  // current matched by ?data= URL (trailing slash tolerated)
  var byData = wp.hubRows(dir, 'https://x.github.io/viva-genesis/workbench/', '');
  assert.strictEqual(byData.length, 2, 'all entries mapped');
  assert.strictEqual(byData[0].kind, 'hub', 'rows tagged kind: hub');
  assert.strictEqual(byData[0].status, 'current', 'matched ?data= entry is current (slash-insensitive)');
  assert.strictEqual(byData[1].status, 'stopped', 'the other is stopped');
  assert.strictEqual(byData[0].name, 'viva-genesis', 'name = stable slug id');
  assert.strictEqual(byData[0].label, 'Viva Genesis', 'label = pretty display name');
  assert.strictEqual(byData[0].avatar, 'https://x/g.png', 'avatar carried through when present');
  assert.strictEqual(byData[1].avatar, '', 'missing avatar → empty (monogram fallback)');
  assert.ok(byData[0].switchUrl.indexOf('/app/?data=') === 0, 'row carries a switch URL');

  // current matched by ?ws= slug when no ?data=
  var byWs = wp.hubRows(dir, '', 'spatio-flux');
  assert.strictEqual(byWs.filter(function (r) { return r.status === 'current'; })[0].name, 'spatio-flux',
    'matched ?ws= slug is current');

  // nothing selected → none current; null-safe
  assert.strictEqual(wp.hubRows(dir, '', '').filter(function (r) { return r.status === 'current'; }).length, 0,
    'no selection → no current row');
  assert.strictEqual(wp.hubRows(null, '', '').length, 0, 'null list → empty, not a crash');

  // ── Switching FROM a workspace subdomain (no local /app shell) ──────────────
  // toSub=true: switch straight to the target workspace's own subdomain root.
  assert.strictEqual(
    wp.hubSwitchHref({ slug: 'viva-genesis', subdomain: 'viva-genesis.vivaworkbench.org' }, true),
    'https://viva-genesis.vivaworkbench.org',
    'subdomain field → that subdomain root');
  assert.strictEqual(
    wp.hubSwitchHref({ slug: 'viva-genesis', data: 'https://viva-genesis.vivaworkbench.org' }, true),
    'https://viva-genesis.vivaworkbench.org',
    'vivaworkbench.org data URL → its subdomain root (trailing slash tolerated)');
  // An externally-hosted (CORS) entry has no own subdomain → route via the apex
  // /app shell, ABSOLUTE (the current subdomain has no local /app).
  assert.strictEqual(
    wp.hubSwitchHref({ slug: 'ext', data: 'https://x.github.io/ext/workbench/' }, true),
    'https://vivaworkbench.org/app/?data=' + encodeURIComponent('https://x.github.io/ext/workbench'),
    'CORS entry on a subdomain → absolute apex /app/?data=');
  assert.strictEqual(
    wp.hubSwitchHref({ slug: 'ext' }, true),
    'https://vivaworkbench.org/app/?ws=ext',
    'no data on a subdomain → absolute apex /app/?ws=');
  // toSub threads through hubRows, and the current row is still matched.
  var subDir = [
    { slug: 'viva-genesis', name: 'Viva Genesis', subdomain: 'viva-genesis.vivaworkbench.org', data: 'https://viva-genesis.vivaworkbench.org' },
    { slug: 'spatio-flux', name: 'Spatio Flux', subdomain: 'spatio-flux.vivaworkbench.org', data: 'https://spatio-flux.vivaworkbench.org' },
  ];
  var subRows = wp.hubRows(subDir, 'https://spatio-flux.vivaworkbench.org', '', true);
  assert.strictEqual(subRows[0].switchUrl, 'https://viva-genesis.vivaworkbench.org',
    'toSub rows switch to the target subdomain root');
  assert.strictEqual(subRows.filter(function (r) { return r.status === 'current'; })[0].name, 'spatio-flux',
    'the shell\'s own subdomain is still marked current under toSub');

  // Chip is switch-only: no dangling reference to the removed ↗ Source button.
  var fs = require('fs');
  var path = require('path');
  var src = fs.readFileSync(path.join(__dirname, '../../vivarium_workbench/static/workspace-picker.js'), 'utf8');
  assert.ok(!src.includes('viv-wsp-source-btn'), 'source ↗ button reference removed from picker');

  console.log('test_workspace_picker.js: all assertions passed');
}

try { run(); } catch (e) { console.error(e); process.exit(1); }

// Avatar → hub home (published/snapshot mode only).
(function () {
  const a = require('assert');
  const w = require('../../vivarium_workbench/static/workspace-picker.js');
  a.strictEqual(w.HUB_HOME_URL, 'https://vivaworkbench.org');
  // Standalone published bundle (no directory to switch across, hubMode=false):
  // the avatar is a home link to the hub; the name/caret have nothing to open.
  a.strictEqual(w.avatarHomeUrl(true, true, false), 'https://vivaworkbench.org', 'standalone snapshot + avatar → home');
  a.strictEqual(w.avatarHomeUrl(true, false, false), null, 'standalone snapshot + name/caret → no nav');
  // Hub shell (directory present, hubMode=true): the avatar opens the dropdown
  // (which lists the workspaces + the vivaworkbench.org link), it does NOT navigate.
  a.strictEqual(w.avatarHomeUrl(true, true, true), null, 'hub-mode snapshot + avatar → picker (no nav)');
  a.strictEqual(w.avatarHomeUrl(true, false, true), null, 'hub-mode snapshot + name/caret → picker (no nav)');
  // Live local workbench: never navigates home.
  a.strictEqual(w.avatarHomeUrl(false, true, false), null, 'live workbench avatar unchanged');
  a.strictEqual(w.avatarHomeUrl(false, false, false), null, 'live workbench name unchanged');
  // Legacy 2-arg call (hubMode undefined → falsy → standalone behavior) still works.
  a.strictEqual(w.avatarHomeUrl(true, true), 'https://vivaworkbench.org', 'legacy 2-arg snapshot + avatar → home');
  console.log('avatar home-link ok');
})();

// Dropdown carries BOTH ecosystem actions (run locally + publish) under the hub link.
(function () {
  const a = require('assert');
  const w = require('../../vivarium_workbench/static/workspace-picker.js');
  const h = w.hubActionsHtml();
  a.ok(/run this workspace locally/i.test(h), 'dropdown has a run-locally action');
  a.ok(/publish your own/i.test(h), 'dropdown has a publish action');
  a.ok(h.includes('vivaworkbench.org/#/build'), 'actions link to the hub Contribute view');
  console.log('hub actions ok');
})();
