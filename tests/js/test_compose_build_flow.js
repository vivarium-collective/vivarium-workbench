// tests/js/test_compose_build_flow.js — run with: node tests/js/test_compose_build_flow.js
// The card's whole flow, with the real static/compose-build.js in a stand-in page: the readiness check, the click,
// the confirmation, the commit, polling through the build, automatic registration (only for a build this page
// started), and the run. The server's answers are the shapes lib/compose_build.py returns. Each case names what it
// falsifies.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'compose-build.js'), 'utf8');
const OLD = 'a'.repeat(40);
const NEW = 'b'.repeat(40);
const STAGES = (states) => ['pushed', 'build', 'image', 'registered', 'ready'].map((key, i) => (
  { key, label: key, state: states[i] }));

function page(statusQueue, opts) {
  opts = opts || {};
  const sent = [];
  const toasts = [];
  const timers = [];
  let nextId = 0;
  let badgeRefreshes = 0;
  let clickListener = null;
  const slot = { style: {}, innerHTML: '', _attrs: {}, getAttribute(k) { return this._attrs[k]; },
                 setAttribute(k, v) { this._attrs[k] = v; }, querySelector: () => null };
  const queue = statusQueue.slice();
  const fetch = async (url, o) => {
    const method = (o && o.method) || 'GET';
    sent.push({ url, method, body: o && o.body ? JSON.parse(o.body) : null });
    const route = url.replace('/base', '');
    let body = {};
    let status = 200;
    if (route.startsWith('/api/compose-build/status')) {
      const item = queue.length > 1 ? queue.shift() : queue[0];
      status = item.__http || 200;   // a queued answer may carry its HTTP status (a refusal, a server failure)
      body = Object.assign({}, item);
      delete body.__http;
    }
    else if (route === '/api/compose-build/changes') body = { branch: 'feature', workstream: true, changed: ['model.py'], nested: [] };
    else if (route === '/api/compose-build/start') { status = 202; body = { commit: NEW, branch: 'feature', committed: ['model.py'], dispatched: true }; }
    else if (route === '/api/compose-build/register') {
      const r = opts.register || { status: 201, body: { environment: 'viva-biogears', number: 3, state: 'building' } };
      status = r.status; body = r.body;
    }
    return { ok: status < 400, status, json: async () => body };
  };
  const window = {
    __BASE_PATH__: '/base', location: { origin: 'http://127.0.0.1:8000' },
    _showToast: (m, o) => toasts.push({ m, danger: !!(o && o.danger) }),
    _promptModal: async () => opts.message === undefined ? 'change the rate' : opts.message,
    _refreshRunTargetBadges: () => { badgeRefreshes += 1; },
    addEventListener: () => {},
  };
  window.document = {
    querySelectorAll: (sel) => (sel === '[data-role="compose-build"]' ? [slot] : []),
    addEventListener: (type, fn) => { if (type === 'click') clickListener = fn; },
  };
  const ctx = vm.createContext({ window, globalThis: window, console, fetch, JSON, Date, Math, Promise,
    // a browser's timers: an id each, and clearTimeout really cancels
    setTimeout: (fn, ms) => { const id = ++nextId; timers.push({ id, fn, ms }); return id; },
    clearTimeout: (id) => { const i = timers.findIndex((t) => t.id === id); if (i >= 0) timers.splice(i, 1); } });
  vm.runInContext(SRC, ctx);
  const click = async (action) => {
    clickListener({ target: { closest: () => ({ getAttribute: () => action, closest: () => null }) },
                    preventDefault() {}, stopPropagation() {} });
    await flush();
  };
  const tick = async () => { const t = timers.shift(); if (t) { t.fn(); await flush(); } return t; };
  return { CB: window.ComposeBuild, sent, toasts, timers, slot, click, tick, badges: () => badgeRefreshes };
}

const flush = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setImmediate(r)); };
const PF = (head, over) => Object.assign({ target: 'deployment', ok: true, environment: 'viva-biogears', head,
  environment_version: null, build: { available: true, reason: null, dirty: true } }, over);
const posts = (p, route) => p.sent.filter((s) => s.method === 'POST' && s.url === '/base' + route);

