// tests/js/test_compose_build.js — run with: node tests/js/test_compose_build.js
// "Commit and build" on the composite card (static/compose-build.js): the real file's decisions and markup,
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
  phase: 'idle', stages: STAGES(['done', 'pending', 'pending', 'pending', 'pending']), timed: 'build',
  environment_version: null, retry: null, message: 'nothing is built for this commit yet' }, over);
const DIRTY = PF({ build: { available: true, reason: null, dirty: true } });

// Falsifies: the control shows where building does not apply (local runs, no image workflow, a published bundle with
// no readiness check, read-only mode, where its POST routes do not exist).
assert.strictEqual(CB.view(null, null).kind, 'hidden');
assert.strictEqual(CB.view({ target: 'local', ok: true }, null).kind, 'hidden');
assert.strictEqual(CB.view(PF({ build: { available: false, reason: 'no-image-workflow' } }), null).kind, 'hidden');
assert.strictEqual(CB.view(PF(), ST({}), { readonly: true }).kind, 'hidden');

// Falsifies: nothing built offers anything but the build.
assert.deepStrictEqual([CB.view(PF(), ST({})).kind, CB.view(PF(), ST({})).label], ['build', '⬆ Commit and build']);

// Falsifies: a running build is not shown as progress.
const building = ST({ phase: 'building', stages: STAGES(['done', 'active', 'pending', 'pending', 'pending']),
  message: 'Compose image: step 4 of 14 (Build (linux/amd64))',
  build: { url: 'https://github.com/x/y/actions/runs/1', started_at: '2026-11-30T22:34:00Z' }, typical_ms: 603000 });
assert.deepStrictEqual([CB.view(PF(), building).kind, CB.view(PF(), building).url],
  ['progress', 'https://github.com/x/y/actions/runs/1']);

// Falsifies: Run remotely does not become clickable once compose-api says the version is ready, or names another one;
// and before the status is read, the readiness check's own answer (HEAD's version) already enables it.
const ready = ST({ phase: 'ready', environment_version: 3, stages: STAGES(['done', 'done', 'done', 'done', 'done']) });
assert.deepStrictEqual([CB.view(PF(), ready).kind, CB.view(PF(), ready).run.enabled, CB.view(PF(), ready).run.version],
  ['ready', true, 3]);
assert.ok(CB.view(PF(), ready).run.title.includes('viva-biogears@3'), CB.view(PF(), ready).run.title);
assert.deepStrictEqual([CB.view(PF({ environment_version: 3 }), null).run.enabled,
  CB.view(PF({ environment_version: 3 }), null).run.version], [true, 3]);

