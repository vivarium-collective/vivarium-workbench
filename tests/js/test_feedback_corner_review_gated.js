// Guards the hub feedback UX: per-region 💬 corner markers must belong to the
// review flow ONLY. Outside review mode (normal browsing) the page shows just
// the bottom-right "Give feedback" button — no lingering hover-corner on a block
// a reviewer once touched, and no always-on corner on a block with a saved note.
// Regression test for the "older-approach hover icons" reported on vivaworkbench.org.
//
// (scripts/run_js_tests.sh runs tests/js/test_*.js; this file throws on failure.)
const fs = require('fs');
const path = require('path');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'study-feedback.js'), 'utf8');

function assert(cond, msg) { if (!cond) throw new Error('FAIL: ' + msg); }

// Every rule that makes a corner (or a block's note-outline) VISIBLE must be
// scoped under body.fb-review-on, so nothing shows until review is turned on.
const gatedVisibilityRules = [
  'body.fb-review-on .fb-region:hover>.fb-corner',
  'body.fb-review-on .fb-corner:focus',
  'body.fb-review-on .fb-corner:hover',
  'body.fb-review-on .fb-corner.has',
  'body.fb-review-on .fb-region.fb-has',
];
gatedVisibilityRules.forEach(function (sel) {
  assert(SRC.indexOf(sel) !== -1, 'corner-visibility rule must be review-gated: ' + sel);
});

// The ungated forms must be gone (an ungated hover/has rule would resurrect the
// lingering corner the fix removes).
const forbiddenUngated = [
  '".fb-region:hover>.fb-corner,.fb-corner:focus{',
  '".fb-corner:hover{',
  '".fb-corner.has{',
  '".fb-region.fb-has{',
];
forbiddenUngated.forEach(function (sel) {
  assert(SRC.indexOf(sel) === -1, 'ungated corner rule must not exist: ' + sel);
});

// Corners are inert by default and only clickable in review mode.
assert(/\.fb-corner\{[^}]*pointer-events:none/.test(SRC),
  '.fb-corner base rule must set pointer-events:none');
assert(SRC.indexOf('body.fb-review-on .fb-corner{pointer-events:auto;}') !== -1,
  'corners must become clickable under body.fb-review-on');

console.log('test_feedback_corner_review_gated.js: all assertions passed');
