// tests/js/test_branch_source_builds_feature.js — run: node tests/js/test_branch_source_builds_feature.js
//
// Step P3 F3 (docs/backend-adapters.md §2.1): the Source panel's Cloud scope, build rows and the
// /api/source/builds request, and VivEnv's Cloud scope (which the loom and the composite cards read),
// all need the `builds` feature. Known WITHOUT `builds`: no Cloud toggle, no "Build on cloud", no builds
// or remote-health request, a held Cloud scope reads Local. Known WITH `builds`, or UNKNOWN (the features
// request failed twice): exactly as before the step.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const STATIC = path.join(__dirname, '../../vivarium_workbench/static');
const FEATURES_SRC = fs.readFileSync(path.join(STATIC, 'backend-features.js'), 'utf8');
const SOURCE_SRC = fs.readFileSync(path.join(STATIC, 'branch-source.js'), 'utf8');

// ── a DOM just big enough for branch-source.js's _render() ──────────────────
class El {
  constructor(tag) {
    this.tagName = tag; this.children = []; this.style = {}; this.attrs = {}; this.listeners = {};
    this._text = ''; this.id = ''; this.className = ''; this.disabled = false; this.title = ''; this.value = '';
    this.classList = { add() {}, remove() {} };
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  set innerHTML(_v) { this.children = []; this._text = ''; }
  get innerHTML() { return ''; }
  set textContent(v) { this._text = String(v); }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(''); }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  setAttribute(k, v) { this.attrs[k] = v; }
  removeAttribute(k) { delete this.attrs[k]; }
  remove() {}
  walk(fn) { fn(this); this.children.forEach((c) => c.walk(fn)); }
}

function find(root, pred) {
  const out = [];
  root.walk((e) => { if (pred(e)) out.push(e); });
  return out;
}

// answers: url → body | {status} | 'fail' | a Promise (deferred)
function load({ features, mount = true, currentPath = '/ws/build-cache/sim7-abcdef0', snapshot = false, provenance = null, snapshotJson = null, basePath = null, branchesManifest = null }) {
  const calls = [];
  const events = [];
  let navigated = null;
  const host = new El('div'); host.id = 'viv-branch-source';
  const helpItems = [new El('li'), new El('span')];
  const docListeners = {};
  const document = {
    createElement: (t) => new El(t),
    createTextNode: (t) => { const e = new El('#text'); e.textContent = t; return e; },
    getElementById(id) {
      if (!mount) return null;
      if (id === 'viv-branch-source') return host;
      const hit = find(host, (e) => e.id === id);
      return hit[0] || null;
    },
    querySelectorAll(sel) { return sel === '[data-feature="builds"]' ? helpItems : []; },
    addEventListener(t, f) { (docListeners[t] = docListeners[t] || []).push(f); },
  };
  function respond(body, status) {
    return Promise.resolve({ ok: (status || 200) < 400, status: status || 200, json: () => Promise.resolve(body) });
  }
  let prompted = null;
  const win = {
    __DASH_CONFIG__: { mode: snapshot ? 'snapshot' : 'local-server', provenance: provenance || undefined, basePath: basePath || undefined },
    document,
    setTimeout, clearTimeout, setInterval, clearInterval, Promise, console,
    Event: class Event { constructor(type) { this.type = type; } },
    dispatchEvent(e) { events.push(e.type); },
    sessionStorage: { setItem() {} },
    location: { origin: 'http://localhost', pathname: snapshot ? '/branch/demo/' : '/', reload() {}, assign(u) { navigated = u; } },
    open() {},
    alert() {},
    prompt(_msg, val) { prompted = val; return val; },
    // Snapshot provenance fallback: the hub shell has no __DASH_CONFIG__.provenance,
    // so branch-source.js loads it from the workspace's snapshot.json via DataSource.
    DataSource: snapshot ? { loadPublishedSnapshot: async () => snapshotJson } : undefined,
    fetch(url) {
      calls.push(url);
      if (url === '/api/backend/features') {
        if (features === 'fail') return Promise.reject(new Error('down'));
        if (features && typeof features.then === 'function') return features.then((f) => respond({ features: f }));
        return respond({ features });
      }
      if (url === '/api/workspaces') {
        return respond({ current: { name: 'ws', path: currentPath },
                         workspaces: [{ name: 'ws', path: currentPath, repo: 'ws', branch: 'main',
                                        commit: 'abcdef0123', status: 'current' }] });
      }
      if (url === '/api/source/builds') {
        return respond({ builds: [{ simulator_id: 7, repo: 'ws', repo_url: 'https://g/ws', branch: 'main',
                                    commit: 'abcdef0123', created_at: '2026-11-01' }] });
      }
      if (url === '/api/source/remote-health') return respond({ configured: true, reachable: true, base_url: 'http://b' });
      if (/\/branches\.json$/.test(url)) return branchesManifest ? respond(branchesManifest) : respond({}, 404);
      return respond({}, 404);
    },
  };
  win.window = win;
  vm.createContext(win);
  vm.runInContext(FEATURES_SRC, win);
  vm.runInContext(SOURCE_SRC, win);
  return { win, host, calls, events, helpItems, docListeners, getPrompted: () => prompted, getNavigated: () => navigated };
}

