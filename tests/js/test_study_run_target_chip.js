// tests/js/test_study_run_target_chip.js — run with: node tests/js/test_study_run_target_chip.js
//
// One run-target control for the composite cards and the study page: the study page draws the card's own chip
// (composite-card.js `_runTargetChipHtml`), not a copy, and every study launch states the target the chip shows
// (`_expectedRunTarget`, sent as `run_target`; the server refuses a launch whose runs no longer go there). The real
// functions are lifted out of their IIFEs and executed, as test_run_target_badge.js does.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const STATIC = path.join(__dirname, '..', '..', 'vivarium_workbench', 'static');
const CARD = fs.readFileSync(path.join(STATIC, 'composite-card.js'), 'utf8');
const STUDY = fs.readFileSync(path.join(STATIC, 'study-detail.js'), 'utf8');

function extract(src, name) {
  const start = src.indexOf('function ' + name + '(');
  assert.ok(start !== -1, name + ' not found');
  let depth = 0, i = src.indexOf('{', start);
  for (; i < src.length; i++) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}' && --depth === 0) break;
  }
  return src.slice(start, i + 1);
}

// eslint-disable-next-line no-new-func
const chipHtml = new Function(extract(CARD, '_esc') + '\n' + extract(CARD, '_runTargetChipHtml') +
  '\nreturn _runTargetChipHtml;')();

// The card draws its chip through the same function (no second copy of the markup to drift).
assert.ok(CARD.includes("_runTargetChipHtml(c.id) +"), 'the composite card renders its chip with _runTargetChipHtml');
assert.strictEqual((CARD.match(/class="pcard-runtarget"/g) || []).length, 1, 'one chip markup in composite-card.js');

const withId = chipHtml('pkg.composites.cell"<x>');
assert.ok(withId.includes('class="pcard-runtarget" data-role="runtarget" data-composite="pkg.composites.cell&quot;&lt;x&gt;"'),
  'the chip carries the composite, escaped: ' + withId);
assert.ok(withId.includes('class="pcard-signin" data-role="signin"'), 'with its sign-in offer');
assert.ok(!chipHtml('').includes('data-composite'), 'no composite -> the workspace answer only');

// The study page mounts that chip at the head of its launch bar and asks for the preflight; never in a snapshot.
function mount({ snapshot, composite }) {
  const inserted = [];
  let refreshed = 0;
  const host = {
    firstChild: 'steps',
    getAttribute: (k) => (k === 'data-composite' ? composite : null),
    insertBefore: (el, before) => inserted.push([el, before]),
  };
  const document = { getElementById: (id) => (id === 'sim-run-actions' ? host : null),
                     createElement: () => ({}) };
  const window = { _runTargetChipHtml: chipHtml, _refreshRunTargetBadges: () => { refreshed += 1; } };
  window.parent = window;  // opened on its own
  // eslint-disable-next-line no-new-func
  new Function('document', 'window', '_isSnapshot',
    extract(STUDY, '_shareTheDashboardsSwitch') + '\n' +
    extract(STUDY, '_mountRunTargetChip') + '\n_mountRunTargetChip();')(document, window, () => snapshot);
  return { inserted, refreshed };
}
const live = mount({ snapshot: false, composite: 'pkg.composites.cell' });
assert.strictEqual(live.inserted.length, 1);
assert.strictEqual(live.inserted[0][1], 'steps', 'first in the launch bar');
assert.strictEqual(live.inserted[0][0].id, 'study-run-target');
assert.ok(live.inserted[0][0].innerHTML.includes('data-composite="pkg.composites.cell"'));
assert.strictEqual(live.refreshed, 1, 'the chip is filled from the same preflight as the cards');
const snap = mount({ snapshot: true, composite: 'pkg.composites.cell' });
assert.deepStrictEqual([snap.inserted.length, snap.refreshed], [0, 0], 'a published snapshot has no chip');

// "Commit and build" (compose-build.js, the card's own component) is mounted beside the chip, with no Run remotely button of
// its own (this page has a run bar); where the component is not loaded (no script, a snapshot) nothing is added.
function mountWithBuild(hasBuild) {
  const inserted = [];
  const host = { firstChild: 'steps', getAttribute: () => 'pkg.composites.cell',
                 insertBefore: (el, before) => inserted.push(el) };
  const make = () => { const attrs = {}; return { attrs, style: {}, setAttribute: (k, v) => { attrs[k] = v; } }; };
  const document = { getElementById: () => host, createElement: make };
  const window = { _runTargetChipHtml: chipHtml, _refreshRunTargetBadges: () => {} };
  window.parent = window;
  if (hasBuild) window.ComposeBuild = {};
  // eslint-disable-next-line no-new-func
  new Function('document', 'window', '_isSnapshot',
    extract(STUDY, '_shareTheDashboardsSwitch') + '\n' +
    extract(STUDY, '_mountRunTargetChip') + '\n_mountRunTargetChip();')(document, window, () => false);
  return inserted;
}
const withBuild = mountWithBuild(true);
assert.strictEqual(withBuild.length, 2, 'the chip and the build slot');
assert.deepStrictEqual([withBuild[1].attrs['data-role'], withBuild[1].attrs['data-no-run']], ['compose-build', '1']);
assert.strictEqual(mountWithBuild(false).length, 1, 'no component loaded: the chip alone');

