// static/compose-build.js — "Commit and build" on the composite card (lib/compose_build.py;
// docs/backend-compose-api.md, "Building a commit").
//
// One row per composite card, below its header, for a workspace that compose-api runs in a prebuilt image
// environment and that has .github/workflows/compose-image.yml (the readiness check's `build.available`): two buttons,
// always both shown, with where the build is between them (Alex, 2026-12-02):
//   ⬆ Commit and build  → the files to commit (GET /api/compose-build/changes) and a message, confirmed in a page
//                         modal; then commit, push and the image build (POST /api/compose-build/start, with the
//                         confirmed files: the server refuses if they changed meanwhile);
//   a progress bar      → the stages GET /api/compose-build/status lists (the server reads GitHub, the registry and
//                         compose-api fresh each time), every 10 s after each answer while something is in progress;
//                         the stage it names `timed` fills with time, paced by the last real build;
//   registering         → once the image of a build THIS page started is published, a page whose compose-api caller
//                         may make versions (an environment administrator, or anyone allowed user versions) registers
//                         it (POST /api/compose-build/register) once, with no second click (Alex, 2026-11-30); a commit
//                         built elsewhere (main, a colleague's branch) offers a "Register" button instead; compose-api's
//                         refusal is shown, and a failure is retried on a click;
//   ▶ Run remotely      → disabled and greyed out, its reason as its tooltip, until compose-api's version of HEAD is
//                         ready; then it asks the card's loom to run (postMessage `explore:run`, as its ▶ Run does),
//                         and the run names that version, pinned at launch.
// A workspace of a registry entry compose-api builds from source (the readiness check's `build.route` is "source") needs no
// image workflow: Commit and build commits, asks compose-api whether it would build that commit, and only then pushes it
// and asks for a version of it (it locks, builds and checks the packages, a builder's on GitHub's runners: the stages
// and their labels are the server's). The caller must be signed in to compose-api, the confirmation warns of Git LFS
// files (the build has no LFS), compose-api's refusals are shown in its words, and one its check already gave for HEAD
// greys the button out before anything is committed.
// Hidden in read-only mode. No blocking dialogs: _promptModal (confirm-modal.js), _showToast.
(function (root) {
  'use strict';

  var POLL_MS = 10000;
  var ACTIVE = { building: 1, register: 1, registering: 1 };
  // A status (lib/compose_build.py build_status) is what names a phase AND lists its stages. The phases are one
  // vocabulary for every route (lib/compose_build.py PHASES); a route's own stages map onto them, and the page draws
  // whichever stages the status lists. Any other body is a refusal or a failure, read from its HTTP status: an error body may carry
  // `phase: "error"` and no stages (remote_run_compose._backend_error).
  function _phaseOf(st) {
    return st && typeof st.phase === 'string' && Array.isArray(st.stages) ? st.phase : null;
  }

  function _esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function _short(sha) { return String(sha || '').slice(0, 7); }
  function _isSource(pf) { return !!(pf && pf.build && pf.build.route === 'source'); }
  // Whether "Commit" alone (no build) is the right control: the source route, uncommitted changes, none of them a file a
  // build installs (the readiness check's `build.needs_build`, lib/compose_build.py availability), and a version that
  // already runs HEAD's code, or HEAD's code being the registry's pin (`build.at_pin`: runs go to the entry's own code). The server decides again at the click (409 build-needed).
  function _commitOnly(pf, dirty) {
    return _isSource(pf) && !!dirty && pf.build.needs_build === false
      && (pf.environment_version != null || pf.build.at_pin === true);
  }

  // ---- pure (node-testable) ------------------------------------------------------------------------------------

  // What the card shows, from the readiness check (`pf`, /api/remote-dispatch-preflight: `build.available`,
  // `build.dirty`, `environment_version` built from HEAD, `head`) and the last build status (`st`,
  // /api/compose-build/status, or {error, reason} when it was refused). `opts`: {readonly, started: {commit: true}
  // (builds this page started: registered automatically, and trusted before the readiness check catches up with the
  // new HEAD), registerError: {commit, text}}.
  // Returns {kind, label, title, start, run, ...}: kind is hidden | build | blocked | progress | register | needs-admin |
  // failed | ready; `start` ({enabled, title}) is the Commit and build button and `run` ({enabled, title, version})
  // the Run remotely button, on every visible view.
  function view(pf, st, opts) {
    var v = _view(pf, st, opts || {});
    if (v.kind === 'hidden') return v;
    var env = pf.environment || (st && st.environment) || null;
    var off = function (why) { return { enabled: false, title: why }; };
    if (v.kind === 'ready' && v.pinned) {
      v.start = off('Nothing to commit or build: this checkout\'s code is the registry\'s pin');
      v.run = off('Runs from the card (▶ Run) go to the registry\'s pinned code; there is no version of yours to name');
    } else if (v.kind === 'ready') {
      v.run = { enabled: true, version: v.version, title: v.title };
      v.start = off('This commit is built: ' + env + '@' + v.version + ' runs it. Change the model to build again.');
    } else if (v.kind === 'build') {
      // Only studies and investigations changed, and a version already runs the code: a plain Commit (no build) serves.
      v.commitOnly = _commitOnly(pf, v.dirty);
      v.start = { enabled: true, title: v.commitOnly ? 'Commit and push these studies and investigations. Nothing a build '
        + 'installs changed, so no build is made: ' + (pf.environment_version != null
          ? env + '@' + pf.environment_version + ' runs your code.' : 'your code is the registry\'s pinned commit.')
        : v.title };
      v.run = off(v.dirty ? 'Uncommitted changes are in no build yet: '
        + (v.commitOnly ? 'Commit them first' : 'Commit and build them first')
        : 'No version of this commit (' + _short(pf.head) + ') yet: Commit and build makes one');
    } else if (v.kind === 'blocked') {
      // compose-api already said it would not build this caller's commit: a click would only commit it here, unpushed
      v.start = v.refused ? off(v.title) : { enabled: true, title: v.title };
      v.run = off('Nothing is built for this commit: ' + v.title);
    } else if (v.kind === 'failed') {
      v.start = v.retry === 'start' ? { enabled: true, title: 'Build this commit again' } : off(v.label);
      v.run = off('Not runnable: ' + v.label.replace(/^✗ /, ''));
    } else {
      var waiting = v.kind === 'progress' ? 'Waiting for the build: ' + v.label
        : v.kind === 'register' ? 'Not a version yet: Register makes it one'
        : 'Waiting for a compose-api environment administrator to register ' + (v.image || 'the image');
      v.start = off(v.kind === 'progress' ? 'This commit is building'
        : v.kind === 'register' ? 'This commit is built: register it' : 'This commit is built: an administrator registers it');
      v.run = off(waiting);
    }
    return v;
  }

  function _view(pf, st, opts) {
    opts = opts || {};
    if (opts.readonly || !pf || pf.target !== 'deployment' || !pf.build || !pf.build.available) return { kind: 'hidden' };
    // An entry compose-api builds from source has no environment of its own in the readiness check until a version of
    // HEAD is ready (the run then names none): a status that is ready names the one it made.
    var env = pf.environment || (st && st.environment) || null;
    if (st && !_phaseOf(st)) st = (st.reason || st.error) ? { reason: st.reason || 'error', error: st.error, branch: st.branch } : null;
    var started = !!(st && st.commit && opts.started && opts.started[st.commit]);
    // This page's own commit is trusted before the readiness check catches up with it, and only while that check still
    // names the HEAD the commit was made from (`opts.from`): once HEAD has moved on again, the status is another
    // commit's.
    var lagging = started && st.commit !== pf.head && !!opts.from && opts.from[st.commit] === pf.head;
    var current = !!(st && st.commit && (st.commit === pf.head || lagging));
    // Uncommitted changes: the readiness check's (fresh each time), unless it still describes the HEAD before this
    // page's own commit (then the status's own, read after that commit).
    var dirty = lagging ? st.dirty === true : pf.build.dirty === true;
    var ci = (st && st.ci || []).filter(function (r) { return !r.builds_image; });
    // A refused status (GitHub signed out or limiting, a sign-in busy for a moment) says nothing about the version the
    // readiness check found for a clean HEAD: that one still runs.
    if (st && st.reason && !st.phase && !(pf.environment_version != null && !dirty)) {
      var why = st.reason === 'github-unauthenticated' ? 'Sign in to GitHub (GitHub panel) to build'
        : st.reason === 'protected-branch' ? 'Start a workstream to build (never on ' + (st.branch || 'main') + ')'
        : String(st.error || st.reason);
      return { kind: 'blocked', label: '⬆ Commit and build', title: why };
    }
    // The source route builds for a signed-in caller only: a version that already runs HEAD still does.
    if (_isSource(pf) && pf.signed_in === false && !(pf.environment_version != null && !dirty)) {
      return { kind: 'blocked', label: '⬆ Commit and build',
               title: 'Sign in to compose-api to build a commit: it makes the version only for a signed-in account' };
    }
    // compose-api's check, asked before anything is committed (`st.check`): what it refuses, it says why, in its words.
    if (_isSource(pf) && st && st.check && st.check.would_build === false && st.commit === pf.head
        && !(pf.environment_version != null && !dirty)) {
      return { kind: 'blocked', label: '⬆ Commit and build', refused: true,
               title: 'compose-api would not build a commit of yours: ' + String(st.check.error || st.check.reason) };
    }
    // The checkout's code is the registry's pin and no version of the workspace runs it: runs go to the entry's own code,
    // so there is no build to wait for or to offer (a status of "nothing built" here is not a build in flight).
    if (_isSource(pf) && pf.build.at_pin === true && pf.environment_version == null && !dirty) {
      return { kind: 'ready', pinned: true, label: 'Runs the registry\'s pinned code', ci: ci,
               title: 'This checkout\'s code is the commit the registry pins, so runs go to the entry\'s own code: no build of '
                 + 'yours is needed. Commit and build only if you change what a build installs.' };
    }
    if (st && st.phase && current && !dirty) {
      if (st.phase === 'ready') {
        return { kind: 'ready', label: '▶ Run remotely', ci: ci, track: true,
                 title: 'Runs ' + env + '@' + st.environment_version + ', which runs this checkout\'s commit '
                   + _short(st.commit) + (st.message && st.message.indexOf('only studies') >= 0
                     ? ' (only studies and investigations changed since its build)' : '')
                   + '. The card\'s ▶ Run uses it too.', version: st.environment_version };
      }
      var regErr = opts.registerError && opts.registerError.commit === st.commit && st.phase === 'register'
        ? opts.registerError : null;
      if (regErr && regErr.reason === 'needs-admin') {
        // compose-api takes this environment's versions from administrators only: what to hand one, in its words.
        return { kind: 'needs-admin', label: 'Built · registering needs a compose-api administrator', ci: ci,
                 title: regErr.text, image: st.image && st.image.ref };
      }
      if (regErr) {
        return { kind: 'failed', label: '✗ registering failed: ' + regErr.text, retry: 'register', url: null,
                 ci: ci };
      }
      if (st.phase === 'register' && !started) {
        return { kind: 'register', label: 'Register ' + _short(st.commit) + ' as a new version of ' + env,
                 title: (st.message || '') + ' (built outside this page: registering makes a permanent, non-default '
                   + 'version on compose-api)', image: st.image && st.image.ref, ci: ci };
      }
      if (ACTIVE[st.phase] || (st.phase === 'idle' && started)) {
        return { kind: 'progress', label: st.message || st.phase, url: st.build && st.build.url, ci: ci };
      }
      if (st.phase === 'needs-admin') {
        return { kind: 'needs-admin', label: 'Built · registering needs a compose-api administrator', ci: ci,
                 title: st.message || '', image: st.image && st.image.ref };
      }
      if (st.phase === 'failed') {
        return { kind: 'failed', label: '✗ ' + (st.message || 'the build failed'), retry: st.retry || null, ci: ci,
                 url: (st.build && (st.build.failed_url || st.build.url)) || null };
      }
    }
    if (pf.environment_version != null && !dirty) {
      return { kind: 'ready', label: '▶ Run remotely',
               title: 'Runs the version that runs this checkout\'s commit ' + _short(pf.head) + '.',
               version: pf.environment_version, ci: ci };
    }
    return { kind: 'build', label: '⬆ Commit and build', dirty: dirty,
             title: dirty ? 'Uncommitted changes are in no build yet; ▶ Run uses '
               + (pf.environment_version != null ? env + '@' + pf.environment_version + ' (HEAD, without them)'
                 : pf.environment ? pf.environment + '\'s default version' : 'the environment compose-api chooses '
                   + '(not these changes)') + '. This commits, pushes and builds them for compose-api.'
               : _isSource(pf) ? 'Build this commit (' + _short(pf.head) + ') on compose-api: it locks, builds and checks '
                 + 'the packages as a version of your own.'
               : 'Build this commit (' + _short(pf.head) + ') for compose-api: CI, image, version.' };
  }

  // The confirmation the person reads before a commit (a pure function of GET /api/compose-build/changes and the route):
  // what is committed and, on the source route, each Git LFS warning (the build has no LFS: a pointer stays a pointer).
  function confirmText(changes, route, commitOnly) {
    var files = changes.changed || [];
    var listed = files.length ? files.slice(0, 15).join('\n') + (files.length > 15 ? '\n… and ' + (files.length - 15) + ' more' : '')
      : '(no uncommitted changes: this commit is built as it is)';
    var branch = changes.branch || 'the workstream branch';
    var warnings = route === 'source' && changes.lfs && Array.isArray(changes.lfs.warnings) ? changes.lfs.warnings : [];
    if (commitOnly) {
      return 'Commit these changes to ' + branch + ' and push? Only studies and investigations changed, which a build '
        + 'never installs: nothing is built, and the version that already runs your code runs them.\n\n' + listed
        + '\n\nCommit message:';
    }
    return (route === 'source'
      ? 'Commit these changes to ' + branch + ', push, and have compose-api build that commit? (compose-api is asked '
        + 'first: if it would not build it, the commit stays here, unpushed.)'
      : 'Commit these changes to ' + branch + ', push, and build them for compose-api?')
      + '\n\n' + listed + (warnings.length ? '\n\n' + warnings.map(function (w) { return '⚠ ' + w; }).join('\n') : '')
      + '\n\nCommit message:';
  }

  // The toast after Start answered 202 (a pure function of its body and the route).
  function startedText(body, route) {
    var where = 'Committed ' + _short(body.commit) + ' to ' + body.branch;
    if (route === 'source' && body.build === false) {
      return where + '; nothing was built: ' + (body.number != null ? body.environment + '@' + body.number
        + ' runs it' : 'runs use the registry\'s pinned code') + ' (only studies and investigations changed)';
    }
    if (route === 'source') {
      return where + (body.dispatched ? '; compose-api is building ' + body.environment + '@' + body.number
        : '; ' + body.environment + '@' + body.number + ' already builds this commit (' + (body.state || '') + ')');
    }
    return where + (body.dispatched ? '; the image build started' : '; its build was already going');
  }

  // ProgressTrack's stages model for a status: the server's stages, the soft fill of the stage it names `timed`
  // paced by the last real build (typical_ms, from its run_started_at), its step note (escaped: ProgressTrack inserts
  // it as HTML).
  function progressModel(st) {
    var stages = (st.stages || []).map(function (s) { return { key: s.key, label: s.label }; });
    var done = [], active = null, failed = null;
    (st.stages || []).forEach(function (s) {
      if (s.state === 'done') done.push(s.key);
      else if (s.state === 'active') active = s.key;
      else if (s.state === 'failed') failed = s.key;
    });
    var model = { mode: 'stages', stages: stages, done: done, active: active, failed: failed,
                  note: _esc(st.message || ''), detail: st.commit ? 'commit ' + _short(st.commit) + ' · '
                    + (st.branch || '') : '' };
    var started = st.build && st.build.started_at ? Date.parse(st.build.started_at) : NaN;
    if (active && active === st.timed && st.typical_ms && isFinite(started)) {
      model.soft = { startedAt: started, typicalMs: st.typical_ms, cap: 0.9 };
    }
    return model;
  }

  // The other workflow runs on the commit (tests, engine CI): listed, never a gate (Alex, 2026-11-30).
  function _ciLine(ci) {
    if (!ci || !ci.length) return '';
    var mark = function (r) {
      return r.conclusion === 'success' ? '✓' : (r.conclusion ? '✗' : '…');
    };
    return '<div style="font-size:11px;color:#667085;margin-top:2px">Other CI: ' + ci.map(function (r) {
      return (r.url ? '<a href="' + _esc(r.url) + '" target="_blank" rel="noopener">' : '') + _esc(mark(r) + ' ' + r.name)
        + (r.url ? '</a>' : '');
    }).join(' · ') + '</div>';
  }

  // A button that may be disabled: greyed out, its reason as its tooltip. A disabled button gets no pointer events in
  // some browsers, so its own title may never show: it lets the pointer through (pointer-events: none) to a wrapper
  // with the same title.
  function _button(action, label, part, colors, busyLabel) {
    var on = !!(part && part.enabled) && !busyLabel;
    var title = _esc(part && part.title || '');
    var style = 'display:inline-block;padding:2px 10px;border-radius:10px;font-size:12px;font-weight:600;border:1px solid;'
      + (on ? 'cursor:pointer;' + colors
        : 'pointer-events:none;background:#f2f4f7;color:#98a2b3;border-color:#e4e7ec;');
    return '<span title="' + title + '"' + (on ? '' : ' style="cursor:not-allowed"') + '><button type="button" data-action="' + action + '" title="' + title + '"'
      + (on ? '' : ' disabled aria-disabled="true"') + ' style="' + style + '">' + _esc(busyLabel || label)
      + '</button></span>';
  }

  // The card's markup for a view (every server string escaped): Commit and build, where the build is, Run remotely.
  function markup(v, busy, noRun) {
    if (v.kind === 'hidden') return '';
    var pill = 'display:inline-block;padding:2px 10px;border-radius:10px;font-size:12px;font-weight:600;'
      + 'border:1px solid;cursor:pointer;';
    var middle = '';
    if (v.kind === 'progress' || (v.kind === 'ready' && v.track)) {
      middle = '<div class="pcard-build-track" data-role="compose-build-track" style="max-width:640px"></div>'
        + (v.url ? '<a href="' + _esc(v.url) + '" target="_blank" rel="noopener" style="font-size:11px">build log ↗</a>' : '');
    } else if (v.kind === 'ready') {
      middle = '<span style="font-size:12px;color:#1a7f4b">' + _esc(v.title) + '</span>';
    } else if (v.kind === 'register') {
      middle = '<button type="button" data-action="compose-build-register" title="' + _esc(v.title) + '" style="' + pill
        + 'background:#fff;color:#1e5fa4;border-color:#9fc2e8">' + _esc(v.label) + '</button>'
        + (v.image ? ' <code style="font-size:11px">' + _esc(v.image) + '</code>' : '');
    } else if (v.kind === 'needs-admin') {
      middle = '<span title="' + _esc(v.title) + '" style="' + pill + 'cursor:default;background:#fdf0e3;color:#a15c12;'
        + 'border-color:#f2c99a">' + _esc(v.label) + '</span>'
        + (v.image ? ' <code style="font-size:11px" title="give an administrator this image">' + _esc(v.image) + '</code>' : '');
    } else if (v.kind === 'failed') {
      middle = '<span style="font-size:12px;color:#b42318">' + _esc(v.label) + '</span> '
        + (v.url ? '<a href="' + _esc(v.url) + '" target="_blank" rel="noopener" style="font-size:11px">where ↗</a> ' : '')
        + (v.retry === 'register' ? '<button type="button" data-action="compose-build-register" style="' + pill
          + 'background:#fff;color:#1e5fa4;border-color:#9fc2e8">Try again</button>' : '');
    } else {
      middle = '<span style="font-size:12px;color:#667085">' + (v.kind === 'build' && v.dirty
        ? 'Changes not in any build yet' : v.kind === 'build' ? 'Not built yet' : _esc(v.title)) + '</span>';
    }
    return '<div class="pcard-build-row" style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:4px">'
      + _button('compose-build-start', v.commitOnly ? '⬆ Commit' : '⬆ Commit and build', v.start,
                'background:#e6f0fb;color:#1e5fa4;border-color:#9fc2e8;', busy ? 'Committing…' : null)
      + '<div style="flex:1 1 240px;min-width:0">' + middle + '</div>'
      // the study page has its own run bar: its slot (data-no-run) carries the commit and build state only
      + (noRun ? '' : _button('compose-build-run', '▶ Run remotely', v.run,
                              'background:#e7f6ec;color:#1a7f4b;border-color:#a7dcbc;'))
      + '</div>' + _ciLine(v.ci);
  }

  // ---- browser ---------------------------------------------------------------------------------------------------

  var IDLE_AFTER_START_MS = 180000;   // GitHub may list a dispatched run a little after the dispatch answers
  var REREAD_FINAL_MS = 15000;        // a finished or refused status is read again on a later readiness check
  var MAX_BACKOFF_MS = 300000;
  var state = { pf: null, st: null, timer: null, started: {}, startedAt: {}, from: {}, registered: {}, registerError: null,
                busy: false, inflight: false, failures: 0, readAt: 0, lastPhase: null, runClickAt: 0 };

  function _base() { return root.__BASE_PATH__ || ''; }
  function _readonly() { return !!(root._uiConfig && root._uiConfig.readonly); }
  function _toast(msg, danger) { if (typeof root._showToast === 'function') root._showToast(msg, { danger: !!danger }); }
  function _opts() {
    return { readonly: _readonly(), started: state.started, from: state.from, registerError: state.registerError };
  }
  function _refreshBadges() { if (typeof root._refreshRunTargetBadges === 'function') root._refreshRunTargetBadges(); }

  function _get(path) {
    return fetch(_base() + path)
      .then(function (r) {
        return r.json().catch(function () { return { error: 'HTTP ' + r.status, reason: 'error' }; })
          .then(function (j) { j._status = r.status; return j; });
      })
      .catch(function (e) { return { error: String(e), reason: 'unreachable', _status: 0 }; });
  }

  function _post(path, body) {
    return fetch(_base() + path, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                   body: JSON.stringify(body || {}) })
      .then(function (r) {
        return r.json().catch(function () { return { error: 'HTTP ' + r.status }; })
          .then(function (j) { return { ok: r.ok, status: r.status, body: j }; });
      })
      .catch(function (e) { return { ok: false, status: 0, body: { error: String(e) } }; });
  }

  function _schedule(delay) {
    if (state.timer) clearTimeout(state.timer);
    state.timer = setTimeout(function () { state.timer = null; _refresh(); }, delay);
  }

  function _register(commit) {
    state.registered[commit] = true;   // once per commit per page; a failure waits for a click, never a poll
    state.registerError = null;
    return _post('/api/compose-build/register', { commit: commit }).then(function (res) {
      if (!res.ok) {
        state.registerError = { commit: commit, text: res.body.error || ('HTTP ' + res.status),
                                reason: res.body.reason || null };
        _toast(state.registerError.text, true);
      } else {
        _toast('Registered ' + res.body.environment + '@' + res.body.number + ' from ' + _short(commit));
      }
      render();
      return _refresh();
    });
  }

  // Read the status for HEAD. Keep reading while something is in progress (10 s after each answer), right after this
  // page started a build that GitHub does not list yet, and through answers that failed (5xx, none: backing off up to
  // 5 min); stop at a finished phase or a refusal (4xx).
  function _refresh() {
    if (state.inflight) return Promise.resolve(state.st);
    state.inflight = true;
    return _get('/api/compose-build/status').then(function (st) {
      state.inflight = false;
      var transient = !_phaseOf(st) && (!st._status || st._status >= 500);
      // A failure while a build is being followed keeps the last real status on the card (and asks again); a refusal,
      // or an answer with no status before it, replaces it.
      if (!(transient && _phaseOf(state.st))) state.st = st;
      state.readAt = Date.now();
      state.failures = transient ? state.failures + 1 : 0;
      var justStarted = st.phase === 'idle' && state.started[st.commit]
        && Date.now() - (state.startedAt[st.commit] || 0) < IDLE_AFTER_START_MS;
      if (st.phase === 'register' && st.can_register && state.started[st.commit] && !state.registered[st.commit]) {
        _register(st.commit);   // automatic only for a build this page started (Alex, 2026-11-30)
      }
      if (transient) _schedule(Math.min(MAX_BACKOFF_MS, POLL_MS * Math.pow(2, state.failures - 1)));
      else if (_phaseOf(st) && (ACTIVE[st.phase] || justStarted)) _schedule(POLL_MS);
      if (_phaseOf(st) && st.phase !== state.lastPhase) { state.lastPhase = st.phase; _refreshBadges(); }
      render();
      return st;
    });
  }

  function _confirmAndStart(changes) {
    var ask = typeof root._promptModal === 'function' ? root._promptModal : null;
    if (!ask) { _toast('cannot ask for a commit message (confirm-modal.js not loaded)', true); return; }
    if (!changes.workstream) {
      _toast(changes.reason === 'protected-branch' ? 'Start a workstream first: building never commits to '
        + (changes.branch || 'main') : 'Check out a workstream branch to build', true);
      return;
    }
    if (changes.operation) { _toast('The checkout is in the middle of ' + changes.operation + ': finish it first', true); return; }
    if ((changes.nested || []).length) {
      _toast(changes.nested.join(', ') + ': a git repository inside the workspace; add it as a submodule or ignore it', true);
      return;
    }
    var files = changes.changed || [];
    var route = _isSource(state.pf) ? 'source' : 'image';
    var commitOnly = route === 'source' && (changes.build_inputs || []).length === 0 && !!files.length
      && !!state.pf && (state.pf.environment_version != null || !!(state.pf.build && state.pf.build.at_pin));
    ask(confirmText(changes, route, commitOnly), commitOnly
      ? { value: 'workbench: update studies and investigations', okLabel: 'Commit' }
      : { value: 'workbench: commit changes and build', okLabel: 'Commit and build' })
      .then(function (message) {
        if (message == null) return;
        state.busy = true;
        render();
        var body = { message: message, paths: files };
        if (commitOnly) body.build = false;
        return _post('/api/compose-build/start', body).then(function (res) {
          state.busy = false;
          if (res.status === 409 && res.body.reason === 'changes-moved') {
            _toast('The workspace changed since you looked: confirm the new list', true);
            render();
            return _startClicked();
          }
          if (!res.ok) {
            _toast(res.body.error || ('could not start the build (HTTP ' + res.status + ')'), true);
            // a refusal can come after the commit was made (compose-api's check, a push that failed): HEAD moved, so
            // the card reads its state again whatever the reason
            _refreshBadges();
            _refresh();
            render();
            return;
          }
          state.started[res.body.commit] = true;
          state.from[res.body.commit] = state.pf && state.pf.head;
          state.startedAt[res.body.commit] = Date.now();
          _toast(startedText(res.body, route));
          _refreshBadges();   // the readiness check catches up with the new HEAD (and its clean tree)
          return _refresh();
        });
      });
  }

  function _startClicked() {
    if (state.busy) return;
    return _get('/api/compose-build/changes').then(function (changes) {
      if (changes._status !== 200) { _toast(changes.error || 'could not read the workspace\'s changes', true); return; }
      return _confirmAndStart(changes);
    });
  }

  function _run(btn) {
    if (Date.now() - state.runClickAt < 3000) return;   // a double-click asks once (the loom guards a second start too)
    state.runClickAt = Date.now();
    var card = btn.closest && btn.closest('.registry-entry-full');
    var frame = card && card.querySelector('iframe.ccard-loom-iframe');
    // The card may be stale: a commit or an edit made outside this page moves HEAD without a readiness check. HEAD's
    // status, read now, decides; the run itself is then pinned to HEAD's version at launch, in the server.
    return _get('/api/compose-build/status').then(function (st) {
      if (_phaseOf(st)) state.st = st;
      if (!_phaseOf(st) || st.phase !== 'ready' || st.dirty === true) {
        render();
        _refreshBadges();
        _toast(!_phaseOf(st) ? 'Not run: ' + (st.error || 'the build status could not be read')
          : 'Not run: HEAD is ' + _short(st.commit) + (st.dirty === true ? ', with uncommitted changes'
            : ', ' + (st.message || st.phase)), true);
        return;
      }
      _launch(frame, st);
    });
  }

  function _launch(frame, st) {
    if (frame && frame.contentWindow) {
      // The loom is served from this origin (/bigraph-loom/); it runs as its own ▶ Run does (loom/src/api.ts onExploreRun)
      // and answers `explore:run-refused` when it cannot (below).
      frame.contentWindow.postMessage({ type: 'explore:run' }, root.location.origin);
      return;
    }
    _toast('Open the card (its run bar) and press ▶ Run: it runs ' + st.environment + '@' + st.environment_version);
  }

  function render() {
    var slots = root.document ? root.document.querySelectorAll('[data-role="compose-build"]') : [];
    var v = view(state.pf, state.st, _opts());
    for (var i = 0; i < slots.length; i++) {
      var slot = slots[i];
      var html = markup(v, state.busy, slot.getAttribute('data-no-run') === '1');
      slot.style.display = v.kind === 'hidden' ? 'none' : '';
      if (slot.getAttribute('data-html') !== html) { slot.innerHTML = html; slot.setAttribute('data-html', html); }
      var track = slot.querySelector('[data-role="compose-build-track"]');
      if (track && root.ProgressTrack && state.st && state.st.phase) root.ProgressTrack.render(track, progressModel(state.st));
    }
  }

  // The run-target badges call this with each readiness check (composite-card.js _applyRunTargetBadges). The status
  // is read again when it is about another commit than HEAD (a commit or checkout outside this button), when there is
  // none, and when it is finished or refused and more than 15 s old (a sign-in may have changed it).
  function apply(pf) {
    state.pf = pf || null;
    var v = view(state.pf, state.st, _opts());
    render();
    if (v.kind === 'hidden' || state.timer) return;
    var st = state.st;
    var otherHead = st && state.pf && state.pf.head && st.commit && st.commit !== state.pf.head && !state.started[st.commit];
    var settled = st && !(st.phase && ACTIVE[st.phase]) && Date.now() - state.readAt > REREAD_FINAL_MS;
    if (!st || otherHead || settled) _refresh();
  }

  if (root.document && root.document.addEventListener) {
    root.document.addEventListener('click', function (ev) {
      var b = ev.target && ev.target.closest && ev.target.closest('[data-action^="compose-build-"]');
      if (!b || b.disabled) return;
      ev.preventDefault(); ev.stopPropagation();
      var action = b.getAttribute('data-action');
      if (action === 'compose-build-run') _run(b);
      else if (action === 'compose-build-register' && state.st && state.st.commit) _register(state.st.commit);
      else _startClicked();
    });
  }
  if (root.addEventListener) {
    root.addEventListener('message', function (ev) {
      if (!ev || !ev.data || ev.data.type !== 'explore:run-refused' || ev.origin !== root.location.origin) return;
      _toast(ev.data.reason === 'running' ? 'A run is already going on this card'
        : 'This card\'s run bar cannot run here (read-only, or an investigation\'s run)', true);
    });
  }

  var api = { apply: apply, render: render, view: view, progressModel: progressModel, markup: markup,
              confirmText: confirmText, startedText: startedText };
  root.ComposeBuild = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
