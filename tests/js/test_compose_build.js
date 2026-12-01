// tests/js/test_compose_build.js — run with: node tests/js/test_compose_build.js
// "Commit changes and build" on the composite card (static/compose-build.js): the real file's decisions and markup,
// from the readiness check and the build status the server answers (lib/compose_build.py, tested in
// test_compose_build.py and test_backend_dispatch_compose.py). Each case names what it falsifies.
const assert = require('assert');
const path = require('path');

const CB = require(path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'compose-build.js'));
const PT = require(path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'progress-track.js'));

const COMMIT = 'fe771848f25b54fd154f6569ebed5036b9b7b3e7';
const PF = (over) => Object.assign({ target: 'deployment', ok: true, environment: 'viva-biogears', head: COMMIT,
  environment_version: null, build: { available: true, reason: null, dirty: false } }, over);
const STAGES = (states) => ['pushed', 'build', 'image', 'registered', 'ready'].map((key, i) => (
  { key, label: key, state: states[i] }));
const ST = (over) => Object.assign({ commit: COMMIT, branch: 'feature', environment: 'viva-biogears', changed: [],
  phase: 'idle', stages: STAGES(['done', 'pending', 'pending', 'pending', 'pending']), environment_version: null,
  retry: null, message: 'nothing is built for this commit yet' }, over);
const DIRTY = PF({ build: { available: true, reason: null, dirty: true } });

// Falsifies: the control shows where building does not apply (local runs, no image workflow, a published bundle with
// no readiness check, read-only mode, where its POST routes do not exist).
assert.strictEqual(CB.view(null, null).kind, 'hidden');
assert.strictEqual(CB.view({ target: 'local', ok: true }, null).kind, 'hidden');
assert.strictEqual(CB.view(PF({ build: { available: false, reason: 'no-image-workflow' } }), null).kind, 'hidden');
assert.strictEqual(CB.view(PF(), ST({}), { readonly: true }).kind, 'hidden');

// Falsifies: nothing built offers anything but the build.
assert.deepStrictEqual([CB.view(PF(), ST({})).kind, CB.view(PF(), ST({})).label], ['build', '⬆ Commit changes and build']);

// Falsifies: a running build is not shown as progress.
const building = ST({ phase: 'building', stages: STAGES(['done', 'active', 'pending', 'pending', 'pending']),
  message: 'Compose image: step 4 of 14 (Build (linux/amd64))',
  build: { url: 'https://github.com/x/y/actions/runs/1', started_at: '2026-11-30T22:34:00Z' }, typical_ms: 603000 });
assert.deepStrictEqual([CB.view(PF(), building).kind, CB.view(PF(), building).url],
  ['progress', 'https://github.com/x/y/actions/runs/1']);

// Falsifies: the button does not turn into the run once compose-api says the version is ready, or names another one;
// and before the status is read, the readiness check's own answer (HEAD's version) already shows it.
const ready = ST({ phase: 'ready', environment_version: 3, stages: STAGES(['done', 'done', 'done', 'done', 'done']) });
assert.deepStrictEqual([CB.view(PF(), ready).kind, CB.view(PF(), ready).label],
  ['ready', '▶ Run on compose-api · viva-biogears@3']);
assert.strictEqual(CB.view(PF({ environment_version: 3 }), null).label, '▶ Run on compose-api · viva-biogears@3');

// Falsifies: a stale "ready" stays after the checkout moves on. Uncommitted changes come from each readiness check
// (never the last poll), and a status about another commit than HEAD is not trusted.
const vd = CB.view(PF({ environment_version: 3, build: { available: true, reason: null, dirty: true } }), ready);
assert.strictEqual(vd.kind, 'build');
assert.ok(vd.title.includes('viva-biogears@3 (HEAD, without them)'), vd.title);
assert.strictEqual(CB.view(PF({ head: 'a'.repeat(40) }), ready).kind, 'build');
assert.strictEqual(CB.view(DIRTY, null).kind, 'build');

// Falsifies: a person who cannot register is not told so (with the image to hand an administrator), a failure loses
// its link or offers a retry that cannot help, or a refusal (GitHub signed out, main) is not explained.
const admin = CB.view(PF(), ST({ phase: 'needs-admin', image: { ref: 'ghcr.io/o/i@sha256:ab' },
  message: 'registering … needs a compose-api environment administrator' }));