const tick = (ms) => new Promise((r) => setTimeout(r, ms || 0));

function buttonsTexts(host) {
  return find(host, (e) => e.tagName === 'button').map((e) => e._text);
}

const tests = [];
function test(name, fn) { tests.push([name, fn]); }

test('features known without builds: no Cloud scope, no build rows, no builds request', async () => {
  const { win, host, calls, helpItems } = load({ features: ['analyses', 'artifacts'] });
  await win._renderBranchSource();
  await tick(10);
  assert.ok(!calls.includes('/api/source/builds'), 'no /api/source/builds request: ' + calls);
  assert.ok(!calls.includes('/api/source/remote-health'), 'no remote-health request: ' + calls);
  const texts = buttonsTexts(host);
  assert.ok(!texts.includes('Cloud') && !texts.includes('Local'), 'no scope toggle: ' + texts);
  assert.ok(!texts.includes('Build on cloud'), 'no Build on cloud: ' + texts);
  assert.strictEqual(find(host, (e) => e.id === 'viv-bs-build').length, 0);
  assert.ok(texts.includes('Switch') && texts.includes('Open ↗'), 'local actions stay');
  assert.ok(!/Cloud uses/.test(host.textContent), 'subtitle does not offer Cloud');
  // the active source is a materialized build (would have opened on Cloud): it reads Local
  assert.strictEqual(win.VivEnv.scope(), 'local');
  assert.strictEqual(win.VivEnv.isCloud(), false);
  assert.strictEqual(win.VivEnv.runBuild(), null);
  // a card flipping the scope cannot reach Cloud, and asks for no builds
  win.VivEnv.setScope('remote');
  await tick(10);
  assert.strictEqual(win.VivEnv.isCloud(), false);
  assert.ok(!calls.includes('/api/source/builds'), 'still no builds request after setScope');
  helpItems.forEach((el) => assert.strictEqual(el.style.display, 'none', 'build-only help hidden'));
});

test('features known with builds: as before (Cloud toggle, build rows, builds request)', async () => {
  const { win, host, calls, helpItems } = load({ features: ['analyses', 'builds'] });
  await win._renderBranchSource();
  assert.ok(calls.includes('/api/source/builds'));
  assert.ok(calls.includes('/api/source/remote-health'));
  const texts = buttonsTexts(host);
  assert.ok(texts.includes('Local') && texts.includes('Cloud'), 'scope toggle: ' + texts);
  assert.ok(texts.includes('Build on cloud'));
  assert.ok(/Cloud is a reusable/.test(host.textContent));
  assert.strictEqual(win.VivEnv.scope(), 'remote');
  assert.strictEqual(win.VivEnv.isCloud(), true);
  assert.strictEqual(win.VivEnv.runBuild().simulator_id, 7);
  helpItems.forEach((el) => assert.notStrictEqual(el.style.display, 'none'));
});

