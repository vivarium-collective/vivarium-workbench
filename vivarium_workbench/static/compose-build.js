// static/compose-build.js — "Commit changes and build" on the composite card (lib/compose_build.py;
// docs/backend-compose-api.md, "Building a commit").
//
// One control per composite card, below its header, for a workspace that compose-api runs in a prebuilt image
// environment and that has .github/workflows/compose-image.yml (the readiness check's `build.available`):
//   ⬆ Commit changes and build  → the files to commit (GET /api/compose-build/changes) and a message, confirmed in a
//                                 page modal; then commit, push and the image build (POST /api/compose-build/start,
//                                 with the confirmed files: the server refuses if they changed meanwhile);
//   a progress bar               → Pushed · CI + image build · Image published · Registered · Ready, read from
//                                 GET /api/compose-build/status (the server reads GitHub, the registry and compose-api
//                                 fresh each time), every 10 s after each answer while something is in progress;
//   registering                  → once the image of a build THIS page started is published, an environment
//                                 administrator's page registers it (POST /api/compose-build/register) once, with no
//                                 second click (Alex, 2026-11-30); a commit built elsewhere (main, a colleague's
//                                 branch) offers a "Register" button instead; a failure is shown, retried on a click;
//   ▶ Run on compose-api · env@N → asks the card's loom to run (postMessage `explore:run`, as its ▶ Run does); every
//                                 remote run then names that version while HEAD is the commit.
// Hidden in read-only mode. No blocking dialogs: _promptModal (confirm-modal.js), _showToast.
(function (root) {
  'use strict';

  var POLL_MS = 10000;
  var ACTIVE = { building: 1, register: 1, registering: 1 };
  // The phases GET /api/compose-build/status answers (lib/compose_build.py _phase). Any other body is a refusal or a
  // failure, read from its HTTP status: an error body may carry `phase: "error"` (remote_run_compose._backend_error).
  var PHASES = { idle: 1, building: 1, register: 1, 'needs-admin': 1, registering: 1, ready: 1, failed: 1 };
  function _phaseOf(st) { return st && PHASES[st.phase] ? st.phase : null; }

  function _esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function _short(sha) { return String(sha || '').slice(0, 7); }

  // ---- pure (node-testable) ------------------------------------------------------------------------------------

  // What the card shows, from the readiness check (`pf`, /api/remote-dispatch-preflight: `build.available`,
  // `build.dirty`, `environment_version` built from HEAD, `head`) and the last build status (`st`,
  // /api/compose-build/status, or {error, reason} when it was refused). `opts`: {readonly, started: {commit: true}
  // (builds this page started: registered automatically, and trusted before the readiness check catches up with the
  // new HEAD), registerError: {commit, text}}.
  // Returns {kind, label, title, ...}: hidden | build | blocked | progress | register | needs-admin | failed | ready.
  function view(pf, st, opts) {
    opts = opts || {};
    if (opts.readonly || !pf || pf.target !== 'deployment' || !pf.build || !pf.build.available) return { kind: 'hidden' };
    var env = pf.environment;
    if (st && !_phaseOf(st)) st = (st.reason || st.error) ? { reason: st.reason || 'error', error: st.error, branch: st.branch } : null;
    var started = !!(st && st.commit && opts.started && opts.started[st.commit]);
    var current = !!(st && st.commit && (st.commit === pf.head || started));
    // Uncommitted changes: the readiness check's (fresh each time), unless it still describes the HEAD before this
    // page's own commit (then the status's own, read after that commit).
    var dirty = (started && st.commit !== pf.head) ? st.dirty === true : pf.build.dirty === true;
    var ci = (st && st.ci || []).filter(function (r) { return !r.builds_image; });
    if (st && st.reason && !st.phase) {
      var why = st.reason === 'github-unauthenticated' ? 'Sign in to GitHub (GitHub panel) to build'
        : st.reason === 'protected-branch' ? 'Start a workstream to build (never on ' + (st.branch || 'main') + ')'
        : String(st.error || st.reason);
      return { kind: 'blocked', label: '⬆ Commit changes and build', title: why };
    }
    if (st && st.phase && current && !dirty) {
      if (st.phase === 'ready') {
        return { kind: 'ready', label: '▶ Run on compose-api · ' + env + '@' + st.environment_version, ci: ci,
                 title: 'Runs ' + env + '@' + st.environment_version + ', built from this checkout\'s commit '
                   + _short(st.commit) + '. The card\'s ▶ Run uses it too.', version: st.environment_version };
      }
      if (opts.registerError && opts.registerError.commit === st.commit) {
        return { kind: 'failed', label: '✗ registering failed: ' + opts.registerError.text, retry: 'register', url: null,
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
      return { kind: 'ready', label: '▶ Run on compose-api · ' + env + '@' + pf.environment_version,
               title: 'Runs the version built from this checkout\'s commit ' + _short(pf.head) + '.',
               version: pf.environment_version, ci: ci };
    }
    return { kind: 'build', label: '⬆ Commit changes and build',
             title: dirty ? 'Uncommitted changes are in no build yet; ▶ Run uses '
               + (pf.environment_version != null ? env + '@' + pf.environment_version + ' (HEAD, without them)'
                 : env + '\'s default version') + '. This commits, pushes and builds them for compose-api.'
               : 'Build this commit (' + _short(pf.head) + ') for compose-api: CI, image, version.' };
  }

  // ProgressTrack's stages model for a status: the server's stages, the build stage's soft fill paced by the last
  // real build (typical_ms, from its run_started_at), its step note (escaped: ProgressTrack inserts it as HTML).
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
    if (active === 'build' && st.typical_ms && isFinite(started)) {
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

  // The card's markup for a view (every server string escaped).
  function markup(v, busy) {
    if (v.kind === 'hidden') return '';
    var pill = 'display:inline-block;margin:4px 0 0 0;padding:2px 10px;border-radius:10px;font-size:12px;font-weight:600;'
      + 'border:1px solid;cursor:pointer;';
    var ci = _ciLine(v.ci);
    if (v.kind === 'progress') {
      return '<div class="pcard-build-track" data-role="compose-build-track" style="max-width:640px"></div>'
        + (v.url ? '<a href="' + _esc(v.url) + '" target="_blank" rel="noopener" style="font-size:11px">build log ↗</a>' : '')
        + ci;
    }
    if (v.kind === 'ready') {
      return '<button type="button" data-action="compose-build-run" title="' + _esc(v.title) + '" style="' + pill
        + 'background:#e7f6ec;color:#1a7f4b;border-color:#a7dcbc">' + _esc(v.label) + '</button>' + ci;
    }
    if (v.kind === 'register') {
      return '<button type="button" data-action="compose-build-register" title="' + _esc(v.title) + '" style="' + pill
        + 'background:#fff;color:#1e5fa4;border-color:#9fc2e8">' + _esc(v.label) + '</button>'
        + (v.image ? ' <code style="font-size:11px">' + _esc(v.image) + '</code>' : '') + ci;
    }
    if (v.kind === 'needs-admin') {
      return '<span title="' + _esc(v.title) + '" style="' + pill + 'cursor:default;background:#fdf0e3;color:#a15c12;'
        + 'border-color:#f2c99a">' + _esc(v.label) + '</span>'
        + (v.image ? ' <code style="font-size:11px" title="give an administrator this image">' + _esc(v.image) + '</code>' : '')
        + ci;
    }
    if (v.kind === 'failed') {
      return '<span style="font-size:12px;color:#b42318">' + _esc(v.label) + '</span> '
        + (v.url ? '<a href="' + _esc(v.url) + '" target="_blank" rel="noopener" style="font-size:11px">where ↗</a> ' : '')
        + (v.retry ? '<button type="button" data-action="compose-build-' + (v.retry === 'register' ? 'register' : 'start')
          + '" style="' + pill + 'background:#fff;color:#1e5fa4;border-color:#9fc2e8">Try again</button>' : '') + ci;
    }
    return '<button type="button" data-action="compose-build-start" title="' + _esc(v.title) + '"'
      + (busy ? ' disabled' : '') + ' style="' + pill + 'background:#e6f0fb;color:#1e5fa4;border-color:#9fc2e8">'
      + (busy ? 'Committing…' : _esc(v.label)) + '</button>';
  }

  // ---- browser ---------------------------------------------------------------------------------------------------

  var IDLE_AFTER_START_MS = 180000;   // GitHub may list a dispatched run a little after the dispatch answers
  var REREAD_FINAL_MS = 15000;        // a finished or refused status is read again on a later readiness check
  var MAX_BACKOFF_MS = 300000;
  var state = { pf: null, st: null, timer: null, started: {}, startedAt: {}, registered: {}, registerError: null,
                busy: false, inflight: false, failures: 0, readAt: 0, lastPhase: null, runClickAt: 0 };

  function _base() { return root.__BASE_PATH__ || ''; }
  function _readonly() { return !!(root._uiConfig && root._uiConfig.readonly); }
  function _toast(msg, danger) { if (typeof root._showToast === 'function') root._showToast(msg, { danger: !!danger }); }
  function _opts() {
    return { readonly: _readonly(), started: state.started, registerError: state.registerError };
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
        state.registerError = { commit: commit, text: res.body.error || ('HTTP ' + res.status) };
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
    var listed = files.length ? files.slice(0, 15).join('\n') + (files.length > 15 ? '\n… and ' + (files.length - 15) + ' more' : '')
      : '(no uncommitted changes: this commit is built as it is)';
    ask('Commit these changes to ' + (changes.branch || 'the workstream branch') + ', push, and build them for '
        + 'compose-api?\n\n' + listed + '\n\nCommit message:',
        { value: 'workbench: commit changes and build', okLabel: 'Commit and build' })
      .then(function (message) {
        if (message == null) return;
        state.busy = true;
        render();
        return _post('/api/compose-build/start', { message: message, paths: files }).then(function (res) {
          state.busy = false;
          if (res.status === 409 && res.body.reason === 'changes-moved') {
            _toast('The workspace changed since you looked: confirm the new list', true);
            render();
            return _startClicked();
          }
          if (!res.ok) {
            _toast(res.body.error || ('could not start the build (HTTP ' + res.status + ')'), true);
            render();
            return;
          }
          state.started[res.body.commit] = true;
          state.startedAt[res.body.commit] = Date.now();
          _toast('Committed ' + _short(res.body.commit) + ' to ' + res.body.branch
                 + (res.body.dispatched ? '; the image build started' : '; its build was already going'));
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
    var v = view(state.pf, state.st, _opts());
    if (frame && frame.contentWindow) {
      // The loom is served from this origin (/bigraph-loom/); it runs as its own ▶ Run does (loom/src/api.ts onExploreRun)
      // and answers `explore:run-refused` when it cannot (below).
      frame.contentWindow.postMessage({ type: 'explore:run' }, root.location.origin);
      return;
    }
    _toast('Open the card (its run bar) and press ▶ Run: it runs ' + (state.pf && state.pf.environment) + '@' + v.version);
  }

  function render() {
    var slots = root.document ? root.document.querySelectorAll('[data-role="compose-build"]') : [];
    var v = view(state.pf, state.st, _opts());
    var html = markup(v, state.busy);
    for (var i = 0; i < slots.length; i++) {
      var slot = slots[i];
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
      if (!b) return;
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

  var api = { apply: apply, render: render, view: view, progressModel: progressModel, markup: markup };
  root.ComposeBuild = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