// The page loads the component after the card script (which calls it with each readiness check) and before its own.
const PAGE = fs.readFileSync(path.join(__dirname, '..', '..', 'vivarium_workbench', 'templates', 'study-detail.html'), 'utf8');
const at = (name) => PAGE.indexOf('<script src="/' + name);
assert.ok(at('composite-card.js') !== -1 && at('composite-card.js') < at('compose-build.js')
  && at('compose-build.js') < at('study-detail.js'), 'compose-build.js is loaded between composite-card.js and study-detail.js');
// Falsifies: the Commit button on this page cannot ask for its commit message (compose-build.js asks with
// window._promptModal, which only confirm-modal.js defines, and this page defined none): a click would only toast
// "cannot ask for a commit message".
assert.ok(at('confirm-modal.js') !== -1 && at('confirm-modal.js') < at('compose-build.js'),
  'confirm-modal.js (_promptModal) is loaded before compose-build.js');
assert.ok(!/window\._promptModal\s*=/.test(STUDY) && /_promptModal/.test(fs.readFileSync(path.join(STATIC, 'compose-build.js'), 'utf8')));

// A launch states the chip's target, and nothing when the chip has not answered yet (the server's target stands).
// eslint-disable-next-line no-new-func
const expected = new Function('window', 'return function () {' +
  CARD.slice(CARD.indexOf('window._expectedRunTarget = function () {') + 'window._expectedRunTarget = function () {'.length,
    CARD.indexOf('};', CARD.indexOf('window._expectedRunTarget = function () {'))) + '};');
function withTarget(pf, vivEnv) {
  const window = { _lastRunTargetPreflight: pf, VivEnv: vivEnv };
  window._expectedRunTarget = expected(window);
  // eslint-disable-next-line no-new-func
  return new Function('window', extract(STUDY, '_withRunTarget') + '\nreturn _withRunTarget;')(window)({ study: 's' });
}
assert.deepStrictEqual(withTarget({ target: 'deployment', ok: true }), { study: 's', run_target: 'deployment' });
assert.deepStrictEqual(withTarget({ target: 'local', ok: true }), { study: 's', run_target: 'local' });
assert.deepStrictEqual(withTarget(undefined), { study: 's' }, 'no preflight yet -> no stated target');
assert.deepStrictEqual(withTarget({ ok: false }), { study: 's' });
// Cloud chosen on the chip (VivEnv: the switch every chip flips) is what a launch states, whatever the preflight said;
// Local chosen leaves the preflight's answer.
assert.deepStrictEqual(withTarget({ target: 'local', ok: true }, { isCloud: () => true }),
  { study: 's', run_target: 'deployment' }, 'the Cloud switch is followed by study launches');
assert.deepStrictEqual(withTarget({ target: 'local', ok: true }, { isCloud: () => false }),
  { study: 's', run_target: 'local' });

// Framed in the dashboard (same origin), the study page uses the dashboard's own switch and sign-in, and the
// dashboard's viv:envchange reaches this page's chip; opened on its own (or cross-origin) it shares nothing.
// eslint-disable-next-line no-new-func
const share = new Function(extract(STUDY, '_shareTheDashboardsSwitch') + '\nreturn _shareTheDashboardsSwitch;')();
{
  const parentListeners = {};
  const parentWin = { VivEnv: { isCloud: () => true, setScope() {} }, ComposeSignin: { start() {} },
                      addEventListener: (t, f) => { parentListeners[t] = f; } };
  const fired = [];
  const win = { parent: parentWin, dispatchEvent: (e) => fired.push(e.type) };
  global.Event = class { constructor(t) { this.type = t; } };
  assert.strictEqual(share(win), true);
  assert.strictEqual(win.VivEnv, parentWin.VivEnv, 'the one switch: the dashboard\'s VivEnv');
  assert.strictEqual(win.ComposeSignin, parentWin.ComposeSignin);
  parentListeners['viv:envchange']();
  assert.deepStrictEqual(fired, ['viv:envchange'], 'a choice made on the dashboard re-applies this page\'s chip');
  const alone = {};
  alone.parent = alone;
  assert.strictEqual(share(alone), false);
  assert.strictEqual(alone.VivEnv, undefined);
  const crossOrigin = { get parent() { throw new Error('SecurityError'); } };
  assert.strictEqual(share(crossOrigin), false);
}

// Every study launch on the page states it.
assert.ok(STUDY.includes("api('POST', '/api/study-run-baseline', _withRunTarget(body))"));
assert.ok(STUDY.includes("api('POST', '/api/study-run-variant', _withRunTarget({study: studyName(), variant: variant}))"));
console.log('ok test_study_run_target_chip');