(async () => {
  // Falsifies: after its own commit the card loses the build (the readiness check still names the old HEAD and a
  // dirty tree, so the card went back to "Commit changes and build" while it polled in the background); it does not
  // register the build it started without a second click; or it never reaches "Run on compose-api".
  let p = page([
    { commit: OLD, phase: 'idle', stages: STAGES(['done', 'pending', 'pending', 'pending', 'pending']), dirty: true },
    { commit: NEW, phase: 'building', dirty: false, message: 'Compose image: step 4 of 14',
      stages: STAGES(['done', 'active', 'pending', 'pending', 'pending']), build: { url: 'https://run' } },
    { commit: NEW, phase: 'register', can_register: true, dirty: false, image: { ref: 'ghcr.io/o/i@sha256:ab' },
      stages: STAGES(['done', 'done', 'done', 'active', 'pending']) },
    { commit: NEW, phase: 'registering', dirty: false, stages: STAGES(['done', 'done', 'done', 'done', 'active']) },
    { commit: NEW, phase: 'ready', environment_version: 3, dirty: false, stages: STAGES(['done', 'done', 'done', 'done', 'done']) },
  ]);
  p.CB.apply(PF(OLD));
  await flush();
  assert.ok(p.slot.innerHTML.includes('compose-build-start'), 'nothing built: the build button');
  await p.click('compose-build-start');
  const start = posts(p, '/api/compose-build/start');
  assert.strictEqual(start.length, 1);
  assert.deepStrictEqual(start[0].body, { message: 'change the rate', paths: ['model.py'] }, 'the confirmed files go back');
  assert.ok(p.badges() >= 1, 'the readiness check is asked again after the commit');
  assert.ok(p.slot.innerHTML.includes('compose-build-track'), 'the build shows as progress, not the build button: '
    + p.slot.innerHTML.slice(0, 120));
  await p.tick();   // → register: a build this page started is registered with no click
  assert.strictEqual(posts(p, '/api/compose-build/register').length, 1);
  assert.deepStrictEqual(posts(p, '/api/compose-build/register')[0].body, { commit: NEW });
  while (p.timers.length && !p.slot.innerHTML.includes('compose-build-run')) await p.tick();
  assert.ok(p.slot.innerHTML.includes('▶ Run on compose-api · viva-biogears@3'), p.slot.innerHTML.slice(0, 160));
  assert.strictEqual(posts(p, '/api/compose-build/register').length, 1, 'registered once');
  assert.strictEqual(p.timers.length, 0, 'polling stops when ready');

  // Falsifies: an administrator merely opening the workbench on a commit built elsewhere (main's push, a colleague's
  // branch) makes a permanent production version with no click. It is offered, and made only on the click.
  p = page([{ commit: OLD, phase: 'register', can_register: true, dirty: false, image: { ref: 'ghcr.io/o/i@sha256:cd' },
              stages: STAGES(['done', 'done', 'done', 'active', 'pending']), message: 'ready to register' }]);
  p.CB.apply(PF(OLD, { build: { available: true, reason: null, dirty: false } }));
  await flush();
  assert.strictEqual(posts(p, '/api/compose-build/register').length, 0, 'never on page load');
  assert.ok(p.slot.innerHTML.includes('data-action="compose-build-register"'), p.slot.innerHTML.slice(0, 160));
  await p.click('compose-build-register');
  assert.strictEqual(posts(p, '/api/compose-build/register').length, 1);

  // Falsifies: a failed registration is posted again by every poll, or its error is shown on another commit's build.
  p = page([
    { commit: NEW, phase: 'register', can_register: true, dirty: false, stages: STAGES(['done', 'done', 'done', 'active', 'pending']) },
  ], { register: { status: 502, body: { error: 'compose-api failed' } } });
  p.CB.apply(PF(OLD));
  await flush();
  await p.click('compose-build-start');   // this page starts NEW, whose status says register → one automatic try
  for (let i = 0; i < 3; i++) await p.tick();
  assert.strictEqual(posts(p, '/api/compose-build/register').length, 1, 'a failure waits for a click');
  assert.ok(p.slot.innerHTML.includes('registering failed') && p.slot.innerHTML.includes('compose-build-register'));
  const other = p.CB.view(PF(NEW), { commit: 'c'.repeat(40), phase: 'building', stages: [], dirty: false },
    { started: { ['c'.repeat(40)]: true }, registerError: { commit: NEW, text: 'compose-api failed' } });
  assert.strictEqual(other.kind, 'progress', 'another commit is not shown the old error');

  // Falsifies: a GitHub refusal (403: no access, a rate limit) is polled every 10 s forever; a 5xx is not retried, or
  // is retried at a fixed rate instead of backing off.
  p = page([{ __http: 403, error: 'GitHub answered 403', reason: 'github-forbidden' }]);
  p.CB.apply(PF(OLD));
  await flush();
  assert.strictEqual(p.timers.length, 0, 'a refusal stops the polling');
  p = page([{ __http: 502, error: 'GitHub could not be reached', reason: 'github-unreachable' }]);
  p.CB.apply(PF(OLD));
  await flush();
  const delays = [];
  for (let i = 0; i < 4; i++) { delays.push(p.timers[0] && p.timers[0].ms); await p.tick(); }
  assert.deepStrictEqual(delays, [10000, 20000, 40000, 80000], 'a failing server is asked again, backing off');

  // Falsifies (found live, 2026-12-01): an error body carrying `phase: "error"` (the compose-api sign-in's credential
  // store busy for a moment) was read as a phase, so polling stopped silently in the middle of a build and the card
  // lost its progress. Mid-build, a 503 keeps the last real status and is asked again.
  p = page([
    { commit: OLD, phase: 'building', dirty: false, message: 'step 4', stages: STAGES(['done', 'active', 'pending', 'pending', 'pending']) },
    { __http: 503, phase: 'error', reason: 'credential-store-busy', error: 'the sign-in could not be read just now' },
    { commit: OLD, phase: 'building', dirty: false, message: 'step 5', stages: STAGES(['done', 'active', 'pending', 'pending', 'pending']) },
  ]);
  p.CB.apply(PF(OLD, { build: { available: true, reason: null, dirty: false } }));
  await flush();
  assert.ok(p.slot.innerHTML.includes('compose-build-track'));
  await p.tick();   // the 503
  assert.ok(p.slot.innerHTML.includes('compose-build-track'), 'the card keeps the build: ' + p.slot.innerHTML.slice(0, 100));
  assert.strictEqual(p.timers.length, 1, 'and asks again');
  await p.tick();
  assert.ok(p.slot.innerHTML.includes('compose-build-track'));

  console.log('test_compose_build_flow.js: all assertions passed');
})().catch((e) => { console.error(e); process.exit(1); });
