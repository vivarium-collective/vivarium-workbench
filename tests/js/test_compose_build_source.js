// tests/js/test_compose_build_source.js — run with: node tests/js/test_compose_build_source.js
// "Commit and build" for an entry compose-api builds from source (static/compose-build.js; lib/compose_build.py's
// source route, tested with the real server answers in test_compose_build_source.py, which also hands them to this
// file's page code through tests/js/_compose_build_bridge.js). Each case names what it falsifies.
const assert = require('assert');
const path = require('path');

const CB = require(path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'compose-build.js'));

const COMMIT = 'a'.repeat(40);
// The readiness check of an entry compose-api builds from source, as lib/remote_run_compose.py answers it: no environment
// of its own until a version of HEAD is ready (the run then names none), the build card's `head` and `build`.
const PF = (over, build) => Object.assign({ target: 'deployment', ok: true, reason: 'inferred', environment: null,
  head: COMMIT, signed_in: true,
  build: Object.assign({ available: true, reason: null, route: 'source', dirty: false }, build) }, over);
// ... and once a ready version of HEAD exists.
const BUILT = { reason: 'environment', environment: 'mash-66ce760a00', environment_version: 3 };
const STAGES = (states) => ['pushed', 'locking', 'building', 'compliance', 'ready'].map((key, i) => (
  { key, label: key, state: states[i] }));
const ST = (over) => Object.assign({ commit: COMMIT, branch: 'feature', route: 'source', environment: 'mash-66ce760a00',
  phase: 'idle', stages: STAGES(['done', 'pending', 'pending', 'pending', 'pending']), timed: null,
  environment_version: null, retry: null, message: 'nothing is built for this commit yet', dirty: false }, over);

// Falsifies: a source-built workspace's card is hidden for lack of an image workflow (it has none and needs none).
assert.notStrictEqual(CB.view(PF(), ST({})).kind, 'hidden');
assert.deepStrictEqual([CB.view(PF(), ST({})).kind, CB.view(PF(), ST({})).start.enabled], ['build', true]);
assert.ok(CB.view(PF(), ST({})).title.includes('of your own'), CB.view(PF(), ST({})).title);

// Falsifies: a signed-out caller is offered a build that cannot be made, with no word on signing in; or a version that
// already runs HEAD is greyed out for lack of a sign-in.
const out = CB.view(PF({ signed_in: false }), null);
assert.deepStrictEqual([out.kind, out.start.enabled], ['blocked', true]);
assert.ok(out.title.startsWith('Sign in to compose-api'), out.title);
assert.strictEqual(CB.view(PF(Object.assign({ signed_in: false }, BUILT)), null).kind, 'ready');

// Falsifies: a caller compose-api's check already refused (no builder role, a private entry) is offered a click that
// would only commit here and be refused, or is not told why in compose-api's words; or a refused check of another
// commit, or one that accepted, greys the button out; or a version that already runs HEAD is greyed out by it.
const refusedCheck = { would_build: false, reason: 'forbidden', error: 'this account is not an environment builder there' };
const refused = CB.view(PF(), ST({ check: refusedCheck }));
assert.deepStrictEqual([refused.kind, refused.start.enabled, refused.run.enabled], ['blocked', false, false]);
assert.ok(refused.title.endsWith('this account is not an environment builder there'), refused.title);
assert.strictEqual(refused.start.title, refused.title);
assert.deepStrictEqual([CB.view(PF(), ST({ check: { would_build: true } })).kind,
  CB.view(PF(), ST({ check: { would_build: true } })).start.enabled], ['build', true]);
assert.strictEqual(CB.view(PF(), ST({ check: refusedCheck, commit: 'b'.repeat(40) })).kind, 'build');
assert.strictEqual(CB.view(PF(BUILT), ST({ check: refusedCheck })).kind, 'ready');

// Falsifies: a build going is not progress (with the source stages), a ready version is not runnable under its own
// number, or a failure a person may start again offers no retry.
const building = ST({ phase: 'building', stages: STAGES(['done', 'done', 'active', 'pending', 'pending']),
  message: 'mash-66ce760a00@3: compose-api is building the image' });