assert.deepStrictEqual([admin.kind, admin.image], ['needs-admin', 'ghcr.io/o/i@sha256:ab']);
const failed = CB.view(PF(), ST({ phase: 'failed', retry: 'start', message: 'Compose image failure: Build',
  build: { url: 'https://run', failed_url: 'https://job' } }));
assert.deepStrictEqual([failed.kind, failed.url, failed.retry], ['failed', 'https://job', 'start']);
assert.strictEqual(CB.view(PF(), ST({ phase: 'failed', retry: null, message: 'retired' })).retry, null);
assert.strictEqual(CB.view(PF(), { error: 'sign in', reason: 'github-unauthenticated' }).title,
  'Sign in to GitHub (GitHub panel) to build');
assert.ok(CB.view(PF(), { error: 'x', reason: 'protected-branch', branch: 'main' }).title.includes('never on main'));
// A registration that failed waits for a click (it is never re-posted by the poll), and only on its own commit.
const regFailed = CB.view(PF(), ST({ phase: 'register' }),
  { started: { [COMMIT]: true }, registerError: { commit: COMMIT, text: 'HTTP 502' } });
assert.deepStrictEqual([regFailed.kind, regFailed.retry], ['failed', 'register']);
// A commit built elsewhere (not started on this page) is offered for registration, never registered by itself.
const offered = CB.view(PF(), ST({ phase: 'register', image: { ref: 'ghcr.io/o/i@sha256:ef' } }));
assert.deepStrictEqual([offered.kind, offered.image], ['register', 'ghcr.io/o/i@sha256:ef']);
assert.ok(CB.markup(offered).includes('data-action="compose-build-register"'));
// Other CI runs on the commit are listed (never a gate), escaped.
const withCi = CB.markup(CB.view(PF(), ST({ phase: 'ready', environment_version: 3,
  ci: [{ name: 'tests <x>', conclusion: 'failure', url: 'https://ci', builds_image: false },
       { name: 'Compose image', conclusion: 'success', builds_image: true }] })));
assert.ok(withCi.includes('Other CI:') && withCi.includes('✗ tests &lt;x&gt;') && !withCi.includes('Compose image</a>'), withCi);

// Falsifies: the markup lets server text in as HTML, or the retry button does another action than the failure needs.
const evil = CB.markup({ kind: 'failed', label: '✗ <img src=x onerror=alert(1)>', url: 'https://x/"><script>',
  retry: 'register' }, false);
assert.ok(!evil.includes('<img') && !evil.includes('"><script>'), evil);
assert.ok(evil.includes('data-action="compose-build-register"'));
assert.ok(CB.markup({ kind: 'failed', label: 'x', retry: 'start' }).includes('data-action="compose-build-start"'));
assert.ok(!CB.markup({ kind: 'failed', label: 'x', retry: null }).includes('data-action'));
assert.ok(CB.markup({ kind: 'ready', label: '▶ Run', title: 't' }).includes('data-action="compose-build-run"'));
assert.ok(CB.markup({ kind: 'build', label: 'b', title: 't' }, true).includes('disabled'));
assert.strictEqual(CB.markup({ kind: 'hidden' }), '');
assert.ok(CB.markup({ kind: 'needs-admin', label: 'l', title: '<b>', image: '<x>' }).includes('&lt;x&gt;'));

// Falsifies: the bar is not the server's stages, the build stage's fill is not paced by the last real build, or the
// note (server text) is not escaped before ProgressTrack inserts it as HTML.
const model = CB.progressModel(Object.assign({}, building, { message: '<b>step</b>' }));
assert.deepStrictEqual([model.done, model.active, model.failed], [['pushed'], 'build', null]);
assert.deepStrictEqual(model.soft, { startedAt: Date.parse('2026-11-30T22:34:00Z'), typicalMs: 603000, cap: 0.9 });
assert.strictEqual(model.note, '&lt;b&gt;step&lt;/b&gt;');
const html = PT.html(model, Date.parse('2026-11-30T22:39:00Z'));
assert.ok(html.includes('ptrack-seg-done') && html.includes('ptrack-seg-active'), html);
assert.ok(!html.includes('<b>step</b>'));
// A failed stage draws as failed, and never reaches 100% on its own.
const failedModel = CB.progressModel(ST({ phase: 'failed', stages: STAGES(['done', 'failed', 'pending', 'pending', 'pending']) }));
assert.strictEqual(failedModel.failed, 'build');
assert.ok(PT.stageFraction(failedModel, Date.now()) < 1);

console.log('test_compose_build.js: all assertions passed');
