// Regression: opening the workbench fresh on ?investigation=<slug> left the
// content pane BLANK until the user clicked the investigation in the sidebar.
//
// Root cause: the async _loadInvestigationSets() list-load resolves AFTER the
// deep-link auto-open (_showInvestigationWorkspace, fired on a 50 ms timer) and,
// because the workspace has MORE THAN ONE investigation, its .then fell straight
// to _showInvestigationList() — which hides #investigation-detail-view and
// clears _currentIset, clobbering the detail the deep-link had just opened. (The
// function's own comment claimed it auto-opened "when a detail is already open
// (refresh/deep-link)", but that branch was never implemented.)
//
// The fix routes the post-load decision through the pure helper
// _isetListLoadAction(isets, openInv):
//   'keep'          — a valid investigation is already open; leave it
//   {open:<name>}   — open this one (the lone-investigation case)
//   'list'          — show the chooser (default, several and none open)
// _loadInvestigationSets must consult it instead of unconditionally resetting.

const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(
  path.join(__dirname, '../../vivarium_workbench/static/walkthrough.js'), 'utf8');

let failed = 0;
function assert(cond, msg) { if (!cond) { console.error('FAIL: ' + msg); failed++; } }

// --- the pure decision helper (extracted and executed) ---
const fnSrc = src.slice(
  src.indexOf('function _isetListLoadAction'),
  src.indexOf('window._isetListLoadAction'));
assert(fnSrc.length > 0, '_isetListLoadAction is defined');
const _isetListLoadAction = new Function('return (' + fnSrc + ')')();

const multi = [{ name: 'a' }, { name: 'b' }, { name: 'c' }];
// (1) THE BUG: a valid investigation already open -> KEEP it (do not reset)
assert(_isetListLoadAction(multi, 'b') === 'keep',
  'keeps an already-open investigation (the deep-link / refresh case)');
// (2) nothing open, several isets -> show the chooser (unchanged default)
assert(_isetListLoadAction(multi, '') === 'list',
  'shows the chooser when nothing is open and there are several');
assert(_isetListLoadAction(multi, null) === 'list',
  'treats null openInv as nothing open');
// (3) a stale openInv not in the list -> do NOT keep
assert(_isetListLoadAction(multi, 'ghost') === 'list',
  'does not keep an openInv that is not a known investigation');
// (4) exactly one iset, none open -> open it (unchanged behaviour)
const one = [{ name: 'solo' }];
const act = _isetListLoadAction(one, '');
assert(act && act.open === 'solo', 'opens the lone investigation');
// (5) lone iset already open -> keep (no redundant re-open)
assert(_isetListLoadAction(one, 'solo') === 'keep',
  'keeps the lone investigation when it is already open');
// (6) empty list -> list (defensive; the caller early-returns on !length)
assert(_isetListLoadAction([], '') === 'list', 'empty list yields list');

// --- source contract: _loadInvestigationSets must consult the helper, so the
//     async list-load can no longer unconditionally clobber the open detail ---
const loadFn = src.slice(
  src.indexOf('function _loadInvestigationSets'),
  src.indexOf('window._loadInvestigationSets'));
assert(loadFn.length > 0, '_loadInvestigationSets located');
assert(/_isetListLoadAction\s*\(/.test(loadFn),
  '_loadInvestigationSets consults _isetListLoadAction before resetting the view');

if (failed) { console.error(failed + ' assertion(s) failed'); process.exit(1); }
console.log('ok - investigation deep-link load not clobbered');