// Falsifies (Alex, 2026-12-02: "a button called something like 'run remotely' that is disabled and grayed out until that
// progress bar completes"): Run remotely is missing, or clickable, before HEAD's version is ready; or it is disabled
// without saying why. Commit and build is offered only where building would do something.
const views = {
  build: CB.view(PF(), ST({})),
  dirty: CB.view(DIRTY, null),
  progress: CB.view(PF(), building),
  register: CB.view(PF(), ST({ phase: 'register', image: { ref: 'ghcr.io/o/i@sha256:ef' } })),
  registering: CB.view(PF(), ST({ phase: 'registering', message: 'viva-biogears@3 is building' })),
  'needs-admin': CB.view(PF(), ST({ phase: 'needs-admin', image: { ref: 'ghcr.io/o/i@sha256:ab' } })),
  failed: CB.view(PF(), ST({ phase: 'failed', retry: 'start', message: 'Compose image failure: Build' })),
  blocked: CB.view(PF(), { error: 'sign in', reason: 'github-unauthenticated' }),
};
for (const [name, v] of Object.entries(views)) {
  assert.ok(v.run && v.run.enabled === false && v.run.title, name + ': ' + JSON.stringify(v.run));
  const html = CB.markup(v, false);
  const run = html.match(/<button[^>]*data-action="compose-build-run"[^>]*>/);
  assert.ok(run && /\sdisabled[\s>]/.test(run[0]), name + ': the run button is greyed out: ' + (run && run[0]));
  assert.ok(html.includes('title="' + v.run.title.replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;') + '"'), name + ': its reason is its tooltip');
}
assert.ok(views.dirty.run.title.includes('Uncommitted changes'), views.dirty.run.title);
assert.ok(views.progress.run.title.includes('Waiting for the build: Compose image: step 4 of 14'), views.progress.run.title);
assert.ok(views['needs-admin'].run.title.includes('ghcr.io/o/i@sha256:ab'), views['needs-admin'].run.title);
assert.deepStrictEqual(['build', 'dirty', 'failed', 'blocked'].map((k) => views[k].start.enabled), [true, true, true, true]);
assert.deepStrictEqual(['progress', 'register', 'registering', 'needs-admin'].map((k) => views[k].start.enabled),
  [false, false, false, false]);
assert.strictEqual(CB.view(PF(), ready).start.enabled, false, 'nothing to build: HEAD is built and clean');
assert.strictEqual(CB.view(PF(), ST({ phase: 'failed', retry: null, message: 'retired' })).start.enabled, false);
const readyHtml = CB.markup(CB.view(PF(), ready), false);
const runReady = readyHtml.match(/<button[^>]*data-action="compose-build-run"[^>]*>/)[0];
assert.ok(!/\sdisabled[\s>]/.test(runReady), runReady);
assert.ok(readyHtml.indexOf('compose-build-start') < readyHtml.indexOf('compose-build-track')
  && readyHtml.indexOf('compose-build-track') < readyHtml.indexOf('compose-build-run'),
  'Commit and build, then the bar, then Run remotely');

// Falsifies: compose-api refusing this environment's user versions (403: administrators only) reads as a failure to
// retry, instead of who can register it and the image to give them; or the refusal outlives the status it answered
// (an administrator registers the image: the card must show compose-api's version building, then ready).
const refused = CB.view(PF(), ST({ phase: 'register', image: { ref: 'ghcr.io/o/i@sha256:ab' } }),
  { started: { [COMMIT]: true }, registerError: { commit: COMMIT, reason: 'needs-admin',
    text: 'compose-api takes versions of viva-biogears from environment administrators only' } });
assert.deepStrictEqual([refused.kind, refused.image, refused.run.enabled], ['needs-admin', 'ghcr.io/o/i@sha256:ab', false]);
assert.ok(refused.title.includes('administrators only'), refused.title);
const movedOn = CB.view(PF(), ST({ phase: 'registering', message: 'viva-biogears@4 is building' }),
  { started: { [COMMIT]: true }, registerError: { commit: COMMIT, reason: 'needs-admin', text: 'administrators only' } });
assert.deepStrictEqual([movedOn.kind, movedOn.label], ['progress', 'viva-biogears@4 is building']);

// Falsifies (review): Run remotely greyed out as "nothing is built" when HEAD's version is ready and only the build
// status was refused (GitHub signed out or limiting, a sign-in busy for a moment): the readiness check's version runs.
const refusedStatus = CB.view(PF({ environment_version: 3 }), { error: 'sign in', reason: 'github-unauthenticated' });
assert.deepStrictEqual([refusedStatus.kind, refusedStatus.run.enabled, refusedStatus.run.version], ['ready', true, 3]);
assert.strictEqual(CB.view(PF({ environment_version: 3, build: { available: true, reason: null, dirty: true } }),
  { error: 'sign in', reason: 'github-unauthenticated' }).run.enabled, false, 'dirty: still no run');

// Falsifies (review): this page's commit X stays "ready" after HEAD moves on to Y outside the page. Its status is
// trusted ahead of the readiness check only while that check still names the HEAD X was made from.
const OLD_HEAD = 'c'.repeat(40);
const lag = { started: { [COMMIT]: true }, from: { [COMMIT]: OLD_HEAD } };
assert.strictEqual(CB.view(PF({ head: OLD_HEAD }), ready, lag).run.enabled, true, 'the check has not caught up yet');
const movedHead = CB.view(PF({ head: 'd'.repeat(40) }), ready, lag);
assert.deepStrictEqual([movedHead.kind, movedHead.run.enabled], ['build', false]);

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
  retry: 'register', run: { enabled: false, title: '"><img src=y>' } }, false);