test('features unknown (fetch failed, then the retry): as before', async () => {
  const { win, host, calls } = load({ features: 'fail' });
  await win._renderBranchSource();
  assert.deepStrictEqual(calls.filter((u) => u === '/api/backend/features').length, 2, 'one retry');
  assert.strictEqual(win.BackendFeatures.known(), false);
  assert.ok(calls.includes('/api/source/builds'));
  const texts = buttonsTexts(host);
  assert.ok(texts.includes('Cloud') && texts.includes('Build on cloud'));
  assert.strictEqual(win.VivEnv.isCloud(), true);
});

test('no BackendFeatures on the page: as before', async () => {
  const { win, host, calls } = load({ features: ['builds'] });
  delete win.BackendFeatures;
  await win._renderBranchSource();
  assert.ok(calls.includes('/api/source/builds'));
  assert.ok(buttonsTexts(host).includes('Cloud'));
  assert.strictEqual(win.VivEnv.isCloud(), true);
});

test('VivEnv alone: a held Cloud scope stands until the features say no builds', async () => {
  let release;
  const deferred = new Promise((r) => { release = r; });
  const { win, calls, events } = load({ features: deferred, mount: false });
  win.VivEnv.setScope('remote');                     // e.g. a composite card's run-target chip
  assert.strictEqual(win.VivEnv.isCloud(), true, 'unknown → the held scope stands');
  assert.strictEqual(win.VivEnv.scope(), 'remote');
  release(['analyses']);
  await tick(10);
  assert.strictEqual(win.VivEnv.isCloud(), false, 'known without builds → Local');
  assert.strictEqual(win.VivEnv.scope(), 'local');
  assert.ok(events.filter((e) => e === 'viv:envchange').length >= 2, 'cards told the scope changed');
  assert.ok(!calls.includes('/api/source/builds'));
});

test('VivEnv alone: with builds the held Cloud scope stays', async () => {
  const { win } = load({ features: ['builds'], mount: false });
  win.VivEnv.setScope('remote');
  await tick(10);
  assert.strictEqual(win.VivEnv.isCloud(), true);
});

test('features answering AFTER the 1.5 s wait: as before until they resolve, then Local', async () => {
  let release;
  const deferred = new Promise((r) => { release = r; });
  const { win, host, calls, events, helpItems } = load({ features: deferred });
  const t0 = Date.now();
  const done = win._renderBranchSource();
  await tick(10);
  // the slow /api/workspaces fetch starts before (not after) the bounded features wait
  assert.ok(calls.includes('/api/workspaces'), 'workspaces requested during the features wait: ' + calls);
  await done;
  assert.ok(Date.now() - t0 >= 1400, 'the first paint waited (bounded) for the features');
  // timed out → unknown → exactly as before the step
  assert.strictEqual(win.BackendFeatures.known(), false);
  assert.ok(calls.includes('/api/source/builds'), 'unknown: builds requested');
  let texts = buttonsTexts(host);
  assert.ok(texts.includes('Cloud') && texts.includes('Build on cloud'), 'unknown: Cloud shown: ' + texts);
  assert.strictEqual(win.VivEnv.isCloud(), true);
  helpItems.forEach((el) => assert.notStrictEqual(el.style.display, 'none'));
  // the features finally answer without builds: the panel switches to Local
  release(['analyses']);
  await tick(50);
  assert.strictEqual(win.BackendFeatures.known(), true);
  assert.strictEqual(win.VivEnv.isCloud(), false);
  assert.strictEqual(win.VivEnv.scope(), 'local');
  texts = buttonsTexts(host);
  assert.ok(!texts.includes('Cloud') && !texts.includes('Build on cloud'), 'Cloud controls gone: ' + texts);
  helpItems.forEach((el) => assert.strictEqual(el.style.display, 'none', 'build-only help hidden'));
  assert.ok(events.includes('viv:envchange'));
});