const progress = CB.view(PF(), building);
assert.deepStrictEqual([progress.kind, progress.label], ['progress', 'mash-66ce760a00@3: compose-api is building the image']);
assert.deepStrictEqual(CB.progressModel(building).stages.map((s) => s.key),
  ['pushed', 'locking', 'building', 'compliance', 'ready']);
assert.strictEqual(CB.progressModel(building).active, 'building');
const ready = CB.view(PF(), ST({ phase: 'ready', environment_version: 3,
  stages: STAGES(['done', 'done', 'done', 'done', 'done']) }));
assert.deepStrictEqual([ready.kind, ready.run.enabled, ready.run.version, ready.start.enabled], ['ready', true, 3, false]);
// the readiness check names no environment yet: the version's is the status's
assert.ok(ready.run.title.includes('mash-66ce760a00@3') && !ready.run.title.includes('null'), ready.run.title);
assert.ok(ready.start.title.includes('mash-66ce760a00@3') && !ready.start.title.includes('null'), ready.start.title);
const failed = CB.view(PF(), ST({ phase: 'failed', retry: 'start', message: 'compose-api could not make it ready: boom' }));
assert.deepStrictEqual([failed.kind, failed.retry, failed.start.enabled, failed.run.enabled], ['failed', 'start', true, false]);

// Falsifies: uncommitted changes, with no environment named by the readiness check yet, are described as running in
// 'null' (or in an environment the check did not name): ▶ Run then uses whatever compose-api chooses.
const dirty = CB.view(PF({}, { dirty: true }), ST({ dirty: true }));
assert.deepStrictEqual([dirty.kind, dirty.start.enabled], ['build', true]);
assert.ok(dirty.title.includes('▶ Run uses the environment compose-api chooses (not these changes)') && !dirty.title.includes('null'),
  dirty.title);

// Falsifies: the confirmation leaves out the Git LFS warnings (the build has no LFS), shows them for the image route
// (whose CI may fetch LFS), or says 'image' on the source route.
const changes = { branch: 'feature', workstream: true, changed: ['model.py'], nested: [],
  lfs: { pointers: ['a.gz'], will_store_pointer: [], warnings: ['These tracked files are Git LFS pointers: a.gz.'] } };
const source = CB.confirmText(changes, 'source');
assert.ok(source.includes('⚠ These tracked files are Git LFS pointers: a.gz.'), source);
assert.ok(source.startsWith('Commit these changes to feature, push, and have compose-api build that commit? '
  + '(compose-api is asked first: if it would not build it, the commit stays here, unpushed.)'), source);
assert.ok(source.endsWith('\n\nCommit message:') && source.includes('model.py'), source);
const image = CB.confirmText(changes, 'image');
assert.ok(!image.includes('⚠') && image.includes('build them for compose-api'), image);
assert.ok(!CB.confirmText(Object.assign({}, changes, { lfs: { warnings: [] } }), 'source').includes('⚠'));
assert.ok(!CB.confirmText({ branch: 'feature', changed: [] }, 'source').includes('⚠'), 'a body with no lfs key');

// Falsifies: the toast says an image build started for a version, or hides that the commit's version already existed.
const started = { commit: COMMIT, branch: 'feature', environment: 'mash-66ce760a00', number: 3, state: 'building' };
assert.strictEqual(CB.startedText(Object.assign({ dispatched: true }, started), 'source'),
  'Committed aaaaaaa to feature; compose-api is building mash-66ce760a00@3');
assert.strictEqual(CB.startedText(Object.assign({ dispatched: false }, started), 'source'),
  'Committed aaaaaaa to feature; mash-66ce760a00@3 already builds this commit (building)');
assert.strictEqual(CB.startedText({ commit: COMMIT, branch: 'feature', dispatched: true }, 'image'),
  'Committed aaaaaaa to feature; the image build started');