assert.ok(!evil.includes('<img src=y>'), evil);
assert.ok(!evil.includes('<img') && !evil.includes('"><script>'), evil);
assert.ok(evil.includes('data-action="compose-build-register"'));
const enabledButton = (html, action) => {
  const m = html.match(new RegExp('<button[^>]*data-action="' + action + '"[^>]*>'));
  return !!m && !/\sdisabled[\s>]/.test(m[0]);
};
const failedStart = CB.view(PF(), ST({ phase: 'failed', retry: 'start', message: 'x' }));
assert.ok(enabledButton(CB.markup(failedStart), 'compose-build-start'), 'a failed build is built again by Commit and build');
const failedNone = CB.markup(CB.view(PF(), ST({ phase: 'failed', retry: null, message: 'x' })));
assert.ok(!failedNone.includes('compose-build-register') && !enabledButton(failedNone, 'compose-build-start'), failedNone);
assert.ok(!enabledButton(CB.markup({ kind: 'ready', label: '▶ Run', title: 't' }), 'compose-build-run'),
  'a view without its run part never enables the run');
assert.ok(!enabledButton(CB.markup(CB.view(PF(), ST({})), true), 'compose-build-start'), 'busy: committing');
assert.ok(CB.markup(CB.view(PF(), ST({})), true).includes('Committing…'));
assert.strictEqual(CB.markup({ kind: 'hidden' }), '');
assert.ok(CB.markup({ kind: 'needs-admin', label: 'l', title: '<b>', image: '<x>' }).includes('&lt;x&gt;'));

// Falsifies: the bar is not the server's stages, the stage the server times is not paced by the last real build (or
// a stage it does not time is), or the note (server text) is not escaped before ProgressTrack inserts it as HTML.
const model = CB.progressModel(Object.assign({}, building, { message: '<b>step</b>' }));
assert.deepStrictEqual([model.done, model.active, model.failed], [['pushed'], 'build', null]);
assert.deepStrictEqual(model.soft, { startedAt: Date.parse('2026-11-30T22:34:00Z'), typicalMs: 603000, cap: 0.9 });
const otherRoute = CB.progressModel(Object.assign({}, building, { timed: 'locking',
  stages: [{ key: 'pushed', label: 'Pushed', state: 'done' }, { key: 'locking', label: 'Locking', state: 'active' },
           { key: 'build', label: 'Building', state: 'pending' }] }));
assert.deepStrictEqual([otherRoute.active, otherRoute.soft && otherRoute.soft.typicalMs], ['locking', 603000]);
assert.strictEqual(CB.progressModel(Object.assign({}, building, { timed: null })).soft, undefined);
assert.strictEqual(model.note, '&lt;b&gt;step&lt;/b&gt;');
const html = PT.html(model, Date.parse('2026-11-30T22:39:00Z'));
assert.ok(html.includes('ptrack-seg-done') && html.includes('ptrack-seg-active'), html);
assert.ok(!html.includes('<b>step</b>'));
// A failed stage draws as failed, and never reaches 100% on its own.
const failedModel = CB.progressModel(ST({ phase: 'failed', stages: STAGES(['done', 'failed', 'pending', 'pending', 'pending']) }));
assert.strictEqual(failedModel.failed, 'build');
assert.ok(PT.stageFraction(failedModel, Date.now()) < 1);

console.log('test_compose_build.js: all assertions passed');