test('the panel wording is neutral', () => {
  assert.ok(!/sms-api|SMS_API_BASE|GovCloud/i.test(SOURCE_SRC), 'no SMS nouns in branch-source.js');
});

// On the published (read-only) site, the Branch page must offer a clear way to
// sync a LOCAL workbench to this exact published version — the same clean
// "Run on your computer" action row as the live page, copying a
// `vivarium-workbench sync <published-url>` command. (User request.)
test('snapshot: this-workspace only — provenance + GitHub links + Run-on-your-computer, no navigator', async () => {
  const { win, host, getPrompted } = load({
    snapshot: true,
    provenance: { repo_slug: 'org/demo', branch: 'main', commit: 'abcdef0123456',
                  commit_url: 'https://github.com/org/demo/commit/abcdef0123456',
                  lockfile: 'uv.lock', repo_url: 'https://github.com/org/demo' },
  });
  await win._renderBranchSource();
  await tick(10);
  const texts = buttonsTexts(host);
  const hrefs = find(host, (e) => e.tagName === 'a').map((a) => a.href);
  // the cross-workspace navigator is GONE (the workspace menu already lists them)
  assert.ok(!/Other published workspaces/.test(host.textContent), 'navigator heading removed');
  assert.ok(!texts.includes('Switch'), 'Switch button removed: ' + texts);
  // GitHub repo + branch + commit links are present for easy access (user ask)
  assert.ok(hrefs.includes('https://github.com/org/demo'), 'repo link: ' + hrefs);
  assert.ok(hrefs.includes('https://github.com/org/demo/tree/main'), 'branch link: ' + hrefs);
  assert.ok(hrefs.includes('https://github.com/org/demo/commit/abcdef0123456'), 'commit link: ' + hrefs);
  // "Run on your computer" stays; copies the exact sync command
  assert.ok(/Run on your computer/.test(host.textContent) && texts.includes('Copy command'), 'run-local row');
  find(host, (e) => e.id === 'viv-bs-sync-local')[0].listeners.click[0]();
  assert.strictEqual(getPrompted(), 'vivarium-workbench sync http://localhost/branch/demo');
  // Read-only state is now more helpful about syncing: a first-time install hint
  // and the actual sync command shown in full (not just behind the copy prompt).
  assert.ok(/First time\?/.test(host.textContent), 'first-time install hint present');
  assert.ok(/uv tool install vivarium-workbench/.test(host.textContent), 'install command shown');
  assert.ok(/vivarium-workbench sync http:\/\/localhost\/branch\/demo/.test(host.textContent),
    'the sync command is visible, not only in the prompt');
});

// Hub shell (vivaworkbench.org/app?ws=…): no __DASH_CONFIG__.provenance injected,
// so the repo/branch/commit facts + GitHub links are loaded at runtime from the
// workspace's snapshot.json via DataSource.loadPublishedSnapshot().
test('snapshot hub shell: provenance + GitHub link come from snapshot.json', async () => {
  const { win, host } = load({
    snapshot: true,
    provenance: null,
    snapshotJson: { source: { repo_slug: 'org/genesis', branch: 'main', commit: 'deadbeef0001',
                              repo_url: 'https://github.com/org/genesis' } },
  });
  await win._renderBranchSource();
  await tick(10);
  const hrefs = find(host, (e) => e.tagName === 'a').map((a) => a.href);
  assert.ok(hrefs.includes('https://github.com/org/genesis'), 'repo link from snapshot.json: ' + hrefs);
  assert.ok(hrefs.includes('https://github.com/org/genesis/tree/main'), 'branch link from snapshot.json: ' + hrefs);
  assert.ok(/Run on your computer/.test(host.textContent), 'Run-on-your-computer present');
});

// A published bundle whose repo has several published branches gets a Branch
// switcher on the Branch page: it reads <pages>/workbench/branches.json (derived
// from the bundle's own data base), lists the branches with the current one
// selected, and switching navigates to that branch's bundle. (User request.)
const MANIFEST = { schema: 1, branches: [
  { branch: 'main', slug: '', url: 'https://vivaworkbench.org/app/?data=MAIN', default: true },
  { branch: 'feat/x', slug: 'feat-x', url: 'https://vivaworkbench.org/app/?data=FEATX', default: false },
] };