// Falsifies: uncommitted studies/investigations (no file a build installs) on top of a version that runs the code are
// offered "Commit and build" (a build nobody needs); or code changes, or no version to ride, are offered a plain Commit.
const commitOnly = (build, over) => CB.view(PF(Object.assign({}, BUILT, over), Object.assign({ dirty: true }, build)), null);
const studyOnly = commitOnly({ needs_build: false });
assert.deepStrictEqual([studyOnly.kind, studyOnly.commitOnly, studyOnly.start.enabled], ['build', true, true]);
assert.ok(CB.markup(studyOnly, false).includes('>⬆ Commit<') && !CB.markup(studyOnly, false).includes('Commit and build'));
assert.ok(studyOnly.start.title.includes('no build is made') && studyOnly.start.title.includes('mash-66ce760a00@3'));
assert.strictEqual(commitOnly({ needs_build: true }).commitOnly, false);
assert.strictEqual(commitOnly({}).commitOnly, false, 'needs_build unknown: a build');
assert.strictEqual(commitOnly({ needs_build: false }, { environment_version: null }).commitOnly, false);
assert.ok(CB.markup(commitOnly({ needs_build: true }), false).includes('⬆ Commit and build'));

// Falsifies: the study page's slot (data-no-run) draws a second Run remotely button beside the page's own run bar;
// or the card's slot loses its.
assert.ok(!CB.markup(studyOnly, false, true).includes('compose-build-run'));
assert.ok(CB.markup(studyOnly, false, false).includes('compose-build-run'));
assert.ok(CB.markup(studyOnly, false, true).includes('compose-build-start'));

// Falsifies: the confirmation for a commit with no build still says a build follows; or the toast says one started.
const cText = CB.confirmText({ branch: 'feature', changed: ['studies/s1/study.yaml'], build_inputs: [] }, 'source', true);
assert.ok(cText.includes('nothing is built') && !cText.includes('have compose-api build'), cText);
assert.strictEqual(CB.startedText({ commit: COMMIT, branch: 'feature', environment: 'mash-66ce760a00', number: 3,
  state: 'ready', dispatched: false, build: false }, 'source'),
  'Committed aaaaaaa to feature; nothing was built: mash-66ce760a00@3 runs it (only studies and investigations changed)');

// Falsifies: a status that is ready because an earlier build runs this commit hides that, or says it was built from it.
const viaAncestor = CB.view(PF(BUILT), ST({ phase: 'ready', environment_version: 3, version: { number: 3 },
  message: 'mash-66ce760a00@3 runs this commit: only studies and investigations changed since its build (bbbbbbb)',
  stages: STAGES(['done', 'done', 'done', 'done', 'done']) }));
assert.ok(viaAncestor.title.includes('only studies and investigations changed') && !viaAncestor.title.includes('built from'),
  viaAncestor.title);

// Falsifies: at the registry's pin (no version of the workspace, `build.at_pin`) a study edit is offered Commit and build;
// or a code edit there, or an edit away from the pin with no version, is offered a plain Commit; or the toast names a
// version that does not exist.
const pinned = (build) => CB.view(PF({}, Object.assign({ dirty: true }, build)), null);
assert.strictEqual(pinned({ needs_build: false, at_pin: true }).commitOnly, true);
assert.ok(pinned({ needs_build: false, at_pin: true }).start.title.includes('registry\'s pinned commit'));
assert.strictEqual(pinned({ needs_build: true, at_pin: true }).commitOnly, false);
assert.strictEqual(pinned({ needs_build: false }).commitOnly, false);
assert.strictEqual(CB.startedText({ commit: COMMIT, branch: 'feature', environment: null, number: null, state: null,
  dispatched: false, build: false, at_pin: true }, 'source'),
  'Committed aaaaaaa to feature; nothing was built: runs use the registry\'s pinned code (only studies and investigations changed)');

// Falsifies: at the registry's pin (clean, no version of the workspace) the card invites a build nobody needs, or shows
// the status "nothing is built for this commit yet" as a build in flight after a Commit made on this page.
const atPin = PF({}, { at_pin: true });
const idleStarted = ST({ phase: 'idle', message: 'nothing is built for this commit yet' });
const pinnedView = CB.view(atPin, idleStarted, { started: { [COMMIT]: true } });
assert.deepStrictEqual([pinnedView.kind, pinnedView.pinned, pinnedView.start.enabled, pinnedView.run.enabled],
  ['ready', true, false, false]);
assert.ok(pinnedView.title.includes('registry pins') && !CB.markup(pinnedView, false).includes('nothing is built'));
assert.strictEqual(CB.view(PF({}, { at_pin: true, dirty: true, needs_build: false }), null).commitOnly, true,
  'a dirty study edit at the pin is still a plain Commit');

console.log('test_compose_build_source.js: all assertions passed');