test('snapshot: branch switcher lists published branches and navigates on change', async () => {
  const { win, host, calls, getNavigated } = load({
    snapshot: true,
    provenance: { repo_slug: 'org/demo', branch: 'feat/x', commit: 'abcdef0123456', lockfile: 'uv.lock' },
    basePath: 'https://org.github.io/demo/workbench/branch/feat-x',
    branchesManifest: MANIFEST,
  });
  await win._renderBranchSource();
  await tick(10);
  // It fetched the manifest at the repo's workbench root (branch segment stripped).
  assert.ok(calls.includes('https://org.github.io/demo/workbench/branches.json'),
    'fetched the branch manifest: ' + calls);
  const sel = find(host, (e) => e.id === 'viv-bs-branch-switch')[0];
  assert.ok(sel, 'the branch switcher <select> is present');
  // Both branches are offered; the current branch (feat/x) is the selected option.
  const opts = sel.children.filter((c) => c.tagName === 'option');
  assert.strictEqual(opts.length, 2, 'two branch options');
  assert.ok(opts.some((o) => /main/.test(o.textContent) && /default/.test(o.textContent)), 'main marked default');
  const curOpt = opts.find((o) => /feat\/x/.test(o.textContent));
  assert.ok(curOpt && curOpt.selected, 'current branch option is selected');
  // Switching to main navigates to its bundle url.
  sel.value = 'https://vivaworkbench.org/app/?data=MAIN';
  sel.listeners.change[0]();
  assert.strictEqual(getNavigated(), 'https://vivaworkbench.org/app/?data=MAIN');
});

test('snapshot: hub/domain main bundle finds the manifest under /workbench', async () => {
  // A hub/domain repo's MAIN bundle is served at the site root (no /workbench in the
  // data base), but branches.json still lives at …/workbench/branches.json.
  const { win, host, calls } = load({
    snapshot: true,
    provenance: { branch: 'main' },
    basePath: 'https://r.vivaworkbench.org',
    branchesManifest: MANIFEST,
  });
  await win._renderBranchSource();
  await tick(10);
  assert.ok(calls.includes('https://r.vivaworkbench.org/workbench/branches.json'),
    'derived the manifest under /workbench from the domain root: ' + calls);
  assert.ok(find(host, (e) => e.id === 'viv-bs-branch-switch')[0], 'switcher present on hub/domain main');
});

test('snapshot: no switcher with <2 branches or no basePath', async () => {
  // single-branch manifest → nothing to switch between
  const one = load({ snapshot: true, provenance: { branch: 'main' },
    basePath: 'https://org.github.io/demo/workbench',
    branchesManifest: { schema: 1, branches: [MANIFEST.branches[0]] } });
  await one.win._renderBranchSource();
  await tick(10);
  assert.strictEqual(find(one.host, (e) => e.id === 'viv-bs-branch-switch').length, 0, 'no switcher for 1 branch');
  // no basePath → cannot locate a manifest, so no fetch, no switcher
  const none = load({ snapshot: true, provenance: { branch: 'main' }, branchesManifest: MANIFEST });
  await none.win._renderBranchSource();
  await tick(10);
  assert.strictEqual(find(none.host, (e) => e.id === 'viv-bs-branch-switch').length, 0, 'no switcher without basePath');
  assert.ok(!none.calls.some((u) => /branches\.json/.test(u)), 'no manifest fetch without basePath');
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); console.log('ok  ' + name); }
    catch (e) { failed++; console.error('FAIL ' + name + '\n' + (e && e.stack || e)); }
  }
  if (failed) { console.error(failed + ' failed'); process.exit(1); }
  console.log('test_branch_source_builds_feature.js: all ' + tests.length + ' passed');
  process.exit(0);
})();
