// study-detail.js — wires the six-card Study Detail page to /api/study-* routes.
(function() {
  // Snapshot detection — authoritative and race-free. The body.snapshot class
  // is only added on DOMContentLoaded (walkthrough.js), so any resolve that
  // fires during initial render can read it as false and fall through to the
  // LIVE /api/…?query route, which 404s in a static bundle (→ "Could not
  // resolve"). __DASH_CONFIG__.mode is set synchronously in the inline config
  // script before any async work, so prefer it and keep the class as a
  // fallback. Mirrors the robust check in configure-run.js.
  function _isSnapshot() {
    return document.body.classList.contains('snapshot')
      || !!(window.__DASH_CONFIG__ && window.__DASH_CONFIG__.mode === 'snapshot');
  }
  // ── G3: shared outcome vocabulary (Fable §10.1, §14.1(4)) ────────────────
  // JS mirror of vivarium_workbench/lib/study_page.py's outcome_label/_class/
  // _glyph — SAME token map, so client-rendered outcomes (e.g. verdict pills
  // filled from /api/study-* JSON) read identically to server-rendered ones.
  // Display-only remap; never touches a stored token. Confirmed token
  // families: test/verdict PASS/FAIL/PARTIAL/SKIP/PENDING/GAP, report-card
  // within_tol/drift/mismatch/ungraded, and acceptance-criterion
  // passing/failing/passing-with-caveats/in-progress (case-insensitive).
  // Unknown/missing tokens degrade to "not assessable" — never blank, never
  // throws.
  var _OUTCOME_TOKEN_MAP = {
    PASS: 'met', FAIL: 'not met', PARTIAL: 'conditional-pass',
    SKIP: 'not assessable', PENDING: 'not assessable', GAP: 'not assessable',
    WITHIN_TOL: 'met', DRIFT: 'conditional-pass', MISMATCH: 'not met',
    UNGRADED: 'not assessable',
    PASSING: 'met', FAILING: 'not met', 'PASSING-WITH-CAVEATS': 'conditional-pass',
    'IN-PROGRESS': 'not assessable'
  };
  var _OUTCOME_CLASS = {
    'met': 'met', 'conditional-pass': 'conditional',
    'not met': 'not-met', 'not assessable': 'not-assessable'
  };
  var _OUTCOME_GLYPH = {
    'met': '✓', 'conditional-pass': '◐',
    'not met': '✗', 'not assessable': '○'
  };
  function outcomeLabel(token) {
    var key = (token === null || token === undefined) ? '' : String(token).trim().toUpperCase();
    var v = _OUTCOME_TOKEN_MAP[key];
    return v === undefined ? 'not assessable' : v;
  }
  function outcomeClass(token) { return _OUTCOME_CLASS[outcomeLabel(token)]; }
  function outcomeGlyph(token) { return _OUTCOME_GLYPH[outcomeLabel(token)]; }
  window.outcomeLabel = outcomeLabel;
  window.outcomeClass = outcomeClass;
  window.outcomeGlyph = outcomeGlyph;

  // ── G7: honest attribution from existing fields (Fable §11.2, §14.1(5)) ──
  // JS mirror of vivarium_workbench/lib/study_page.py's actor_kind/_glyph/
  // attribution_text — SAME never-guess-a-name rule, so client-rendered
  // attribution (the feedback_tracked panel below) reads identically to any
  // server-rendered attribution. Only a known LLM/automation naming TOKEN
  // (claude, gpt-4o, ci, ...) flips a recorded name to "agent" — the same
  // category of signal discovery_engine.investigation_close.derive_contributors
  // already uses for git co-authors (there: an email's "noreply@anthropic.com"
  // / "bot" / "ci" substring). Every other non-empty name defaults to "human"
  // — a documented DEFAULT, not a claim about who that person is. Empty/None
  // -> "unattributed" (never blank).
  var _KNOWN_AGENT_NAME_TOKENS = {
    claude: 1, gpt: 1, chatgpt: 1, codex: 1, copilot: 1, gemini: 1, llama: 1,
    mistral: 1, deepseek: 1, qwen: 1, grok: 1, bot: 1, ci: 1
  };
  function actorKind(actor) {
    var s = (actor === null || actor === undefined) ? '' : String(actor).trim();
    if (!s) return 'unattributed';
    var low = s.toLowerCase();
    var firstToken = low.split(/[\s\-_/]+/)[0];
    if (_KNOWN_AGENT_NAME_TOKENS[low] || _KNOWN_AGENT_NAME_TOKENS[firstToken]) return 'agent';
    return 'human';
  }
  var _ACTOR_KIND_GLYPH = {human: '◇', agent: '⚙', unattributed: '○'};
  function actorGlyph(actor) { return _ACTOR_KIND_GLYPH[actorKind(actor)]; }
  function attributionText(actor, when) {
    if (actorKind(actor) === 'unattributed') return 'unattributed';
    var label = String(actor).trim();
    var whenS = when ? String(when).trim() : '';
    return whenS ? ('by ' + label + ' · ' + whenS) : ('by ' + label);
  }
  window.actorKind = actorKind;
  window.actorGlyph = actorGlyph;
  window.attributionText = attributionText;

  function api(method, path, body) {
    return fetch(path, {
      method: method,
      headers: body ? {'Content-Type': 'application/json'} : {},
      body: body ? JSON.stringify(body) : null,
    }).then(function(r) {
      // A proxy, a server older than its JSON error handler, or an error after the response began answers in plain
      // text. Keep the status and the text as the error, never a SyntaxError that reads as a network failure.
      return r.text().then(function(t) {
        var d;
        if (!t) d = r.status >= 400 ? {error: 'HTTP ' + r.status} : {};
        else {
          try { d = JSON.parse(t); }
          catch (e) { d = {error: t.trim().slice(0, 300) || ('HTTP ' + r.status)}; }
        }
        return {status: r.status, body: d};
      });
    });
  }

  // --- Tab navigation ---

  // The `.study-pillar` buttons ARE the tabs (one level, no pillar/member
  // indirection) — each drives _setStudyTab(kind) directly via its data-kind.
  function _setStudyTab(kind) {
    document.querySelectorAll('.study-pillar').forEach(function (b) {
      b.classList.toggle('active', b.dataset.kind === kind);
    });
    document.querySelectorAll('.study-tab-panel').forEach(function (p) {
      p.classList.toggle('active', p.dataset.kind === kind);
    });
    // 5-tab study layout (Phase 1): removed tabs' loaders now fire from the tab
    // that re-homed them, so every re-homed panel's content loads when its new
    // home opens (and never shows an empty box on a subtab switch).
    //  • Visualizations gallery  -> its own Visualizations tab (visualize)
    //  • Readouts + Build        -> Model (compose)
    //  • Results + Analyses      -> Simulations subtabs (simulate)
    //  • Tests                   -> Audit
    if (kind === 'visualize') {
      _loadCharts('viz-charts-panel'); _loadNativeGallery(); _loadRemoteFigures();
    }
    if (kind === 'compose') {
      _loadModelConfig(); _loadModelCards();
      _loadReadouts(); _loadReadoutsDownloadPointer();
      _loadBuild(window._study);
    }
    if (kind === 'simulate') {
      _loadStudySims();
      _loadResults();
      _loadAnalyses(); _loadRemoteAnalyses();
    }
    if (kind === 'audit') {
      _loadTestsPanel(window._study);
      _loadAudit(window._study);
    }
    if (kind === 'conclusions') {
      // Decide tab leads with the plan/lifecycle stepper (server-rendered) +
      // the same readiness gaps as Audit, surfaced here at the top.
      if (window._renderAuditReadiness) window._renderAuditReadiness(window._study);
    }
    if (kind === 'history') {
      _loadStudyHistory(studyName());
    }
    // Textareas measured 0 while their tab was hidden; re-fit the now-visible
    // panel's auto-grow boxes so they show all content without a scrollbar.
    if (window._autoGrowTextareas) window._autoGrowTextareas();
    // Tell the parent workspace which tab is open, so stepping to the prev/next
    // study (rail arrows / graph nav) can re-open it on the SAME tab. Use '*' as
    // the targetOrigin (not window.location.origin): on the vivaworkbench.org
    // shared shell this study page is served from a DIFFERENT origin than its
    // parent (e.g. iframe on vivarium-collective.github.io, parent on
    // vivaworkbench.org), so a same-origin targetOrigin would silently drop the
    // message and tab preservation would break cross-origin. The payload is only
    // a tab name, so broadcasting it is harmless.
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage({ _vwStudyTab: kind }, '*');
      }
    } catch (e) { /* no parent — ignore */ }
  }
  window._setStudyTab = _setStudyTab;

  // Simulations secondary subtabs (Runs | Results | Analysis). The three inner
  // panels all live inside #panel-simulate and their loaders already fire when
  // the Simulations tab opens (see dispatch above), so this only toggles which
  // inner panel is visible — vanilla show/hide, matching the top-level pillars.
  function _setSimSubtab(sub) {
    document.querySelectorAll('.sim-subtab').forEach(function (b) {
      var on = b.dataset.subtab === sub;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    document.querySelectorAll('.sim-subpanel').forEach(function (p) {
      var on = p.dataset.subpanel === sub;
      p.classList.toggle('active', on);
      p.hidden = !on;
    });
    if (window._autoGrowTextareas) window._autoGrowTextareas();
  }
  window._setSimSubtab = _setSimSubtab;

  // Model tab secondary subtabs (Composition | Variants | Interventions |
  // Readouts). All four panels live inside #panel-compose and are rendered at
  // load, so this only toggles visibility — vanilla show/hide, mirroring
  // _setSimSubtab. Readouts loaders fire when the Model tab opens, so no
  // per-subtab dispatch is needed here.
  function _setModelSubtab(sub) {
    document.querySelectorAll('.model-subtab').forEach(function (b) {
      var on = b.dataset.modelsub === sub;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    document.querySelectorAll('.model-subpanel').forEach(function (p) {
      var on = p.dataset.modelsubpanel === sub;
      p.classList.toggle('active', on);
      p.hidden = !on;
    });
    if (sub === 'loom') _mountModelLoom();
    if (window._autoGrowTextareas) window._autoGrowTextareas();
  }
  window._setModelSubtab = _setModelSubtab;

  // When the Loom sub-tab opens, auto-open the FIRST composite card's bigraph
  // (the baseline) so the tab shows a diagram directly — no extra click. The
  // cards render expanded (no "Explore composite" toggle) in the Loom pane; this
  // opens the card's "run · outputs · graph" explore section (via the shared
  // _pcardToggleSec). Idempotent; retries briefly while _loadModelCards resolves.
  function _mountModelLoom() {
    var host = document.getElementById('model-loom-mount');
    if (!host || host.dataset.opened) return;
    var explore = host.querySelector('.pcard-sec-explore');
    if (!explore) {
      _mountModelLoom._tries = (_mountModelLoom._tries || 0) + 1;
      if (_mountModelLoom._tries < 40) return void setTimeout(_mountModelLoom, 150);
      return;
    }
    host.dataset.opened = '1';
    if (!explore.classList.contains('pcard-sec-open')) {
      var head = explore.querySelector('.pcard-sec-head');
      if (head && typeof window._pcardToggleSec === 'function') window._pcardToggleSec(head);
    }
  }
  window._mountModelLoom = _mountModelLoom;

  // Cross-tab link helper (Fable §6 #15, Task C1): a link on any tab can
  // point at an anchor that lives inside a DIFFERENT, currently-hidden tab
  // panel (e.g. an Overview finding's "via test <a>" citing a Tests-tab
  // #bt-<id> row). A plain href="#anchor" silently fails there because the
  // target is inside a display:none panel. Reuses _setStudyTab for the
  // actual show/hide (no duplicated switch logic) and then scrolls once the
  // panel is visible. C2 (findings ledger) wires the primary callers.
  // 5-tab layout: when the anchor lives inside a Simulations subpanel
  // (Results/Analysis), also activate that subtab so the scroll target isn't
  // left inside a hidden subpanel.
  function _gotoStudyTab(kind, anchor) {
    _setStudyTab(kind);
    if (!anchor) return;
    var el = document.getElementById(anchor);
    if (!el) return;
    if (kind === 'simulate') {
      var sp = el.closest && el.closest('.sim-subpanel');
      if (sp && sp.dataset.subpanel) _setSimSubtab(sp.dataset.subpanel);
    }
    if (!el.scrollIntoView) return;
    try { el.scrollIntoView({behavior: 'smooth', block: 'start'}); } catch (e) {}
  }
  window._gotoStudyTab = _gotoStudyTab;

  // Deep-link from an investigation Narrative evidence ref to the exact item in
  // THIS study: a ?ev=<ref> on the study URL resolves to a finding
  // (#finding-<id>, server-rendered on Overview), a behavior test (#bt-<name>,
  // server-rendered on Audit), or a figure (#fig-<slug>, lazily built on the
  // Visualizations tab) — switches to the tab that holds it and scrolls there.
  function _evSlug(s) {
    return String(s == null ? "" : s).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  }
  function _evFlash(el) {
    try { el.classList.remove("ev-flash"); void el.offsetWidth; el.classList.add("ev-flash"); } catch (e) { /* ignore */ }
  }
  function _evWaitFor(id, timeoutMs, cb) {
    var el = document.getElementById(id); if (el) { cb(el); return; }
    var t0 = Date.now();
    var iv = setInterval(function () {
      var e = document.getElementById(id);
      if (e) { clearInterval(iv); cb(e); }
      else if (Date.now() - t0 > timeoutMs) { clearInterval(iv); }
    }, 120);
  }
  function _gotoEvidence(ref) {
    if (!ref) return;
    var slug = _evSlug(ref);
    // Targets present on load (findings on Overview, tests on Audit).
    var immediate = ["finding-" + ref, "finding-" + slug, "bt-" + ref, "bt-" + slug];
    for (var i = 0; i < immediate.length; i++) {
      var el = document.getElementById(immediate[i]);
      if (el) {
        var p = el.closest && el.closest(".study-tab-panel");
        _gotoStudyTab(p && p.dataset.kind ? p.dataset.kind : "overview", el.id);
        (function (hit) { setTimeout(function () { _evFlash(hit); }, 350); })(el);
        return;
      }
    }
    // Otherwise treat it as a figure (lazy-built on the Visualizations tab).
    _setStudyTab("visualize");
    _evWaitFor("fig-" + slug, 4000, function (fe) {
      try { fe.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (e) { /* ignore */ }
      _evFlash(fe);
    });
  }
  window._gotoEvidence = _gotoEvidence;

  // ── Readouts panel (Design's emit CONTRACT) ──────────────────────────────
  // Fetch /api/study-readouts ONCE and render its three blocks (spec §3.1):
  // Emitter & config (#readouts-emitter), Emitted paths (#readouts-table,
  // unchanged id for test-compat), Outputs & shapes (#readouts-shapes). The
  // composite build backing `rows` is ~3s (TTL-cached); the emitter block
  // itself is cheap (spec-only, no build) but rides the same single fetch —
  // no new route. Tolerates failure (leaves a clear empty state, never a
  // silent blank panel).
  var _readoutsLoaded = false;
  function _loadReadouts() {
    if (_readoutsLoaded) return;
    _readoutsLoaded = true;
    var host = document.getElementById('readouts-table');
    var emitterHost = document.getElementById('readouts-emitter');
    if (!host) return;
    var slug = host.getAttribute('data-study') || studyName();
    if (!slug) return;
    var _DS = window.DataSource;
    var _readoutsUrl = (_DS && _DS.readoutsUrl)
      ? _DS.apiUrl(_DS.readoutsUrl(slug))
      : '/api/study-readouts?study=' + encodeURIComponent(slug);
    fetch(_readoutsUrl, {headers: {Accept: 'application/json'}})
      .then(function(r) { return r.ok || r.status === 422 || r.status === 501 ? r.json() : null; })
      .then(function(j) {
        if (emitterHost) emitterHost.innerHTML = _renderEmitterBlock(j && j.emitter);
        if (!j || !Array.isArray(j.rows)) {
          host.innerHTML = '<p class="empty-message">Readouts unavailable.</p>';
          return;
        }
        host.innerHTML = _renderReadoutsTable(j);
      })
      .catch(function() {
        host.innerHTML = '<p class="empty-message">Readouts unavailable.</p>';
        if (emitterHost) emitterHost.innerHTML = '<p class="empty-message">Emitter configuration unavailable.</p>';
      });
  }

  // Block 1: Emitter & config — class/module, interval, buffer, output dir,
  // emit scope. `em` may be absent/partial (a study spec that failed to
  // parse never reaches the emitter block) — degrade to an empty note rather
  // than throw.
  // Compact one-line emitter summary: kind · how often · what it emits → output.
  // Auto-filled from the composite's resolved default emitter (always computable).
  function _renderEmitterBlock(em) {
    var e = escapeHtmlForTests;
    if (!em || !em.name) {
      return '<p class="muted" style="font-size:0.88em">Emitter: default (unresolved).</p>';
    }
    var kind = em.class_name || em.name;
    var every = (em.interval === 1) ? 'every tick'
      : (em.interval === null || em.interval === undefined) ? 'default cadence'
      : ('every ' + e(String(em.interval)) + ' ticks');
    var scope = (em.scope === 'declared') ? 'declared observables' : e(em.scope || 'declared observables');
    var out = em.output_dir ? (' <span class="muted">&rarr;</span> <code style="font-size:0.82em">' + e(em.output_dir) + '</code>') : '';
    var errNote = em.error ? ' <span class="muted" style="color:var(--warn-fg, #92400e)">(' + e(em.error) + ')</span>' : '';
    var sep = '<span class="muted">·</span>';
    return '<div style="font-size:0.9em;color:var(--text-muted, #475569);display:flex;align-items:center;gap:7px;flex-wrap:wrap">'
      + '<span style="font-weight:600;color:var(--text-muted, #334155)">Emitter</span>'
      + '<code style="font-size:0.82em">' + e(kind) + '</code>'
      + sep + '<span>' + every + '</span>'
      + sep + '<span>' + scope + '</span>'
      + out + errNote + '</div>';
  }

  // ── Readouts tab: pointer to the raw-data downloads that live under Results ──
  // Results (data-kind="results") is the "get the raw data" tab — it holds
  // every run's raw emitter store (see _loadResults below). Analysis result
  // files live on the separate Analyses tab (study-spine reorg, spec
  // §1/§3.3/§3.4). Readouts used to render its OWN full download widget
  // here (every run's raw store, one ⬇ each), duplicating those same links.
  // Task C4 replaced that widget with one pointer that jumps to the
  // raw-data group via C1's _gotoStudyTab (E2 repointed it from the 'data'
  // tab to 'simulate'; the spine reorg repoints it again, to 'results').
  // Uses the SAME /api/simulations fetch + (store_path || db_path) filter
  // _loadResults uses, so the pointer only shows up when there's actually
  // something to show — never pointing at an empty tab.
  var _readoutsDownloadPointerLoaded = false;
  function _loadReadoutsDownloadPointer(force) {
    var host = document.getElementById('readouts-download');
    if (!host) return;
    if (_readoutsDownloadPointerLoaded && !force) return;
    _readoutsDownloadPointerLoaded = true;
    var slug = studyName();
    if (!slug) { host.innerHTML = ''; return; }
    var _dsP = window.DataSource;
    var _spUrl = (_dsP && _dsP.simulationsUrl) ? _dsP.apiUrl(_dsP.simulationsUrl(slug))
      : '/api/simulations?study=' + encodeURIComponent(slug);
    fetch(_spUrl, { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        var sims = (_dsP && _dsP.simulationsFilter) ? _dsP.simulationsFilter((j && j.simulations) || [], slug) : ((j && j.simulations) || []);
        var withData = sims.filter(function (s) { return s.run_id && (s.store_path || s.db_path); });
        host.innerHTML = withData.length
          ? '<p class="muted">⬇ Download this study\'s raw run data → '
            + '<a href="#" onclick="_gotoStudyTab(\'simulate\',\'exports-downloads\');return false;">Simulations › Results</a></p>'
          : '';
      })
      .catch(function () { host.innerHTML = ''; });
  }
  window._loadReadoutsDownloadPointer = _loadReadoutsDownloadPointer;

  // --- Analyses tab (Evidence): downloadable Analysis result files (CSV/TSV) ---
  var _analysisOutputsLoaded = false;
  function _fmtBytes(n) {
    if (!n && n !== 0) return '';
    if (n < 1024) return n + ' B';
    var u = ['KB', 'MB', 'GB'], i = -1, v = n;
    do { v /= 1024; i++; } while (v >= 1024 && i < u.length - 1);
    return (v >= 10 ? Math.round(v) : v.toFixed(1)) + ' ' + u[i];
  }
  function _renderAnalysisOutputs(j) {
    var e = escapeHtmlForTests;
    var files = (j && j.files) || [];
    if (!files.length) {
      return '<p class="empty-message">No derived result files. Analysis steps write '
        + '<code>.csv</code>/<code>.tsv</code> tables here when a study runs them; this study’s '
        + 'evidence is assessed by its behavior-test report cards — see <strong>Tests</strong>.</p>';
    }
    // Group by parent dir so ptools/ and per-run analysis tables read cleanly.
    var groups = {}, order = [];
    files.forEach(function (f) {
      var g = f.dir || '(study root)';
      if (!groups[g]) { groups[g] = []; order.push(g); }
      groups[g].push(f);
    });
    var html = '';
    order.forEach(function (g) {
      html += '<div class="data-group" style="margin-bottom:14px">'
        + '<div class="muted" style="font-family:ui-monospace,monospace;font-size:0.82em;'
        + 'margin:0 0 4px 0">' + e(g) + '/</div>'
        + '<table class="data-files-table" style="width:100%;border-collapse:collapse;font-size:0.9em">';
      groups[g].forEach(function (f) {
        html += '<tr style="border-top:1px solid #eef2f6">'
          + '<td style="padding:5px 8px"><a href="' + e(f.download_url) + '">'
          + e(f.name) + '</a></td>'
          + '<td style="padding:5px 8px;text-align:right;color:var(--text-muted, #64748b);white-space:nowrap">'
          + e(_fmtBytes(f.size)) + '</td></tr>';
      });
      html += '</table></div>';
    });
    return html;
  }
  function _loadAnalyses() {
    if (_analysisOutputsLoaded) return;
    _analysisOutputsLoaded = true;
    var host = document.getElementById('data-files');
    if (!host) return;
    var slug = host.getAttribute('data-study') || studyName();
    if (!slug) return;
    fetch('/api/study-analysis-outputs?study=' + encodeURIComponent(slug),
          {headers: {Accept: 'application/json'}})
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || !Array.isArray(j.files)) {
          host.innerHTML = '<p class="empty-message">Result files unavailable.</p>';
          return;
        }
        host.innerHTML = _renderAnalysisOutputs(j);
        var dl = document.getElementById('data-download-all');
        if (dl) dl.style.display = j.files.length ? '' : 'none';
      })
      .catch(function () {
        host.innerHTML = '<p class="empty-message">Result files unavailable.</p>';
      });
  }
  window._loadAnalyses = _loadAnalyses;

  // Whether to ask for the remote figure gallery (/api/study-remote-figures):
  // only when the active backends declare `artifacts` (docs/backend-adapters.md
  // §2.1, step P3 F2). Features only HIDE this optional panel; when they are
  // unknown (no BackendFeatures, a failed fetch) the page asks as before, and
  // the read-only snapshot bundle keeps its old behaviour without consulting them.
  var _GALLERY_NOT_OFFERED = {};
  function _remoteGalleryOffered() {
    var bf = window.BackendFeatures;
    if (_isSnapshot() || !bf || typeof bf.ready !== 'function') return Promise.resolve(true);
    return bf.ready().then(
      function (st) { return !st || !st.known || (st.features || []).indexOf('artifacts') !== -1; },
      function () { return true; });
  }

  // Analyses tab: list the study's completed remote sims' ptools/EcoCyc overlay
  // .tsv files for download, read from their S3 result_uri via the remote
  // setting (complements the local "Analysis result files" above and the
  // figures in the Visualizations tab). Silent when unavailable.
  var _remoteAnalysesLoaded = false;
  function _loadRemoteAnalyses() {
    var anchor = document.getElementById('data-files');
    if (!anchor || _remoteAnalysesLoaded) return;
    _remoteAnalysesLoaded = true;
    var slug = anchor.getAttribute('data-study') || studyName();
    if (!slug) return;
    var panel = document.getElementById('remote-analyses-panel');
    if (!panel) {
      panel = document.createElement('div');
      panel.id = 'remote-analyses-panel';
      anchor.parentNode.insertBefore(panel, anchor.nextSibling);
    }
    _remoteGalleryOffered()
      .then(function (offered) {
        // Not offered: stay loaded (nothing to retry) and leave the panel empty.
        if (!offered) return _GALLERY_NOT_OFFERED;
        return fetch('/api/study-remote-figures?study=' + encodeURIComponent(slug) + '&limit=8')
          .then(function (r) { return r.ok ? r.json() : { available: false }; });
      })
      .then(function (d) {
        if (d === _GALLERY_NOT_OFFERED) return;
        if (!d || !d.available || !(d.sims || []).length) {
          panel.innerHTML = (d && d.reason === 's3-auth-error' && d.total_completed_remote_sims)
            ? '<p class="muted" style="margin:10px 0">' + d.total_completed_remote_sims
              + ' completed remote sim(s) have ptools/figures on S3, but the server can’t read them '
              + '— check the workbench host’s AWS credentials.</p>'
            : '';
          _remoteAnalysesLoaded = false; return;
        }
        var enc = encodeURIComponent, esc = escapeHtmlForTests;
        var rows = (d.sims || []).map(function (s) {
          return (s.analyses || []).map(function (a) {
            var links = (a.ptools || []).map(function (pp) {
              var fname = pp.replace(/^ptools\//, '');
              var url = '/api/remote-analysis-figure?simulation_id=' + enc(s.simulation_id)
                + '&analysis=' + enc(a.name) + '&path=' + enc(pp) + '&study=' + enc(slug);
              return '<li><a href="' + url + '" download="' + esc(fname) + '">' + esc(fname) + '</a></li>';
            }).join('');
            var more = a.n_ptools > (a.ptools || []).length
              ? ' <span class="muted">(showing ' + (a.ptools || []).length + ' of ' + a.n_ptools + ')</span>' : '';
            return '<div style="margin:10px 0">'
              + '<div style="font-weight:600">' + esc(s.sim_name) + '</div>'
              + '<div class="muted" style="font-size:0.85em">' + esc(a.name) + ' — '
              + a.n_ptools + ' ptools · ' + a.n_figures + ' figures' + more + '</div>'
              + '<ul style="columns:3;-webkit-columns:3;font-size:0.82em;margin:4px 0">' + links + '</ul>'
              + '</div>';
          }).join('');
        }).join('');
        panel.innerHTML =
          '<h4 style="margin-top:18px">Remote ptools / EcoCyc overlays (S3)</h4>'
          + '<p class="muted">Rendered on the remote backend, read from S3 via the remote setting — showing '
          + d.shown_sims + ' of ' + d.total_completed_remote_sims
          + ' completed remote sims. Rendered figures are in the Visualizations tab.</p>'
          + rows;
      })
      .catch(function () { panel.innerHTML = ''; _remoteAnalysesLoaded = false; });
  }
  window._loadRemoteAnalyses = _loadRemoteAnalyses;

  function _emitStatusBadge(status) {
    var e = escapeHtmlForTests;
    var styles = {
      emitted:          {bg: '#d1fae5', fg: '#065f46', bd: '#6ee7b7', glyph: '✓', label: 'emitted'},
      not_in_emit_plan: {bg: 'var(--err-bg, #fee2e2)', fg: 'var(--err-fg, #991b1b)', bd: '#fca5a5', glyph: '✗', label: 'not in emit plan'},
      derived:          {bg: 'var(--chip, #f1f5f9)', fg: 'var(--text-muted, #475569)', bd: 'var(--border, #cbd5e1)', glyph: '⏳', label: 'derived'},
    };
    var s = styles[status] || styles.derived;
    return '<span style="display:inline-block;padding:2px 8px;border-radius:9999px;background:'
      + s.bg + ';color:' + s.fg + ';border:1px solid ' + s.bd + '">' + s.glyph + ' ' + e(s.label) + '</span>';
  }

  function _renderReadoutsTable(j) {
    var e = escapeHtmlForTests;
    var note = j.note ? '<p class="muted" style="color:var(--warn-fg, #92400e)">' + e(j.note) + '</p>' : '';
    var rows = j.rows || [];
    var idxHtml = function (o) {
      return o.index_by ? '<code style="font-size:0.85em;">' + e(o.index_by.type) + '=' + e(o.index_by.value) + '</code>'
                         : '<span class="muted">—</span>';
    };
    // Column defs — `html` is the same accessor used to render the cell, so
    // dropEmptyColumns() (Fable A #2 / spec R3) can judge emptiness from the
    // exact rendered content. Name/Store path/Emitted? have no accessor and
    // always stay; Indexed by/Units/Description are the columns that go
    // empty for studies that don't populate them.
    var cols = [
      { id: 'name', label: 'Name' },
      { id: 'store_path', label: 'Store path' },
      { id: 'emitted', label: 'Emitted?' },
      { id: 'indexed_by', label: 'Indexed by', html: idxHtml },
      { id: 'units', label: 'Units', html: function (o) { return e(o.units || ''); } },
      { id: 'description', label: 'Description', html: function (o) { return e(o.description || ''); } },
    ];
    var dropEmptyColumns = (window.SimTable && window.SimTable.dropEmptyColumns) || function (r, c) { return c; };
    cols = dropEmptyColumns(rows, cols);
    var keep = {};
    cols.forEach(function (c) { keep[c.id] = true; });
    var head = '<table class="observables-table" style="width:100%; border-collapse: collapse;"><thead><tr>'
      + cols.map(function(c) {
          return '<th style="text-align:left; padding:6px; border-bottom:1px solid var(--border, #e2e8f0);">' + c.label + '</th>';
        }).join('') + '</tr></thead><tbody>';
    var body = rows.map(function(o) {
      var tds = '';
      if (keep.name) tds += '<td style="padding:6px; vertical-align:top;"><code>' + e(o.name) + '</code></td>';
      if (keep.store_path) tds += '<td style="padding:6px; vertical-align:top;"><code style="font-size:0.85em;">' + e(o.store_path || '') + '</code></td>';
      if (keep.emitted) tds += '<td style="padding:6px; vertical-align:top; font-size:0.75em;">' + _emitStatusBadge(o.emit_status) + '</td>';
      if (keep.indexed_by) tds += '<td style="padding:6px; vertical-align:top;">' + idxHtml(o) + '</td>';
      if (keep.units) tds += '<td style="padding:6px; vertical-align:top; font-size:0.9em;">' + e(o.units || '') + '</td>';
      if (keep.description) tds += '<td style="padding:6px; vertical-align:top; max-width:380px; font-size:0.9em;">' + e(o.description || '') + '</td>';
      return '<tr style="border-bottom:1px solid var(--chip, #f1f5f9);" data-readout="' + e(o.name) + '">' + tds + '</tr>';
    }).join('');
    return note + head + body + '</tbody></table>';
  }

  // ── Charts panel: inline SVGs from /api/study-charts ─────────────────────
  // Lives in the Visualizations tab only. Memoized per panel id.
  // Merges two sources returned by the server:
  //   live   — generated from runs.db at request time
  //   static — pre-rendered SVGs under studies/<name>/charts/
  var _chartsLoadedFor = {};
  // Task E3 (per-run hub): small caches so _showRunDetail can FILTER the
  // study's already-fetched figure sources to one run, instead of firing a
  // new per-row request. Populated by _loadNativeGallery/_loadCharts once
  // their (memoized) fetches settle; `undefined` means "not fetched yet".
  //   _nativeGalleryRunId — build_study_native_gallery attaches ONE run_id to
  //     the whole gallery (the study's latest completed run); null when none.
  //   _chartsCache — the study-charts payload's `charts` array, each item's
  //     `run_id` populated only when genuinely derivable (V3).
  var _nativeGalleryRunId;
  var _chartsCache;
  // The run row currently shown in #study-run-detail, or null when closed —
  // lets a late-arriving async figure fetch refresh an already-open panel.
  var _currentRunDetailRow = null;
  // Fable §4.5 (Task V2/V3): one `.figure-card` shell shared with the native
  // gallery / embed sources — a bordered figure container + a muted
  // caption-row footer (source chip + title + optional run link), not the
  // old boxed `.chart-card` with its own title bar. `c.run_id` is populated
  // by build_study_charts_payload only when genuinely derivable (a static
  // chart's stamped meta sidecar) — this render is conditional on it so a
  // chart with no recorded provenance omits the link rather than fabricate
  // one (Task V3).
  // Auto-height resizer (Task V6): grows a figure iframe to its content so a
  // three.js canvas / self-contained HTML figure isn't clipped inside a fixed
  // box. Two extra steps kill the innermost of the nested-scrollbar bug without
  // ever feedback-looping on elastic (height:100%) Plotly content:
  //   1. zero the figure document's default 8px body margin — that margin made
  //      documentElement.scrollHeight sit ~8px above the fitted body height, so
  //      the figure kept an 8px scrollbar (and made a re-fitting observer run
  //      away, +8px per tick, as the margin compounded);
  //   2. hide the figure documentElement's own overflow, so any residual px is
  //      clipped rather than shown as a scrollbar.
  // One-shot (no ResizeObserver): elastic Plotly fills whatever height we set,
  // so continuous re-fitting is circular — a single measure is correct and safe.
  // Exposed on window so the server-rendered embed_visualizations iframes
  // (templates/study-detail.html) share ONE implementation and can't drift.
  // True content height of a same-origin figure document, measured ROBUSTLY
  // regardless of how the embedded HTML was written. The recurring runaway-
  // whitespace bug: Plotly's write_html(full_html=True) injects
  // `html,body{height:100%}`, so the body FILLS the iframe and body/html
  // scrollHeight reports the iframe's own (growing) height, never the plot's.
  // We neutralize that here — in the workbench embed layer — so NO workspace has
  // to fix its write_html or regenerate charts: force html+body to height:auto
  // (overriding the injected 100%), then measure the lowest rendered point of the
  // body's children. documentElement.scrollHeight is deliberately NOT used — in a
  // standalone figure doc it reports the viewport minimum, not the content.
  function _measureFigureHeight(d, b, e) {
    if (e) { e.style.overflow = 'hidden'; e.style.height = 'auto'; }
    if (b) { b.style.margin = '0'; b.style.height = 'auto'; }
    var h = 0;
    if (b) {
      var kids = b.children;
      for (var i = 0; i < kids.length; i++) {
        var bottom = kids[i].getBoundingClientRect().bottom;
        if (bottom > h) h = bottom;
      }
      h = Math.ceil(h);
      if (!(h > 0)) h = b.scrollHeight || 0;
    }
    return h;
  }

  function _fitFigureFrame(f) {
    try {
      var d = f.contentDocument; if (!d) return;
      var b = d.body, e = d.documentElement;
      var bStyle = b && d.defaultView && d.defaultView.getComputedStyle ? d.defaultView.getComputedStyle(b) : null;
      // A figure that DELIBERATELY pins a fixed body height with hidden overflow
      // is honored as-is (no content measurement).
      var pinnedH = 0;
      if (bStyle && (bStyle.overflow || '').indexOf('hidden') >= 0) {
        var hm = (bStyle.height || '').match(/^(\d+(?:\.\d+)?)px$/);
        if (hm) pinnedH = Math.round(parseFloat(hm[1]));
      }
      if (pinnedH > 0) {
        if (b) b.style.margin = '0';
        if (e) e.style.overflow = 'hidden';
        f.style.height = pinnedH + 'px';
        return;
      }
      // Otherwise neutralize elastic (height:100%) content and fit to the plot.
      // Re-measure a few times: Plotly/Vega lay out asynchronously, so the onload
      // measure can precede the final plot height. Forcing height:auto removes the
      // elasticity, so these re-measures CONVERGE instead of running away (the
      // reason the earlier one-shot version couldn't use a resizer).
      // An IMAGE-ONLY panel (a native loom SVG / raster, rendered by
      // study_native_gallery._normalize_panel as a single <img>) can be far
      // taller than the window. Cap the image to a fraction of the viewport
      // height — scaled DOWN, aspect preserved — so the whole figure fits in the
      // window instead of forcing a long scroll. Scoped to single-<img> docs so
      // Plotly/Vega panels keep their content-height fit (the branch below).
      var ow = f.ownerDocument && f.ownerDocument.defaultView;
      var onlyImg = null;
      try {
        if (d.querySelectorAll('img').length === 1
            && !d.querySelector('svg,canvas,iframe,table,.plotly,.js-plotly-plot')) {
          onlyImg = d.querySelector('img');
        }
      } catch (ei) { onlyImg = null; }
      var apply = function () {
        if (onlyImg) {
          var capPx = Math.round((ow && ow.innerHeight ? ow.innerHeight : 900) * 0.82);
          onlyImg.style.maxWidth = '100%';
          onlyImg.style.maxHeight = capPx + 'px';
          onlyImg.style.height = 'auto';
          onlyImg.style.width = 'auto';
          onlyImg.style.display = 'block';
          onlyImg.style.margin = '0 auto';
          if (b) b.style.margin = '0';
          if (e) e.style.overflow = 'hidden';
          var ih = Math.ceil(onlyImg.getBoundingClientRect().height || 0);
          if (ih > 0) f.style.height = ih + 'px';
          return;
        }
        var h = _measureFigureHeight(d, b, e);
        if (h > 0) f.style.height = h + 'px';
      };
      apply();
      var w = f.ownerDocument && f.ownerDocument.defaultView;
      if (w) {
        w.requestAnimationFrame(apply);
        w.setTimeout(apply, 250);
        w.setTimeout(apply, 700);
      }
    } catch (e) {}
  }
  window.__fitFigureFrame = _fitFigureFrame;
  var _FIGURE_IFRAME_ONLOAD = "window.__fitFigureFrame&&window.__fitFigureFrame(this)";

  // Render the declared (study.yaml `visualizations:`) charts, optionally
  // grouped under collapsible headers when entries carry a `group:` field
  // (#1674). A study that uses no groups is byte-identical to the old flat
  // list; charts without a group render flat (before any group sections),
  // exactly as before. Groups appear in first-appearance order.
  function _renderDeclaredCharts(declared) {
    var anyGroup = declared.some(function (c) {
      return c.group != null && String(c.group).trim() !== '';
    });
    if (!anyGroup) return declared.map(_renderChartCard).join('');
    var ungrouped = [], order = [], buckets = {};
    declared.forEach(function (c) {
      var g = (c.group != null) ? String(c.group).trim() : '';
      if (!g) { ungrouped.push(c); return; }
      if (!buckets[g]) { buckets[g] = []; order.push(g); }
      buckets[g].push(c);
    });
    var html = ungrouped.length ? ungrouped.map(_renderChartCard).join('') : '';
    html += order.map(function (g) {
      return '<details class="rawgroup viz-group" open style="margin:12px 0">' +
        '<summary style="cursor:pointer;font-weight:600;padding:4px 0">' +
        escapeHtmlForTests(g) +
        ' <span class="muted" style="font-weight:400;font-size:0.85em">(' +
        buckets[g].length + ')</span></summary>' +
        '<div class="viz-group-body">' + buckets[g].map(_renderChartCard).join('') +
        '</div></details>';
    }).join('');
    return html;
  }

  function _renderChartCard(c) {
    // c.svg=inline svg; c.img=data-URI <img>; a declared threejs:/html: figure
    // carries c.iframe_url (live) OR c.srcdoc (self-contained, static publish —
    // publish._inline_declared_iframe_figures). Both render as an iframe embed.
    var title = c.title || c.key || 'figure';
    var media = c.srcdoc
      ? '<iframe srcdoc="' + escapeHtmlForTests(c.srcdoc) + '" '
        + 'class="figure-media-frame figure-media-frame--embed" '
        + 'loading="lazy" title="' + escapeHtmlForTests(title) + '" '
        + 'onload="' + _FIGURE_IFRAME_ONLOAD + '"'
        + '></iframe>'
      : (c.iframe_url
      ? '<iframe src="' + escapeHtmlForTests(c.iframe_url) + '" '
        + 'class="figure-media-frame figure-media-frame--embed" '
        + 'loading="lazy" title="' + escapeHtmlForTests(title) + '" '
        + 'onload="' + _FIGURE_IFRAME_ONLOAD + '"'
        + '></iframe>'
      : (c.img
        ? '<img class="chart-img figure-media" src="' + c.img + '" alt="' + (c.key || 'chart') + '" loading="lazy">'
        : (c.svg ? _svgImg(c)
        : (c.snapshot_unavailable
          // A declared interactive figure that couldn't be materialized into
          // this static snapshot (publish._inline_declared_iframe_figures). Show
          // a placeholder instead of a dead iframe that 404s.
          ? '<div class="figure-media figure-unavailable"><p class="empty-message">'
            + 'Interactive visualization — available in the live workbench.</p></div>'
          : ''))));
    var desc = c.caption ? '<div class="chart-caption">' + c.caption + '</div>' : '';
    var runLink = c.run_id
      ? '<a href="#" class="figure-run-link" data-run-id="' + escapeHtmlForTests(String(c.run_id)) + '">from run '
        + escapeHtmlForTests(String(c.run_id)) + ' ↗</a>'
      : '';
    return '<div class="figure-card">' + media + desc
      + '<div class="figure-caption-row">'
      + '<span class="figure-source-chip">chart</span>'
      + (c.title ? '<span class="figure-title">' + ((c.iframe_url || c.srcdoc) ? escapeHtmlForTests(c.title) : c.title) + '</span>' : '')
      + runLink
      + '</div></div>';
  }

  // Render a chart SVG as an <img> data-URI rather than inline markup.
  // Loom figure SVGs embed their nodes as <foreignObject> HTML; WebKit renders
  // foreignObject at intrinsic size when the SVG is inlined (it ignores the
  // viewBox→viewport scale for it), so the graph overflows its card. As an <img>
  // the browser rasterizes the whole document (foreignObject included) and
  // scales it with plain `max-width` — correct in every engine, shrink-only, so
  // a small figure keeps its native size instead of being blown up to the card
  // width. encodeURIComponent (not base64) keeps the UTF-8 math glyphs intact.
  function _svgImg(c) {
    return '<img class="figure-svg-img" alt="' + (c.key || 'figure') + '" loading="lazy" '
      + 'src="data:image/svg+xml,' + encodeURIComponent(c.svg) + '">';
  }

  // "↓ visualizations" download. The button's markup lives in the study-detail
  // shell but its handler was only defined in walkthrough.js — which the shell
  // does NOT load — so the inline onclick threw ReferenceError and the button
  // silently did nothing. Define it here (the shell loads study-detail.js).
  // Probe first: the zip only holds declared IMAGE files, and in a snapshot an
  // absent file 404s; a bare <a download> to a 404 reads as a broken button.
  // (The "↓ Figures" jump button + _vivStudyJumpToFigures were removed — the
  // figures now live in their own Visualizations tab, opened via _setStudyTab.)

  // Study Export "open in browser" variants — mirror the investigation Export:
  // open the study's self-contained report / runnable notebook inline in a new
  // tab, and "open figures" switches to the study's Visualizations tab (its
  // in-page figure view). The download counterparts stay _vivStudy*FromCard.
  function _hideStudyExportMenu(){ var m = document.getElementById('study-export-menu'); if (m) m.style.display = 'none'; }
  window._vivStudyReportOpen = function (ev, slug) {
    if (ev && ev.stopPropagation) ev.stopPropagation(); _hideStudyExportMenu();
    window.open((window.__BASE_PATH__ || "") + '/api/study-report/' + encodeURIComponent(slug), '_blank', 'noopener');
  };
  window._vivStudyReportDownload = function (ev, slug) {
    if (ev && ev.stopPropagation) ev.stopPropagation(); _hideStudyExportMenu();
    window.open((window.__BASE_PATH__ || "") + '/api/study-report/' + encodeURIComponent(slug) + '?download=1', '_blank', 'noopener');
  };
  window._vivStudyNotebookOpen = function (ev, slug) {
    if (ev && ev.stopPropagation) ev.stopPropagation(); _hideStudyExportMenu();
    window.open((window.__BASE_PATH__ || "") + '/api/study/' + encodeURIComponent(slug) + '/notebook?download=0', '_blank', 'noopener');
  };
  window._vivStudyFiguresOpen = function (ev, slug) {
    if (ev && ev.stopPropagation) ev.stopPropagation(); _hideStudyExportMenu();
    // Mirror the investigation "Figures → Open in browser": open a self-contained
    // figure gallery in a NEW TAB (data:-URI figures live; the extracted gallery
    // in a snapshot), rather than only flipping the in-page Visualizations tab.
    var c = window.__DASH_CONFIG__ || {};
    var base = c.basePath || '';
    var url = (c.mode === 'snapshot')
      ? base + '/figures/studies/' + encodeURIComponent(slug) + '/index.html'
      : (window.__BASE_PATH__ || '') + '/api/study/' + encodeURIComponent(slug) + '/figures.html';
    window.open(url, '_blank', 'noopener');
  };

  window._vivStudyFiguresFromCard = function (ev, slug) {
    if (ev && ev.stopPropagation) ev.stopPropagation();
    var c = window.__DASH_CONFIG__ || {};
    var base = c.basePath || '';
    var url = (c.mode === 'snapshot')
      ? base + '/figures/studies/' + encodeURIComponent(slug) + '.zip'
      : '/api/study/' + encodeURIComponent(slug) + '/outputs.zip';
    function _notify(msg) {
      if (typeof window._showToast === 'function') window._showToast(msg);
      else window.alert(msg);
    }
    fetch(url).then(function (r) {
      if (!r.ok) {
        _notify('No downloadable outputs for "' + slug + '" '
          + '(no figures or embedded HTML reports).');
        return null;
      }
      return r.blob();
    }).then(function (blob) {
      if (!blob) return;
      var href = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = href; a.download = slug + '-outputs.zip';
      document.body.appendChild(a); a.click(); document.body.removeChild(a);
      window.setTimeout(function () { URL.revokeObjectURL(href); }, 1000);
    }).catch(function (e) { _notify('Outputs download failed: ' + e); });
  };
  // Figures tab (Fable A #3): the empty state is computed over the UNION of
  // the three figure sources — native gallery, embed_visualizations iframes
  // (server-rendered, present in the DOM from page load), and latest-run
  // charts — instead of each source painting its own "no figures" text.
  // _loadNativeGallery used to write "No figures yet." into its own panel
  // whenever ITS fetch came back empty, even when embeds/charts below it had
  // real content. Each async loader now reports whether it produced content;
  // the shared #figures-empty-message only appears once both async sources
  // have reported AND neither they nor the (synchronous) embeds have any.
  var _figuresSourceState = { native: null, charts: null };
  function _figuresHasEmbeds() {
    return !!document.querySelector('#visualize-section .embed-viz-card');
  }
  function _updateFiguresEmptyState() {
    var msg = document.getElementById('figures-empty-message');
    if (!msg) return;
    var allReported = _figuresSourceState.native !== null && _figuresSourceState.charts !== null;
    var allEmpty = allReported && !_figuresSourceState.native && !_figuresSourceState.charts && !_figuresHasEmbeds();
    msg.style.display = allEmpty ? '' : 'none';
  }

  // Figure caption run-links (Fable §4.5, Task V2): a `.figure-card`'s
  // caption row carries a `from run <id> ↗` link, built by each source's
  // card markup as `<a class="figure-run-link" data-run-id="...">` when a
  // run_id is available. Wiring the click via a delegated listener AFTER
  // innerHTML is set (rather than an inline onclick with the id baked into
  // the attribute string) avoids round-tripping the id through HTML
  // attribute parsing before it reaches JS.
  function _wireFigureRunLinks(container) {
    if (!container) return;
    container.querySelectorAll('.figure-run-link[data-run-id]').forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.preventDefault();
        _gotoStudyTab('simulate', 'run-' + a.getAttribute('data-run-id'));
      });
    });
  }

  // Task E3: figures for ONE run, reusing the three existing figure sources
  // (never forking a new card renderer) filtered to `run_id`:
  //   - embeds (study.embed_visualizations) — server-rendered synchronously
  //     into #visualize-section at page load, so no "not loaded yet" state;
  //     filtered by the run-link each card already carries (V3).
  //   - native gallery — async, ONE run_id shared by every panel, so a match
  //     means the WHOLE rendered gallery panel belongs to this run; reuses
  //     the already-rendered #native-gallery-panel markup verbatim.
  //   - charts — async, per-item run_id (V3); reuses _renderChartCard(c).
  function _figureCardsForRun(runId) {
    var cards = [];
    if (!runId) return cards;
    document.querySelectorAll('#visualize-section .embed-viz-card').forEach(function (card) {
      var link = card.querySelector('.figure-run-link[data-run-id]');
      if (link && link.getAttribute('data-run-id') === String(runId)) cards.push(card.outerHTML);
    });
    if (_nativeGalleryRunId !== undefined && _nativeGalleryRunId !== null
        && String(_nativeGalleryRunId) === String(runId)) {
      var ngPanel = document.getElementById('native-gallery-panel');
      if (ngPanel && ngPanel.innerHTML) cards.push(ngPanel.innerHTML);
    }
    if (_chartsCache) {
      _chartsCache.forEach(function (c) {
        if (c && c.run_id != null && String(c.run_id) === String(runId)) cards.push(_renderChartCard(c));
      });
    }
    return cards;
  }

  // Renders the Figures sub-section for _showRunDetail. Cheap + lazy: the
  // native-gallery/charts sources are only fetched once (memoized), reused
  // across every row-open; if neither has settled yet, this kicks off the
  // SAME loaders the Visualizations tab uses (a redundant call is a no-op)
  // and shows a quiet pointer instead of blocking. Absent (not-yet-loaded)
  // is distinguished from empty (loaded, genuinely no match) so "no figures
  // for this run" is only shown once we actually know that.
  function _runDetailFiguresHtml(row) {
    var runId = row.run_id || '';
    var cards = _figureCardsForRun(runId);
    if (cards.length) {
      return {
        count: cards.length,
        html: '<div style="display:flex;flex-wrap:wrap;gap:10px">' + cards.join('') + '</div>',
      };
    }
    var settled = (_nativeGalleryRunId !== undefined) && (_chartsCache !== undefined);
    if (!settled) {
      _loadNativeGallery();
      _loadCharts('viz-charts-panel');
      return {
        count: 0,
        html: '<p class="muted" style="margin:0;font-size:0.85em">figures load on the Overview tab</p>',
      };
    }
    return {
      count: 0,
      html: '<p class="muted" style="margin:0;font-size:0.85em">no figures for this run</p>',
    };
  }

  // Once a late (async) native-gallery/charts fetch settles, refresh an
  // already-open run-detail panel in place — guarded on the mount still
  // being in the DOM (closing the panel clears #run-detail-figures, so a
  // stale notification after close is a harmless no-op, never a throw).
  function _notifyFigureDataAvailable() {
    if (!_currentRunDetailRow) return;
    var mount = document.getElementById('run-detail-figures');
    if (!mount) return;
    var r = _runDetailFiguresHtml(_currentRunDetailRow);
    mount.innerHTML = r.html;
    _wireFigureRunLinks(mount);
  }

  // Task E3: report cards are STUDY-level — report_card_urls is keyed by
  // card name (see _renderRichReportCard below), with no run_id anywhere in
  // its shape. So this never fabricates a per-run association; it's a
  // compact pointer to the Tests tab, where every card already renders
  // inline (C6, _bindReportCardRowExpanders).
  function _runDetailReportCardsHtml() {
    var urls = (window._study && window._study.report_card_urls) || {};
    var n = Object.keys(urls).length;
    if (!n) {
      return '<p class="muted" style="margin:0;font-size:0.85em">no report cards for this study</p>';
    }
    return '<p class="muted" style="margin:0;font-size:0.85em">' + n + ' report card'
      + (n === 1 ? '' : 's') + ' for this study — '
      + '<a href="#" onclick="_gotoStudyTab(\'audit\');return false;">view on the Audit tab</a></p>';
  }

  // Task E3: compact results/analysis line — surfaces values already known
  // (figure count just rendered above, whether a raw store exists, step
  // count already shown in the metadata block) rather than computing
  // anything new.
  function _runDetailResultsSummaryHtml(row, figureCount, hasData) {
    var e = window.SimTable.esc;
    var bits = [
      figureCount ? (figureCount + ' figure' + (figureCount === 1 ? '' : 's') + ' above') : 'no figures for this run',
      hasData ? 'raw store available (⬇ Data)' : 'no persisted store',
    ];
    if (row.n_steps != null) bits.push(row.n_steps + ' steps');
    return '<p class="muted" style="margin:0;font-size:0.85em">'
      + bits.map(function (b) { return e(String(b)); }).join(' · ') + '</p>';
  }

  // Baseline native-analysis gallery — the study's latest completed run's
  // viz.json panels (mass fractions, cell mass, replication, …). Each panel is
  // a self-contained Altair/Plotly doc, so it renders in its own srcdoc iframe
  // (innerHTML would not execute the embedded vega/plotly <script> tags).
  var _nativeGalleryLoaded = false;
  var _remoteFiguresLoaded = false;

  // Visualizations tab: render the study's completed remote sims' rendered
  // figures straight from their S3 result_uri (via /api/study-remote-figures +
  // /api/remote-analysis-figure). This is the "accessible through the remote
  // setting" path — figures live on S3, not landed locally. Volume-capped
  // server-side; degrades silently to nothing when unavailable (no creds,
  // local-only workspace, or a study with no remote figures).
  function _loadRemoteFigures() {
    var anchor = document.getElementById('native-gallery-panel');
    if (!anchor || _remoteFiguresLoaded) return;
    _remoteFiguresLoaded = true;
    var slug = studyName();
    var panel = document.getElementById('remote-figures-panel');
    if (!panel) {
      panel = document.createElement('div');
      panel.id = 'remote-figures-panel';
      anchor.parentNode.insertBefore(panel, anchor.nextSibling);
    }
    _remoteGalleryOffered()
      .then(function (offered) {
        // Not offered: stay loaded (nothing to retry) and leave the panel empty.
        if (!offered) return _GALLERY_NOT_OFFERED;
        return fetch('/api/study-remote-figures?study=' + encodeURIComponent(slug) + '&limit=8')
          .then(function (r) { return r.ok ? r.json() : { available: false }; });
      })
      .then(function (d) {
        if (d === _GALLERY_NOT_OFFERED) return;
        if (!d || !d.available || !(d.sims || []).length) {
          panel.innerHTML = (d && d.reason === 's3-auth-error' && d.total_completed_remote_sims)
            ? '<p class="muted" style="margin:10px 0">' + d.total_completed_remote_sims
              + ' completed remote sim(s) have figures on S3, but the server can’t read them '
              + '— check the workbench host’s AWS credentials.</p>'
            : '';
          _remoteFiguresLoaded = false; return;
        }
        var enc = encodeURIComponent;
        var cards = [];
        (d.sims || []).forEach(function (s) {
          (s.analyses || []).forEach(function (a) {
            (a.figures || []).forEach(function (fp) {
              var url = '/api/remote-analysis-figure?simulation_id=' + enc(s.simulation_id)
                + '&analysis=' + enc(a.name) + '&path=' + enc(fp) + '&study=' + enc(slug);
              cards.push('<div class="figure-card">'
                + '<iframe src="' + url + '" loading="lazy" '
                + 'class="figure-media-frame figure-media-frame--native"></iframe>'
                + '<div class="figure-caption-row">'
                + '<span class="figure-source-chip">remote · S3</span>'
                + '<span class="figure-title">'
                + escapeHtmlForTests(s.sim_name + ' · ' + fp.replace(/^viz\//, '')) + '</span>'
                + '<span class="muted" style="margin-left:6px">(' + a.n_figures
                + ' figs · ' + a.n_ptools + ' ptools)</span>'
                + '</div></div>');
            });
          });
        });
        panel.innerHTML =
          '<div class="figure-section-head" style="font-weight:600;margin:10px 0 6px">'
          + 'Remote analysis figures (S3) — showing ' + d.shown_sims + ' of '
          + d.total_completed_remote_sims + ' completed remote sims</div>'
          + cards.join('');
        _figuresSourceState.native = true;
        _updateFiguresEmptyState();
      })
      .catch(function () { panel.innerHTML = ''; _remoteFiguresLoaded = false; });
  }
  window._loadRemoteFigures = _loadRemoteFigures;
  // Overview "key figure": embed this study's first native-gallery panel (the
  // headline plotly) inline on the Overview, isolated in an iframe so its
  // bundled plotly doesn't touch the page. Degrades to hidden when no run/panel.
  var _overviewKeyFigureLoaded = false;
  function _loadOverviewKeyFigure() {
    var host = document.getElementById('overview-key-figure');
    if (!host || _overviewKeyFigureLoaded) return;
    _overviewKeyFigureLoaded = true;
    fetch(window.DataSource.nativeGalleryUrl(studyName()))
      .then(function (r) { return r.ok ? r.json() : { panels: {} }; })
      .then(function (d) {
        var panels = (d && d.panels) || {};
        var names = Object.keys(panels);
        if (!names.length) { host.style.display = 'none'; return; }
        var ifr = document.createElement('iframe');
        ifr.setAttribute('title', names[0]);
        ifr.setAttribute('loading', 'lazy');
        ifr.srcdoc = panels[names[0]];
        host.innerHTML = '';
        host.appendChild(ifr);
        var cap = document.createElement('div');
        cap.className = 'ov-keyfig-cap';
        cap.textContent = 'Key figure — ' + names[0] + ' · full set in Visualizations';
        host.appendChild(cap);
      })
      .catch(function () { host.style.display = 'none'; });
  }

  // Grow each native figure iframe to its full content height so the figure
  // shows in full instead of scrolling inside a fixed-height window. srcdoc
  // iframes are same-origin, so we can read the rendered height; Plotly lays out
  // asynchronously, so we re-measure on load, after a few delays, and via a
  // ResizeObserver on the iframe body.
  function _autosizeNativeFrames(host) {
    var frames = host.querySelectorAll('iframe.figure-media-frame--native');
    Array.prototype.forEach.call(frames, function (ifr) {
      // Reuse the ONE hardened fitter (_fitFigureFrame): one-shot measure, body
      // margin zeroed, documentElement overflow hidden. The old per-frame fit here
      // used `scrollHeight + 6` AND a ResizeObserver — the exact two things
      // _fitFigureFrame was written to avoid: on an elastic (html,body{height:100%})
      // Plotly figure, body.scrollHeight equals the iframe's own height, so each
      // observer tick grew it by 6px forever (endless white space + a runaway
      // scrollbar). Staggered one-shot re-measures still catch late lazy renders.
      function fit() { if (window.__fitFigureFrame) window.__fitFigureFrame(ifr); }
      ifr.addEventListener('load', function () {
        fit();
        [150, 450, 1000, 2000].forEach(function (ms) { setTimeout(fit, ms); });
      });
      // Already-complete (e.g. cached) frames never fire a fresh load event.
      try {
        if (ifr.contentDocument && ifr.contentDocument.readyState === 'complete') {
          fit(); [150, 450, 1000].forEach(function (ms) { setTimeout(fit, ms); });
        }
      } catch (e) { /* no-op */ }
    });
  }

  function _loadNativeGallery() {
    var host = document.getElementById('native-gallery-panel');
    if (!host || _nativeGalleryLoaded) return;
    _nativeGalleryLoaded = true;
    var slug = studyName();
    fetch(window.DataSource.nativeGalleryUrl(slug))
      // Check r.ok before r.json(): a non-OK response (404 in a static snapshot
      // where this live-only endpoint is absent, or 5xx from an errored live
      // route) is treated as "no panels" -> the clean empty state below, not the
      // hard "Failed to load baseline figures." error. Guarding r.ok also avoids
      // parsing an SPA HTML 404 body as JSON. Only a genuine network/parse
      // failure now reaches .catch.
      .then(function (r) { return r.ok ? r.json() : { run_id: null, panels: {} }; })
      .then(function (d) {
        var panels = (d && d.panels) || {};
        var names = Object.keys(panels);
        if (!names.length) {
          // No message here — the shared empty state (below) speaks for the
          // whole Figures section once embeds/charts have also reported.
          host.innerHTML = '';
          _figuresSourceState.native = false;
          _updateFiguresEmptyState();
          _nativeGalleryLoaded = false;  // allow a retry after a run completes
          _nativeGalleryRunId = null;    // Task E3: settled — no run to match
          _notifyFigureDataAvailable();
          return;
        }
        function attr(s) { return String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;'); }
        // build_study_native_gallery returns ONE run_id for the whole
        // gallery (the study's latest completed run) — every panel below
        // shares the same caption. Rendered conditionally: a study with no
        // completed run (run_id is None) omits the link instead of
        // fabricating provenance.
        var runId = d && d.run_id;
        var runCaption = runId
          ? '<a href="#" class="figure-run-link" data-run-id="' + attr(runId) + '">from run '
            + escapeHtmlForTests(String(runId)) + ' ↗</a>'
          : '';
        host.innerHTML = names.map(function (n) {
          return '<div class="figure-card" id="fig-' + _evSlug(n) + '">'
            + '<iframe srcdoc="' + attr(panels[n]) + '" loading="lazy" '
            + 'class="figure-media-frame figure-media-frame--native"></iframe>'
            + '<div class="figure-caption-row">'
            + '<span class="figure-source-chip">native</span>'
            + '<span class="figure-title">' + escapeHtmlForTests(n) + '</span>'
            + runCaption
            + '</div>'
            + '</div>';
        }).join('');
        _wireFigureRunLinks(host);
        _autosizeNativeFrames(host);
        _figuresSourceState.native = true;
        _updateFiguresEmptyState();
        _nativeGalleryRunId = runId || null;  // Task E3: settled
        _notifyFigureDataAvailable();
      })
      .catch(function () {
        host.innerHTML = '<p class="muted" style="padding:8px">Failed to load baseline figures.</p>';
        _figuresSourceState.native = false;
        _updateFiguresEmptyState();
        _nativeGalleryLoaded = false;
      });
  }

  // Results tab (Evidence) — per-store preview of the study's LATEST run
  // (study-spine reorg, plan Task 4): a compact inline-SVG sparkline + a
  // formatted number, shared by the preview table below.
  function _resultsSparklineSvg(values) {
    values = (values || []).filter(function (v) { return typeof v === 'number' && isFinite(v); });
    if (!values.length) return '<span class="muted" style="font-size:0.8em">—</span>';
    var w = 90, h = 22;
    var min = Math.min.apply(null, values), max = Math.max.apply(null, values);
    var range = (max - min) || 1;
    var pts = values.map(function (v, i) {
      var x = values.length > 1 ? (i / (values.length - 1)) * w : w / 2;
      var y = h - ((v - min) / range) * h;
      return x.toFixed(1) + ',' + y.toFixed(1);
    }).join(' ');
    return '<svg width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '" ' +
      'style="display:block" aria-hidden="true"><polyline points="' + pts +
      '" fill="none" stroke="#6366f1" stroke-width="1.5"/></svg>';
  }

  function _resultsFmtNum(v) {
    if (v === null || v === undefined || typeof v !== 'number' || !isFinite(v)) return '—';
    var a = Math.abs(v);
    if (a !== 0 && (a < 1e-3 || a >= 1e6)) return v.toExponential(2);
    return String(Math.round(v * 1000) / 1000);
  }

  // Fetches /api/study-results (lib/results_views.build_study_results) and
  // renders the "Latest run preview" table (#results-preview): one row per
  // emitted scalar store, each with a sparkline + first/last/min/max + a
  // per-store download link. Preview only — full arrays stay in the
  // downloads (this endpoint only ever returns a bounded, downsampled
  // slice), so the per-store link reuses the SAME base-path-prefixed
  // whole-run download link the raw-data-list below already offers (the
  // run-download endpoint); there is no separate per-store extraction endpoint.
  var _resultsPreviewLoaded = false;
  function _loadResultsPreview(force) {
    var mount = document.getElementById('results-preview');
    if (!mount) return;
    if (_resultsPreviewLoaded && !force) return;
    _resultsPreviewLoaded = true;
    var slug = studyName();
    var DS = window.DataSource;
    // Snapshot mode: DataSource.resultsUrl maps to the baked per-study JSON
    // (publish.py). Live mode: the ?study= query endpoint. Fall back to the
    // raw path only if DataSource is somehow unavailable.
    var url = (DS && DS.resultsUrl)
      ? DS.apiUrl(DS.resultsUrl(slug))
      : '/api/study-results?study=' + encodeURIComponent(slug);
    fetch(url).then(function (r) { return r.text(); }).then(function (t) {
      var d = {}; try { d = t ? JSON.parse(t) : {}; } catch (e) {}
      if (!d.present) {
        // The preview reads the latest LOCAL run's store; a remote-only study
        // has none, so don't leave a bare "no runs yet" over a list of remote
        // runs — point at where the runs actually are.
        mount.innerHTML = '<p class="empty-message">No local run preview yet — ' +
          'if this study has remote runs, browse them in <strong>Raw simulation data</strong> ' +
          'below, or see rendered figures in the <strong>Visualizations</strong> tab.</p>';
        return;
      }
      // Remote batch runs carry cross-engine comparisons: a heatmap view
      // (comparison-view.js) replaces the flat scalar table. Needs no network
      // beyond this payload, so it works in a published snapshot too.
      if (d.comparison && window.ComparisonView) {
        window.ComparisonView.render(mount, d.comparison, { runLabel: d.run_label || d.run_id });
        return;
      }
      var stores = d.stores || [];
      if (!stores.length) {
        mount.innerHTML = '<p class="empty-message">The latest run (' +
          escapeHtmlForTests(String(d.run_label || d.run_id || '')) +
          ') emitted no scalar observables to preview.</p>';
        return;
      }
      var dlHref = (window.__BASE_PATH__ || "") + '/api/simulation-run-download?run_id=' + encodeURIComponent(d.run_id || '');
      mount.innerHTML =
        '<p class="muted" style="font-size:0.85em;margin:0 0 8px">From run <code>' +
        escapeHtmlForTests(String(d.run_label || d.run_id || '')) + '</code></p>' +
        '<table style="width:100%;border-collapse:collapse;font-size:0.86em">' +
        '<thead><tr style="text-align:left;border-bottom:1px solid var(--border, #e5e7eb)">' +
        '<th style="padding:5px 8px">Path</th><th style="padding:5px 8px">dtype</th>' +
        '<th style="padding:5px 8px">Sparkline</th>' +
        '<th style="padding:5px 8px;text-align:right">First</th>' +
        '<th style="padding:5px 8px;text-align:right">Last</th>' +
        '<th style="padding:5px 8px;text-align:right">Min</th>' +
        '<th style="padding:5px 8px;text-align:right">Max</th>' +
        '<th style="padding:5px 8px"></th></tr></thead><tbody>' +
        stores.map(function (s) {
          return '<tr style="border-bottom:1px solid #f3f4f6">' +
            '<td style="padding:5px 8px"><code style="font-size:0.85em">' + escapeHtmlForTests(s.path) + '</code></td>' +
            '<td style="padding:5px 8px">' + escapeHtmlForTests(s.dtype || '') + '</td>' +
            '<td style="padding:5px 8px">' + _resultsSparklineSvg(s.sparkline) + '</td>' +
            '<td style="padding:5px 8px;text-align:right">' + _resultsFmtNum(s.first) + '</td>' +
            '<td style="padding:5px 8px;text-align:right">' + _resultsFmtNum(s.last) + '</td>' +
            '<td style="padding:5px 8px;text-align:right">' + _resultsFmtNum(s.min) + '</td>' +
            '<td style="padding:5px 8px;text-align:right">' + _resultsFmtNum(s.max) + '</td>' +
            '<td style="padding:5px 8px;text-align:right"><a class="action-btn" download href="' + dlHref + '">⬇</a></td>' +
            '</tr>';
        }).join('') + '</tbody></table>';
    }).catch(function () {
      mount.innerHTML = '<p class="empty-message">Could not load the results preview.</p>';
    });
  }
  window._loadResultsPreview = _loadResultsPreview;

  // Results tab (Evidence): per-run raw emitter store downloads — the
  // complete list of runs (not just the latest), each downloadable in full.
  // The per-store PREVIEW of the latest run (sparkline + first/last/min/max)
  // is _loadResultsPreview above; _loadResults triggers both.
  var _rawDataLoaded = false;
  // Compact run-summary header for the Results tab: run count, completed,
  // latest run + when, step count, emitter — all from the /api/simulations rows.
  function _renderResultsSummary(rows, esc) {
    esc = esc || function (x) { return String(x == null ? '' : x); };
    if (!rows || !rows.length) {
      return '<p class="muted" style="font-size:0.88em">No runs yet — launch one from <strong>Simulations</strong>.</p>';
    }
    var done = rows.filter(function (r) { return String(r.status || '').toLowerCase() === 'completed'; }).length;
    var latest = rows.slice().sort(function (a, b) {
      return (new Date(b.created || b.started || 0)) - (new Date(a.created || a.started || 0));
    })[0] || rows[rows.length - 1];
    var emitters = {};
    rows.forEach(function (r) { if (r.emitter_type) emitters[r.emitter_type] = 1; });
    var emList = Object.keys(emitters);
    var chips = [];
    chips.push('<strong>' + rows.length + '</strong> run' + (rows.length === 1 ? '' : 's'));
    chips.push('<span style="color:var(--ok-fg, #059669);font-weight:600">' + done + '</span> completed');
    if (latest) {
      var lbl = latest.sim_name || latest.label || latest.run_id || '';
      chips.push('latest <code style="font-size:0.82em">' + esc(lbl) + '</code>');
      var when = latest.created || latest.started;
      if (when) chips.push('<span class="muted">' + esc(String(when).slice(0, 16).replace('T', ' ')) + '</span>');
      if (latest.n_steps != null) chips.push(esc(String(latest.n_steps)) + ' steps');
    }
    if (emList.length) chips.push('emitter <code style="font-size:0.82em">' + esc(emList.join(', ')) + '</code>');
    return '<div style="font-size:0.9em;color:var(--text-muted, #475569);display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
      + chips.join('<span class="muted">·</span>') + '</div>';
  }

  // Gate results (Simulations › Results): each acceptance test's figureless
  // readout — a derived-scalar value ("Computed scalar readout …") or an
  // "unresolved: no measure.path" stub. These are run-derived RESULTS, split
  // out of the Visualizations charts payload server-side (build_study_charts_
  // payload → `gate_results`) so they no longer clutter the Visualizations tab.
  var _gateResultsLoaded = false;
  function _loadGateResults(force) {
    var section = document.getElementById('gate-results-section');
    var mount = document.getElementById('gate-results');
    if (!section || !mount) return;
    if (_gateResultsLoaded && !force) return;
    _gateResultsLoaded = true;
    window.DataSource.loadStudyCharts(studyName())
      .then(function (d) {
        var gr = (d && d.gate_results) || [];
        if (!gr.length) { section.hidden = true; return; }
        section.hidden = false;
        mount.innerHTML = gr.map(function (g) {
          var unresolved = g.status === 'unresolved' || g.status === 'refused';
          var badge = unresolved
            ? '<span style="flex:none;font-size:0.72em;font-weight:600;padding:2px 8px;border-radius:10px;background:#fef3c7;color:#92400e">unresolved</span>'
            : '<span style="flex:none;font-size:0.72em;font-weight:600;padding:2px 8px;border-radius:10px;background:#e0e7ff;color:#3730a3">scalar readout</span>';
          return '<div style="display:flex;gap:12px;align-items:baseline;padding:9px 0;border-bottom:1px solid var(--border,#eceff3)">'
            + '<div style="min-width:0;flex:1">'
            + '<div style="font-weight:600;font-size:0.9em">' + escapeHtmlForTests(g.title || g.key || 'gate') + '</div>'
            + '<div class="muted" style="font-size:0.82em;line-height:1.4">' + escapeHtmlForTests(g.caption || '') + '</div>'
            + '</div>' + badge + '</div>';
        }).join('');
      })
      .catch(function () { section.hidden = true; });
  }

  function _loadResults(force) {
    _loadResultsPreview(force);
    _loadGateResults(force);
    var mount = document.getElementById('raw-data-list');
    if (!mount) return;
    if (_rawDataLoaded && !force) return;
    _rawDataLoaded = true;
    var bulkBtn = document.getElementById('raw-data-download-all');
    var slug = studyName(), esc = window.SimTable ? window.SimTable.esc : function (x) { return String(x == null ? '' : x); };
    var DS = window.DataSource;
    var url = (DS && DS.simulationsUrl) ? DS.apiUrl(DS.simulationsUrl(slug))
      : '/api/simulations?study=' + encodeURIComponent(slug);
    fetch(url).then(function (r) { return r.text(); }).then(function (t) {
      var d = {}; try { d = t ? JSON.parse(t) : {}; } catch (e) {}
      var rows = (DS && DS.simulationsFilter) ? DS.simulationsFilter(d.simulations || [], slug) : (d.simulations || []);
      var summaryHost = document.getElementById('results-summary');
      if (summaryHost) summaryHost.innerHTML = _renderResultsSummary(rows, esc);
      if (!rows.length) {
        mount.innerHTML = '<p class="empty-message">No runs with persisted data yet.</p>';
        if (bulkBtn) bulkBtn.style.display = 'none';
        return;
      }
      var withDataCount = rows.filter(function (row) { return !!(row.store_path || row.db_path); }).length;
      if (bulkBtn) {
        bulkBtn.style.display = withDataCount ? '' : 'none';
        bulkBtn.textContent = '⬇ Download all raw data (' + withDataCount + ')';
      }
      // Navigate 100s of runs: fold by launch campaign (the leading simNNN — one
      // fan-out per campaign), show status, and filter live. Turns a flat dump
      // into a browsable index.
      function _campaignOf(row) {
        var n = String(row.sim_name || row.label || row.run_id || '');
        var m = n.match(/^(sim\d+)/i);
        return m ? m[1].toLowerCase() : 'other';
      }
      function _statusOf(row) { return String(row.status || '').toLowerCase() || 'unknown'; }
      function _stColor(st) {
        return st === 'completed' ? 'var(--ok-fg, #059669)' : st === 'failed' ? 'var(--err-fg, #dc2626)'
          : st === 'running' ? 'var(--info-fg, #2563eb)' : st === 'cancelled' ? 'var(--warn-fg, #b45309)' : '#9ca3af';
      }
      var byStatus = {};
      rows.forEach(function (r) { var s = _statusOf(r); byStatus[s] = (byStatus[s] || 0) + 1; });
      var statusSummary = Object.keys(byStatus).sort().map(function (s) {
        return '<span style="color:' + _stColor(s) + ';font-weight:600">' + byStatus[s] + '</span> ' + esc(s);
      }).join(' · ');
      var groups = {};
      rows.forEach(function (r) { var c = _campaignOf(r); (groups[c] = groups[c] || []).push(r); });
      function _rowHtml(row) {
        var runId = row.run_id || '', hasData = !!(row.store_path || row.db_path);
        var label = row.sim_name || row.label || runId;
        var loc = window.SimTable ? window.SimTable.location(row) : esc(row.store_path || row.db_path || '');
        var st = _statusOf(row);
        var dl = hasData
          ? '<a class="action-btn" download href="' + (window.__BASE_PATH__ || "") + '/api/simulation-run-download?run_id=' + encodeURIComponent(runId) + '">⬇ Data</a>'
          : '<span class="muted" style="font-size:0.82em">no store</span>';
        return '<tr class="rawrow" data-name="' + esc(label.toLowerCase()) + '" style="border-bottom:1px solid #f3f4f6">' +
          '<td style="padding:5px 8px"><code style="font-size:0.85em">' + esc(label) + '</code></td>' +
          '<td style="padding:5px 8px"><span style="color:' + _stColor(st) + ';font-size:0.8em;font-weight:600">' + esc(st) + '</span></td>' +
          '<td style="padding:5px 8px">' + loc + '</td>' +
          '<td style="padding:5px 8px;text-align:right">' + dl + '</td></tr>';
      }
      var groupsHtml = Object.keys(groups).sort().map(function (c) {
        var g = groups[c];
        var done = g.filter(function (r) { return _statusOf(r) === 'completed'; }).length;
        return '<details class="rawgroup" open style="margin:6px 0">' +
          '<summary style="cursor:pointer;font-weight:600;padding:4px 0">' + esc(c) +
          ' <span class="muted" style="font-weight:400">(' + g.length + ' runs · ' + done + ' complete)</span></summary>' +
          '<table style="width:100%;border-collapse:collapse;font-size:0.88em">' + g.map(_rowHtml).join('') + '</table>' +
          '</details>';
      }).join('');
      mount.innerHTML =
        '<div style="display:flex;align-items:center;gap:12px;margin:6px 0 10px;flex-wrap:wrap">' +
        '<strong>' + rows.length + ' runs</strong><span class="muted" style="font-size:0.88em">' + statusSummary + '</span>' +
        '<input id="rawdata-search" placeholder="filter runs…" ' +
        'style="margin-left:auto;padding:4px 8px;border:1px solid var(--border, #d1d5db);border-radius:5px;font-size:0.85em">' +
        '</div>' + groupsHtml;
      var _search = document.getElementById('rawdata-search');
      if (_search) _search.addEventListener('input', function () {
        var q = this.value.toLowerCase();
        mount.querySelectorAll('tr.rawrow').forEach(function (tr) {
          tr.style.display = (!q || (tr.getAttribute('data-name') || '').indexOf(q) >= 0) ? '' : 'none';
        });
        mount.querySelectorAll('details.rawgroup').forEach(function (grp) {
          var any = Array.prototype.slice.call(grp.querySelectorAll('tr.rawrow')).some(function (tr) { return tr.style.display !== 'none'; });
          grp.style.display = any ? '' : 'none';
        });
      });
    }).catch(function () {
      mount.innerHTML = '<p class="empty-message">Could not load runs.</p>';
      if (bulkBtn) bulkBtn.style.display = 'none';
    });
  }
  window._loadResults = _loadResults;

  // One-click "download all raw data": trigger every run's raw-emitter-store
  // download in sequence (browsers serialise multiple download navigations
  // from one user gesture). Restores the bulk convenience the old Readouts
  // widget's _downloadAllRawData offered — scoped here to Results' raw-run
  // group (#raw-data-list a[download], the per-run links _loadResults just
  // rendered); the analysis-file zip (#data-download-all, on the Analyses
  // tab) is untouched, it already has its own single-click server-side zip
  // download.
  function _downloadAllRawExports() {
    var mount = document.getElementById('raw-data-list');
    if (!mount) return;
    var links = Array.prototype.slice.call(mount.querySelectorAll('a[download]'));
    links.forEach(function (a, i) {
      setTimeout(function () {
        var t = document.createElement('a');
        t.href = a.getAttribute('href'); t.setAttribute('download', '');
        document.body.appendChild(t); t.click(); document.body.removeChild(t);
      }, i * 700);
    });
  }
  window._downloadAllRawExports = _downloadAllRawExports;

  // Model tab: for each baseline composite, fetch /api/composite-resolve and
  // render the RESOLVED config that actually runs (composite defaults overlaid
  // with this study's authored overrides). Loaded on demand when the tab opens.
  function _loadModelConfig(force) {
    var panel = document.getElementById('panel-compose');
    if (!panel) return;
    var esc = window.SimTable ? window.SimTable.esc : function (s) { return String(s == null ? '' : s); };
    panel.querySelectorAll('.cond-block[data-model-composite]').forEach(function (block) {
      var mount = block.querySelector('.model-config-mount');
      if (!mount || (mount._loaded && !force)) return;
      mount._loaded = true;
      var composite = block.getAttribute('data-model-composite');
      var overridesJson = block.getAttribute('data-model-overrides') || '{}';
      if (!composite) { mount.innerHTML = ''; return; }
      // Editing is only possible for a real study.baseline[] entry (the
      // add-then-remove save below replaces THAT entry) -- the conditions-only
      // fallback card (no .baseline-composite-input, see study-detail.html)
      // has no baseline[] entry to replace, so it stays read-only, exactly
      // like its existing "Set composite" control already does.
      var baselineInput = block.querySelector('.baseline-composite-input');
      var baselineName = baselineInput ? baselineInput.getAttribute('data-baseline-name') : '';
      var _cfgApi = (window.DataSource && window.DataSource.apiUrl) ? window.DataSource.apiUrl.bind(window.DataSource) : function (p) { return p; };
      var _cfgUrl = _isSnapshot()
        ? _cfgApi('/api/composite-resolve/' + encodeURIComponent(composite) + '.json')
        : '/api/composite-resolve?id=' + encodeURIComponent(composite) + '&overrides=' + encodeURIComponent(overridesJson);
      fetch(_cfgUrl)
        .then(function (r) { return r.json().then(function (b) { return { status: r.status, body: b }; }); })
        .then(function (res) {
          if (res.status !== 200 || !res.body) {
            mount.innerHTML = '<p class="muted" style="font-size:0.85em;margin:0">No resolvable configuration for this composite.</p>';
            return;
          }
          mount.innerHTML = '';
          var overrides = {}; try { overrides = JSON.parse(overridesJson); } catch (e) {}
          // Exposed parameters (templated knobs), when the composite declares any.
          if (res.body.parameters && Object.keys(res.body.parameters).length) {
            _renderModelConfig(mount, res.body.parameters, overrides, esc, composite, baselineName);
          }
          // Full model configuration — each process's config formatted (for a
          // Smoldyn composite this is the model file: species, reactions, bounds).
          _renderCompositeSource(mount, res.body.state, esc);
          if (!mount.innerHTML) {
            mount.innerHTML = '<p class="muted" style="font-size:0.85em;margin:0">No resolvable configuration for this composite.</p>';
          }
        }).catch(function () { mount.innerHTML = ''; });
    });
  }
  window._loadModelConfig = _loadModelConfig;

  // Minimal YAML pretty-printer for a config object (objects, arrays, scalars).
  function _yamlish(v, indent) {
    indent = indent || 0;
    var pad = new Array(indent + 1).join('  ');
    function scalar(x) {
      if (x === null || x === undefined) return 'null';
      if (typeof x === 'string') return x;
      return String(x);
    }
    if (Array.isArray(v)) {
      if (!v.length) return pad + '[]';
      return v.map(function (item) {
        if (item && typeof item === 'object') {
          var inner = _yamlish(item, indent + 1);
          return pad + '- ' + inner.replace(/^\s+/, '');
        }
        return pad + '- ' + scalar(item);
      }).join('\n');
    }
    if (v && typeof v === 'object') {
      var keys = Object.keys(v);
      if (!keys.length) return pad + '{}';
      return keys.map(function (k) {
        var val = v[k];
        if (val && typeof val === 'object') {
          // Empty collections must render literally — never fall through to
          // scalar(), which stringifies {} to "[object Object]" and [] to "".
          if (Array.isArray(val)) {
            if (!val.length) return pad + k + ': []';
            // inline short arrays of scalars (e.g. bounds [0, 100]) for readability
            if (val.every(function (x) { return typeof x !== 'object'; })) {
              return pad + k + ': [' + val.map(scalar).join(', ') + ']';
            }
          } else if (!Object.keys(val).length) {
            return pad + k + ': {}';
          }
          return pad + k + ':\n' + _yamlish(val, indent + 1);
        }
        return pad + k + ': ' + scalar(val);
      }).join('\n');
    }
    return pad + scalar(v);
  }

  // Render each process node's config as a formatted block — the model file
  // (for viva-smoldyn: species / reactions / bounds that generate the run).
  function _renderCompositeSource(mount, state, esc) {
    if (!state || typeof state !== 'object') return;
    var procs = [];
    (function walk(node, name) {
      if (!node || typeof node !== 'object') return;
      // Only surface processes that actually carry config. A whole-cell
      // composite (ecoli_baseline) exposes bookkeeping steps like global_clock
      // with an empty {} config; rendering those as "Configuration" is pure
      // noise (the study's real config is the "Config used" panel above).
      if (node._type === 'process' && node.config &&
          typeof node.config === 'object' && Object.keys(node.config).length) {
        procs.push({ name: name, address: node.address || '', config: node.config });
      }
      Object.keys(node).forEach(function (k) {
        if (k !== 'config') walk(node[k], k);
      });
    })(state, 'root');
    if (!procs.length) return;
    var html = '<div class="model-source">';
    procs.forEach(function (p) {
      var addr = String(p.address).split(':').pop();
      var cfg = (p.config && typeof p.config === 'object') ? p.config : {};
      // Inline model SOURCE — surface it as a readable code block instead of a
      // giant escaped string buried in the JSON config view. Applies when a
      // process carries its model text in config.model (e.g. viva-tellurium:
      // config.model = Antimony source, config.model_format = 'antimony'|'sbml').
      var modelFmt = (typeof cfg.model_format === 'string' && cfg.model_format) ? cfg.model_format : '';
      var modelStr = (typeof cfg.model === 'string') ? cfg.model : '';
      // Treat config.model as a renderable model SOURCE only when it's clearly
      // one: an explicit model_format is set, or the text is multi-line (a real
      // model body) — not a short scalar that merely happens to be named "model".
      var modelSrc = (modelStr.trim() && (modelFmt || modelStr.indexOf('\n') !== -1)) ? modelStr : '';
      var restCfg = cfg;
      if (modelSrc) {
        restCfg = {};
        Object.keys(cfg).forEach(function (k) { if (k !== 'model') restCfg[k] = cfg[k]; });
      }
      var modelBlock = '';
      if (modelSrc) {
        modelBlock = '<div class="model-source-code">' +
          '<div class="model-source-code-head">' + esc((modelFmt ? modelFmt.toUpperCase() : 'MODEL') + ' MODEL') + '</div>' +
          '<pre class="model-source-pre model-source-code-pre">' + esc(modelSrc) + '</pre>' +
          '</div>';
      }
      var hasRest = restCfg && Object.keys(restCfg).length;
      // Structured, scannable config view (chip grids for scalar dicts, tables
      // for uniform-object arrays like a CPM contact matrix, type-colored
      // values) — falls back to the flat YAML <pre> if composite-card.js's
      // _configView isn't loaded.
      var cfgBody = hasRest
        ? ((typeof window._jsonViewer === 'function')
            ? window._jsonViewer(restCfg)
            : '<pre class="model-source-pre">' + esc(_yamlish(restCfg, 0)) + '</pre>')
        : '';
      html += '<div class="model-source-block">' +
        '<div class="model-source-head"><strong>' + esc(p.name) + '</strong>' +
        (addr ? ' <span class="muted">— ' + esc(addr) + '</span>' : '') + '</div>' +
        modelBlock +
        (hasRest ? '<div class="model-source-body">' + cfgBody + '</div>' : '') +
        '</div>';
    });
    html += '</div>';
    var wrap = document.createElement('div');
    wrap.innerHTML = html;
    mount.appendChild(wrap);
  }
  window._renderCompositeSource = _renderCompositeSource;

  // Model tab (study-spine reorg Task 6): the study's ACTUAL composite(s),
  // shown as the SAME rich card the Modules/Composites view uses — full
  // semantic detail (description, config schema, declared observables) at
  // the "Full" loom zoom level, via the shared static/composite-card.js
  // renderer (_renderCompositeCardFull, extracted from walkthrough.js).
  // Collects unique composite ids from the same data-model-composite /
  // data-model-overrides attributes _loadModelConfig already reads — the
  // per-baseline .cond-block entries plus the Conditions › Variants table
  // rows (both carry the attribute; see study-detail.html) — dedupes by
  // composite id, and fetches /api/composite-resolve for each (existing
  // route, no new endpoint). One card per unique composite; a study with no
  // declared composite gets a clear empty note instead of a blank panel.
  var _modelCardsLoaded = false;
  // Render the study's ONE canonical config (source of truth) as a single panel
  // at the top of the model section, resolved from the config file so every study
  // displays the same legible config regardless of per-arm mechanics (config_file
  // fold vs whole_config path vs inlined params). `ref` is study.config, else
  // three_arm.native_config (the vEcoli source the run_config is generated from).
  function _renderStudyConfigPanel(mount, ref, esc) {
    var wrap = document.createElement('div');
    wrap.className = 'model-study-config';
    wrap.style.cssText = 'margin:0 0 14px 0';
    wrap.innerHTML =
      '<details class="model-config-used" open style="margin:0">' +
      '<summary class="muted" style="font-size:0.78em;font-weight:600;text-transform:uppercase;letter-spacing:0.02em;cursor:pointer">' +
      'Run parameters <span style="font-weight:400;text-transform:none">— the knobs this study runs the model with (source of truth: <code>' + esc(ref) + '</code>, run by both arms)</span></summary>' +
      '<div class="study-config-pre cfgv-host" style="font-size:0.8em;line-height:1.45;background:var(--surface-2,#f6f8fa);border:1px solid var(--border,#e1e4e8);border-radius:6px;padding:8px 10px;margin:4px 0 0;overflow:auto;max-height:420px">Resolving ' + esc(ref) + ' …</div></details>';
    mount.appendChild(wrap);
    var pre = wrap.querySelector('.study-config-pre');
    var api = (window.DataSource && window.DataSource.apiUrl)
      ? window.DataSource.apiUrl.bind(window.DataSource) : function (p) { return p; };
    fetch(api('/api/study-config-file?study=' + encodeURIComponent(studyName()) +
              '&ref=' + encodeURIComponent(ref)))
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!pre) return;
        if (!j || !j.content) { pre.textContent = ref + ' (config not resolvable from the workspace)'; return; }
        // Drop meta keys (_note explaining run_config is generated) — show the
        // config itself, the experiment definition a reader cares about.
        var shown = {};
        Object.keys(j.content).forEach(function (k) { if (k[0] !== '_') shown[k] = j.content[k]; });
        if (typeof window._jsonViewer === 'function') { pre.innerHTML = window._jsonViewer(shown); }
        else { pre.style.whiteSpace = 'pre'; pre.textContent = _yamlish(shown); }
      })
      .catch(function () { if (pre) pre.textContent = ref + ' (could not load config)'; });
  }

  // ---- Model Definition panel (model-forward contract/math/symbols) --------
  // Renders the study's composite AS A MODEL — above the loom box — from
  // /api/composite-resolve: each process's typed interface (the ports it reads
  // and writes = the model's symbols), its transformation signature from the doc
  // (the "math"), the shared stores (state variables), and the typed parameters.
  // Degrades to nothing if resolve is unavailable (published snapshot, unbuilt).
  function _mdClassName(addr) {
    addr = String(addr || ''); var i = addr.indexOf(':');
    return i >= 0 ? addr.slice(i + 1) : addr;
  }
  function _mdSig(doc) {           // first line of the process doc = its transformation signature
    var first = String(doc || '').trim().split('\n')[0].trim();
    return first.length > 180 ? first.slice(0, 177) + '…' : first;
  }
  function _mdPorts(obj, arrow) {  // {port: [store, key]} -> "port arrow store.key" chips
    var ks = Object.keys(obj || {});
    if (!ks.length) return '<span class="muted">—</span>';
    return ks.map(function (port) {
      var w = obj[port]; var path = Array.isArray(w) ? w.join('.') : String(w);
      return '<span class="mdef-port"><code>' + _esc(port) + '</code> ' + arrow +
        ' <span class="mdef-store-ref">' + _esc(path) + '</span></span>';
    }).join('');
  }
  // The process's declared governing equations (contract.math) — surfaced
  // prominently, the same math the loom node cards lead with. The server
  // pre-renders each equation to MathML (contract.math_mathml), which browsers
  // display natively — so heavy LaTeX (\frac, \mathrm, \sum) shows as real math.
  // _prettyMath is the fallback for an equation MathML couldn't render.
  // Prettify a contract.math one-liner toward a LaTeX-like reading WITHOUT a math
  // typesetter: relational/arrow operators become symbols, `*` a middle dot, and
  // single-letter-base `x_sub` tokens render as real subscripts (the physics
  // convention — k_ext, c_base, m_start), `^x` as superscripts. Multi-letter
  // identifiers (has_pump, decay_no_heredity) are left intact. Returns HTML.
  function _prettyMath(raw) {
    var s = String(raw == null ? '' : raw);
    s = s.replace(/<=/g, '≤').replace(/>=/g, '≥')
         .replace(/!=/g, '≠').replace(/->/g, '→');
    s = s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    s = s.replace(/\*/g, '·');
    s = s.replace(/\b([A-Za-z])_([A-Za-z0-9]+)/g, '$1<sub>$2</sub>');
    s = s.replace(/\^\{([^}]*)\}/g, '<sup>$1</sup>').replace(/\^([A-Za-z0-9]+)/g, '<sup>$1</sup>');
    return s;
  }
  function _mdEquations(c) {
    var m = (c && Array.isArray(c.math)) ? c.math : [];
    if (!m.length) return '';
    var ml = (c && Array.isArray(c.math_mathml)) ? c.math_mathml : [];
    return '<div class="mdef-eqs"><div class="mdef-eqs-lbl">Equations</div>' +
      m.map(function (e, i) {
        // Insert the server-rendered MathML when present (trusted, authored by the
        // process contract — not user input); fall back to prettified text.
        var mml = ml[i];
        var body = (typeof mml === 'string' && mml.lastIndexOf('<math', 0) === 0)
          ? mml
          : '<span class="mdef-eq-txt">' + _prettyMath(String(e)) + '</span>';
        return '<div class="mdef-eq">' + body + '</div>';
      }).join('') +
      '</div>';
  }
  // The symbols the equations use (contract.symbols: {sym: meaning}).
  function _mdSymbols(c) {
    var s = (c && c.symbols && typeof c.symbols === 'object') ? c.symbols : {};
    var ks = Object.keys(s);
    if (!ks.length) return '';
    return '<div class="mdef-syms"><div class="mdef-syms-lbl">Symbols</div><dl class="mdef-sym-list">' +
      ks.map(function (k) {
        return '<dt><code>' + _esc(k) + '</code></dt><dd>' + _esc(String(s[k])) + '</dd>';
      }).join('') + '</dl></div>';
  }
  // The model's Antimony source (p._antimony {text, format, source}), attached by
  // the server for any model-bearing process — shown OPEN by default in a scrollable
  // monospace pane (still collapsible via the summary).
  function _mdAntimony(p) {
    var a = p && p._antimony;
    if (!a || !a.text) return '';
    var src = a.source ? ' <span class="mdef-ant-src">· ' + _esc(String(a.source)) + '</span>' : '';
    return '<details open class="mdef-ant"><summary class="mdef-ant-lbl">Antimony' + src + '</summary>' +
      '<pre class="mdef-ant-pre"><code>' + _esc(String(a.text)) + '</code></pre></details>';
  }
  // A compact one-line summary of a large config value (array/object), so the
  // model section stays scannable: "4 items (virus, ifn, chemokine, il10)".
  function _mdCfgSummary(v) {
    if (Array.isArray(v)) {
      var names = v.map(function (it) {
        return (it && typeof it === 'object') ? (it.name || it.type || it.kind || it.id || null) : it;
      }).filter(function (x) { return x !== null && x !== undefined && typeof x !== 'object'; });
      var shown = names.slice(0, 4).map(function (x) { return _esc(String(x)); }).join(', ');
      var more = names.length > 4 ? ' …' : '';
      return v.length + ' item' + (v.length === 1 ? '' : 's') + (shown ? ' (' + shown + more + ')' : '');
    }
    if (v && typeof v === 'object') {
      var ks = Object.keys(v);
      var kk = ks.slice(0, 5).map(_esc).join(', ') + (ks.length > 5 ? ' …' : '');
      return ks.length + ' field' + (ks.length === 1 ? '' : 's') + (ks.length ? ' (' + kk + ')' : '');
    }
    return '';
  }
  // One config parameter. Small scalars render inline; large arrays/objects
  // collapse to a summary with a chevron to expand the pretty-printed JSON.
  function _mdCfgItem(k, v) {
    var js = ''; try { js = JSON.stringify(v); } catch (e) { js = String(v); }
    var isBig = (v && typeof v === 'object')
      && (Array.isArray(v) ? v.length : Object.keys(v).length) > 0
      && js.length > 60;
    if (!isBig) {
      return '<span class="mdef-cfg-inline"><code>' + _esc(k) + '</code> = ' + _esc(js) + '</span>';
    }
    var pretty = ''; try { pretty = JSON.stringify(v, null, 2); } catch (e) { pretty = js; }
    return '<details class="mdef-cfg-item"><summary class="mdef-cfg-sum">' +
      '<code>' + _esc(k) + '</code> <span class="mdef-cfg-note">' + _mdCfgSummary(v) + '</span></summary>' +
      '<pre class="mdef-cfg-json">' + _esc(pretty) + '</pre></details>';
  }
  function _mdCfgHtml(cfg) {
    var keys = Object.keys(cfg || {});
    if (!keys.length) return '';
    var items = keys.map(function (k) { return _mdCfgItem(k, cfg[k]); }).join('');
    return '<div class="mdef-io-row mdef-cfg-row"><span class="mdef-io-lbl">config</span>' +
      '<span class="mdef-cfg-items">' + items + '</span></div>';
  }

  // Trigger a client-side JSON download of `obj` as `<name>.json`.
  function _mdDownloadJson(obj, name) {
    if (obj === undefined) return;
    var txt; try { txt = JSON.stringify(obj, null, 2); } catch (e) { return; }
    var blob = new Blob([txt], { type: 'application/json' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url; a.download = (name || 'model') + '.json';
    document.body.appendChild(a); a.click();
    setTimeout(function () { document.body.removeChild(a); URL.revokeObjectURL(url); }, 0);
  }
  // Blueprint source, if the resolved model carries one (a blueprint_pipeline
  // generator stashes it under d.blueprint / d.config.blueprint / a param).
  function _mdBlueprint(d) {
    if (!d) return null;
    // Server attaches the resolved blueprint source (composite_resolve.py).
    if (d.blueprint && typeof d.blueprint === 'object') return d.blueprint;
    var cfg = d.config || {};
    if (cfg.blueprint && typeof cfg.blueprint === 'object') return cfg.blueprint;
    return null;
  }
  // Export menu: a button that drops down what model JSON to download.
  function _mdExportHtml(d) {
    var items = ['<button type="button" class="mdef-exp-item" data-exp="full">Full model (JSON)</button>'];
    if (_mdBlueprint(d)) items.push('<button type="button" class="mdef-exp-item" data-exp="blueprint">Blueprint (JSON)</button>');
    var state = (d && d.state && typeof d.state === 'object') ? d.state : {};
    var procs = Object.keys(state).filter(function (k) {
      var n = state[k];
      return n && typeof n === 'object' && (n._type === 'process' || n.address) && !/emitter/i.test(String(n.address || '') + ' ' + k);
    });
    if (procs.length) {
      items.push('<div class="mdef-exp-sub">Per process</div>');
      procs.forEach(function (pn) {
        items.push('<button type="button" class="mdef-exp-item mdef-exp-proc" data-exp="proc" data-proc="' + _esc(pn) + '">' + _esc(pn) + '</button>');
      });
    }
    return '<span class="mdef-export"><button type="button" class="mdef-exp-btn" onclick="_mdToggleExport(this)">⬇ Export JSON ▾</button>' +
      '<div class="mdef-exp-menu" hidden onclick="_mdExportPick(event)">' + items.join('') + '</div></span>';
  }
  window._mdToggleExport = function (btn) {
    var menu = btn.parentNode && btn.parentNode.querySelector('.mdef-exp-menu');
    if (!menu) return;
    var show = menu.hasAttribute('hidden');
    document.querySelectorAll('.mdef-exp-menu').forEach(function (m) { m.setAttribute('hidden', ''); });
    if (show) menu.removeAttribute('hidden');
  };
  window._mdExportPick = function (ev) {
    var t = ev.target && ev.target.closest ? ev.target.closest('.mdef-exp-item') : null;
    if (!t) return;
    var d = window.__mdefDoc || {};
    var kind = t.getAttribute('data-exp');
    if (kind === 'full') _mdDownloadJson(d, (d.name || 'model'));
    else if (kind === 'blueprint') _mdDownloadJson(_mdBlueprint(d), (d.name || 'model') + '-blueprint');
    else if (kind === 'proc') {
      var pn = t.getAttribute('data-proc');
      var node = (d.state || {})[pn] || {};
      _mdDownloadJson((node.config && typeof node.config === 'object') ? node.config : node, pn);
    }
    var menu = t.closest('.mdef-exp-menu'); if (menu) menu.setAttribute('hidden', '');
  };
  // Close any open export menu on an outside click.
  document.addEventListener('click', function (ev) {
    if (ev.target && ev.target.closest && ev.target.closest('.mdef-export')) return;
    document.querySelectorAll('.mdef-exp-menu').forEach(function (m) { m.setAttribute('hidden', ''); });
  });

  function _modelDefHtml(d) {
    d = d || {};
    window.__mdefDoc = d;
    var state = (d.state && typeof d.state === 'object') ? d.state : {};
    var procNames = Object.keys(state).filter(function (k) {
      var n = state[k];
      if (!(n && typeof n === 'object' && (n._type === 'process' || n.address))) return false;
      return !/emitter/i.test(String(n.address || '') + ' ' + k);   // emitters are plumbing, not model
    });
    var params = (d.parameters && typeof d.parameters === 'object') ? d.parameters : {};
    if (!procNames.length && !Object.keys(params).length) return '';

    // Shared stores = the model's state variables (the symbols the processes exchange).
    var stores = {};
    procNames.forEach(function (pn) {
      var p = state[pn] || {};
      ['inputs', 'outputs'].forEach(function (io) {
        var m = p[io] || {};
        Object.keys(m).forEach(function (port) {
          var w = m[port];
          if (Array.isArray(w) && w.length) {
            var s = stores[w[0]] || (stores[w[0]] = {});
            if (w.length >= 2) s[w[1]] = true;
          }
        });
      });
    });

    var procHtml = procNames.map(function (pn) {
      var p = state[pn] || {};
      var sig = _mdSig(p.doc);
      var cfg = (p.config && typeof p.config === 'object') ? p.config : {};
      var contract = p._contract || p.contract || {};
      return '<div class="mdef-proc">' +
        '<div class="mdef-proc-hd"><strong>' + _esc(pn) + '</strong>' +
          (p.address ? ' <span class="mdef-cls">' + _esc(_mdClassName(p.address)) + '</span>' : '') + '</div>' +
        (sig ? '<div class="mdef-sig">' + _esc(sig) + '</div>' : '') +
        _mdEquations(contract) +
        '<div class="mdef-io"><div class="mdef-io-row"><span class="mdef-io-lbl">reads</span><span class="mdef-io-ports">' +
          _mdPorts(p.inputs, '←') + '</span></div>' +
        '<div class="mdef-io-row"><span class="mdef-io-lbl">writes</span><span class="mdef-io-ports">' +
          _mdPorts(p.outputs, '→') + '</span></div></div>' +
        _mdCfgHtml(cfg) +
        _mdSymbols(contract) +
        _mdAntimony(p) +
        '</div>';
    }).join('');

    var storeHtml = Object.keys(stores).sort().map(function (sn) {
      var keys = Object.keys(stores[sn]).sort().map(function (k) { return '<code>' + _esc(k) + '</code>'; }).join(' ');
      return '<div class="mdef-store-row"><span class="mdef-store-ref">' + _esc(sn) + '</span> ' + keys + '</div>';
    }).join('');

    var paramHtml = Object.keys(params).map(function (pn) {
      var p = params[pn] || {};
      var meta = [p.type, (p.default !== undefined ? 'default ' + JSON.stringify(p.default) : null)]
        .filter(Boolean).join(' · ');
      return '<div class="mdef-param"><code>' + _esc(pn) + '</code>' +
        (meta ? ' <span class="mdef-ptype">' + _esc(meta) + '</span>' : '') +
        (p.description ? '<div class="muted mdef-pdesc">' + _esc(p.description) + '</div>' : '') + '</div>';
    }).join('');

    var requires = Array.isArray(d.requires) && d.requires.length
      ? '<div class="mdef-req muted">requires ' + d.requires.map(_esc).join(', ') + '</div>' : '';

    return '<div class="mdef-panel">' +
      '<div class="mdef-hd"><span class="overview-label" style="margin:0">Model definition</span>' +
        (d.name ? '<code class="mdef-name">' + _esc(d.name) + '</code>' : '') +
        (d.kind ? '<span class="mdef-kind">' + _esc(d.kind) + '</span>' : '') +
        _mdExportHtml(d) +
        '</div>' +
      (d.description ? '<p class="mdef-desc">' + _esc(d.description) + '</p>' : '') +
      (procHtml ? '<div class="mdef-sect"><div class="mdef-sect-lbl">Processes · ' + procNames.length + '</div>' + procHtml + '</div>' : '') +
      (storeHtml ? '<div class="mdef-sect"><div class="mdef-sect-lbl">State variables — shared stores</div><div class="mdef-stores">' + storeHtml + '</div></div>' : '') +
      (paramHtml ? '<div class="mdef-sect"><div class="mdef-sect-lbl">Parameters</div><div class="mdef-params">' + paramHtml + '</div></div>' : '') +
      requires + '</div>';
  }
  function _renderModelDefinition(mount, fallbackId, _tries) {
    if (!mount) return;
    _tries = _tries || 0;
    // composite-resolve needs the FULL module address; study.baseline[].composite is
    // the short name. The loom card carries the resolved full address as data-address,
    // so wait briefly for it to mount, then use it (fall back to the short id). The
    // composite cards now render in the Loom sub-pane, so search the whole Model tab
    // for the resolved address, not just this (Composition) mount.
    var _cpanel = document.getElementById('panel-compose') || document;
    var card = _cpanel.querySelector('[data-address]');
    var fullId = card && card.getAttribute('data-address');
    if (!fullId && _tries < 25) {
      return void setTimeout(function () { _renderModelDefinition(mount, fallbackId, _tries + 1); }, 120);
    }
    var compositeId = fullId || fallbackId;
    if (!compositeId) return;
    // Snapshot-aware (same contract as _loadModelCards): a read-only bundle has
    // no live /api/composite-resolve endpoint, so publish.py bakes the payload to
    // api/composite-resolve/<id>.json. Without this branch the Model tab's
    // Composition panel fetched the live ?id= route, got a 404 in the static
    // bundle, and rendered blank (the Loom sub-pane still worked because its
    // loader already branched here).
    var _mdApi = (window.DataSource && window.DataSource.apiUrl)
      ? window.DataSource.apiUrl.bind(window.DataSource) : function (p) { return p; };
    var _mdUrl = _isSnapshot()
      ? _mdApi('/api/composite-resolve/' + encodeURIComponent(compositeId) + '.json')
      : '/api/composite-resolve?id=' + encodeURIComponent(compositeId);
    fetch(_mdUrl)
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || d.error) return;
        var html = _modelDefHtml(d);
        if (!html) return;
        var slot = document.getElementById('model-definition-panel');
        if (!slot) {
          slot = document.createElement('div'); slot.id = 'model-definition-panel';
          mount.insertBefore(slot, mount.firstChild);   // above the loom card(s)
        }
        slot.innerHTML = html;
      })
      .catch(function () { /* resolve unavailable (snapshot / unbuilt) — no panel */ });
  }

  function _loadModelCards(force) {
    var mount = document.getElementById('model-composite-cards');
    if (!mount) return;
    // Planned design (Design phase): render the declared contract + proposed
    // mechanisms/methods at the top of the Model tab, so a study with no built
    // composite yet still shows its planned model/interface. Idempotent slot.
    var _pdSpec = window._study || {};
    var _pdHtml = _pdContractHtml(_pdSpec.contract, 'Typed interface — ports, units, bounds + conservation predicates') +
                  _pdListHtml('Proposed mechanisms', _pdSpec.proposed_mechanisms) +
                  _pdListHtml('Proposed models & methods', _pdSpec.proposed_models_methods);
    var _pdSlotEl = _pdSlot(document.getElementById('panel-compose'), 'model-planned-design');
    if (_pdSlotEl) _pdSlotEl.innerHTML = _pdHtml;
    if (_modelCardsLoaded && !force) return;
    _modelCardsLoaded = true;
    var panel = document.getElementById('panel-compose');
    if (!panel || typeof window._renderCompositeCardFull !== 'function') {
      // composite-card.js failed to load (asset error) — degrade to a note
      // rather than leaving "Loading…" stuck forever.
      mount.innerHTML = typeof window._renderCompositeCardFull !== 'function'
        ? '<p class="empty-message">Composite card renderer unavailable.</p>'
        : '';
      return;
    }
    // Ordered de-dupe by composite id: first entry's overrides + label win;
    // later entries referencing the SAME id just add to its label list (e.g.
    // a variant that inherits the baseline composite unchanged).
    var order = [], byId = {};
    panel.querySelectorAll('[data-model-composite]').forEach(function (el) {
      var id = (el.getAttribute('data-model-composite') || '').trim();
      if (!id) return;   // "(inherits baseline)" / no composite declared
      var label = el.classList.contains('cond-block')
        ? ((el.querySelector('.cond-block-title strong') || {}).textContent || 'baseline')
        : ((el.querySelector('code') || {}).textContent || 'variant');
      if (!byId[id]) {
        byId[id] = { id: id, overridesJson: el.getAttribute('data-model-overrides') || '{}', labels: [label] };
        order.push(id);
      } else if (byId[id].labels.indexOf(label) === -1) {
        byId[id].labels.push(label);
      }
    });
    if (!order.length) {
      mount.innerHTML = '<p class="empty-message">No composite declared for this study yet.</p>';
      var _lm0 = document.getElementById('model-loom-mount');
      if (_lm0) _lm0.innerHTML = '<p class="empty-message">No composite to show in the loom yet.</p>';
      return;
    }
    // Consolidation (Fable §4.2 / #14): the loom cards below ARE the study's
    // models — each is a full inline explorer with its OWN Configure & Inputs
    // panel, Run bar, and Outputs. That makes the separate "Runnable models"
    // section (composite id + Set composite + resolved params + run-status pill)
    // entirely redundant, so hide it. The cards are still derived from its
    // .cond-block elements' data-model-composite attributes below, and
    // _loadModelConfig still populates them off-screen (harmless), so nothing
    // downstream breaks. NOTE: the "Set composite" (repoint study.baseline)
    // authoring action lives only here, so it is re-surfaced behind an explicit
    // "Change model" toggle below (issue #1618, blocker A) — without it a study
    // created in the GUI could never be pointed at a model from the GUI.
    var modelSection = document.getElementById('model-section');
    if (modelSection) modelSection.style.display = 'none';
    mount.innerHTML = '';
    // Issue #1618, blocker A — re-surface the model-set control. The registry-
    // fed composite <select> + "Set composite" button live inside #model-section
    // (hidden just above as redundant with the loom cards); a toggle reveals it
    // so the user can point the study at a real composite from this tab. The
    // affordance is always offered, since a fresh "+ Study" scaffold starts on
    // the placeholder composite and MUST be repointed before it can run.
    if (modelSection) {
      // A fresh "+ Study" scaffold starts on the placeholder composite; detect
      // it so the control reads "Choose a model" (and opens on its own) rather
      // than "Change model" — the "next step" prompt the issue asks for.
      var _isPlaceholder = order.indexOf('replace_me.composites.placeholder') !== -1;
      var _editToggle = document.createElement('button');
      _editToggle.type = 'button';
      _editToggle.className = 'action-btn';
      _editToggle.style.cssText = 'font-size:0.82em;margin:0 0 10px' +
        (_isPlaceholder ? ';font-weight:600' : '');
      var _editToggleLabel = function (open) {
        _editToggle.textContent = open
          ? '✕ Done'
          : (_isPlaceholder ? '➕ Choose a model' : '✎ Change model');
      };
      var _openPicker = function () {
        modelSection.style.display = '';
        _editToggleLabel(true);
        if (typeof _populateBaselineCompositeSelects === 'function') {
          try { _populateBaselineCompositeSelects(); } catch (e) {}
        }
      };
      _editToggleLabel(false);
      _editToggle.addEventListener('click', function () {
        if (modelSection.style.display === 'none') { _openPicker(); }
        else { modelSection.style.display = 'none'; _editToggleLabel(false); }
      });
      // Only a brand-new placeholder study needs the model picker surfaced here
      // ("Choose a model", auto-opened below). A real study's "Change model" button
      // is removed — the Model Definition panel is the model view.
      if (_isPlaceholder) mount.appendChild(_editToggle);
      // Surface the picker immediately when there is no real model yet, so a
      // newly-created study lands on "Choose a model" without hunting (#1618).
      if (_isPlaceholder) _openPicker();
    }
    // The study's ONE canonical config (source of truth) — the vEcoli config both
    // model arms derive from (study.config, else three_arm.native_config, surfaced
    // by the template as data-study-config). Render it ONCE for the whole study so
    // every study shows the same legible config, instead of each arm's derived
    // params (run_config vs whole_config vs inlined). Absent → fall back to the
    // per-arm panels below (a non-comparison / single-model study).
    var _esc0 = window.SimTable ? window.SimTable.esc : function (s) { return String(s == null ? '' : s); };
    var _studyCfgRef = (mount.getAttribute('data-study-config') || '').trim();
    var _hasStudyCfg = !!_studyCfgRef;
    if (_hasStudyCfg) _renderStudyConfigPanel(mount, _studyCfgRef, _esc0);
    // Model-forward: render the composite AS A MODEL (contract/ports/math/symbols)
    // in the Composition mount. Uses the primary (baseline) composite.
    if (order.length) _renderModelDefinition(mount, order[0]);
    // The interactive composite cards (baseline + each variant, each a collapsible
    // "Explore composite" diagram) render in the LOOM sub-pane, not Composition —
    // Composition shows the model's definition + config, the Loom tab shows the
    // diagrams. _mountModelLoom() auto-opens the baseline card there.
    var loomMount = document.getElementById('model-loom-mount');
    var cardsMount = loomMount || mount;
    if (loomMount) loomMount.innerHTML = '';
    order.forEach(function (id) {
      var entry = byId[id];
      var wrap = document.createElement('div');
      wrap.className = 'model-composite-card-wrap';
      wrap.style.marginBottom = '12px';
      var esc = window.SimTable ? window.SimTable.esc : function (s) { return String(s == null ? '' : s); };
      // The study's actual config that runs this composite — the run_config
      // folded into the baseline condition's params (injected_processes,
      // cache_dir, generations, …). The "Configuration" section below renders
      // body.state, which IS the config for a model like Smoldyn (state == the
      // model file) but NOT for ecoli_baseline, whose study-specific config lives
      // in these overrides. Show it as a "Config used" panel ABOVE the card so a
      // reader sees which config produced this model without opening the loom.
      var _cfgObj = {}; try { _cfgObj = JSON.parse(entry.overridesJson || '{}'); } catch (e) {}
      var _cfgUsedHtml = '';
      // Suppressed when the study has a canonical config panel above — the arms
      // both derive from that ONE config, so per-arm param dumps would just be
      // the same thing shown twice (or the confusing run_config vs whole_config
      // split). Only shown for single-model studies with no canonical config.
      if (!_hasStudyCfg && _cfgObj && Object.keys(_cfgObj).length) {
        var _cfgUsedBody = (typeof window._jsonViewer === 'function')
          ? window._jsonViewer(_cfgObj)
          : '<pre style="white-space:pre;margin:0">' + esc(_yamlish(_cfgObj)) + '</pre>';
        _cfgUsedHtml = '<details class="model-config-used" open style="margin:0 0 8px 0">' +
          '<summary class="muted" style="font-size:0.78em;font-weight:600;text-transform:uppercase;letter-spacing:0.02em;cursor:pointer">Run parameters <span style="font-weight:400;text-transform:none">— the knobs this study runs the model with</span></summary>' +
          '<div class="model-config-used-pre cfgv-host" style="font-size:0.8em;line-height:1.45;background:var(--surface-2,#f6f8fa);border:1px solid var(--border,#e1e4e8);border-radius:6px;padding:8px 10px;margin:4px 0 0;overflow:auto;max-height:360px">' +
          _cfgUsedBody + '</div></details>';
      }
      // Header for this model: the COMPOSITE being configured (its short name),
      // not the raw uppercased study slug (which read as a cryptic
      // "REPRO-FIG5-VIRAL-LOAD"). Any arm labels that add real info beyond the
      // study slug / composite id (e.g. a variant name) are appended.
      var _studySlug = (typeof studyName === 'function' ? (studyName() || '') : '').toLowerCase();
      var _shortId = String(entry.id).split('.').pop();
      var _armExtra = entry.labels.filter(function (l) {
        var lc = String(l || '').toLowerCase();
        return lc && lc !== _studySlug && lc !== _shortId.toLowerCase() && lc !== 'baseline';
      });
      // The Model Definition panel already names the composite, so the bare
      // "COMPOSITE <name>" header is dropped; show a compact header only when a
      // VARIANT label adds information beyond the baseline.
      var _armHdr = _armExtra.length ? ('<div class="model-arm-head" style="display:flex;gap:7px;align-items:baseline;margin:6px 0 5px 2px">' +
        '<span style="font-size:0.68em;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--text-muted,#8a94a0)">Variant</span>' +
        '<code style="font-size:0.86em;font-weight:600">' + esc(_armExtra.map(String).join(' · ')) + '</code>' +
        '</div>') : '';
      wrap.innerHTML = _armHdr +
        '<p class="muted" style="font-size:0.85em;margin:0">Resolving composite…</p>';
      cardsMount.appendChild(wrap);
      // Expand a config-file reference (the vecoli arm's whole_config, or a
      // config_file) to the ACTUAL config that runs, so "Config used" shows the
      // real config instead of a bare path. (ecoli_baseline's config_file is
      // already folded server-side into params, so this only fires when a path
      // value survives — e.g. vecoli's whole_config.)
      var _cfgRef = (typeof _cfgObj.whole_config === 'string' && _cfgObj.whole_config) ||
                    (typeof _cfgObj.config_file === 'string' && _cfgObj.config_file) || '';
      if (!_hasStudyCfg && _cfgRef) {
        var _preEl = wrap.querySelector('.model-config-used-pre');
        var _cfApi = (window.DataSource && window.DataSource.apiUrl)
          ? window.DataSource.apiUrl.bind(window.DataSource) : function (p) { return p; };
        fetch(_cfApi('/api/study-config-file?study=' + encodeURIComponent(studyName()) +
                     '&ref=' + encodeURIComponent(_cfgRef)))
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (j) {
            if (!j || !j.content || !_preEl) return;
            // Show the config file's contents, then the non-path params (e.g.
            // variant) that select within it. Drop meta keys (_note) + the path.
            var merged = {};
            Object.keys(j.content).forEach(function (k) { if (k[0] !== '_') merged[k] = j.content[k]; });
            Object.keys(_cfgObj).forEach(function (k) {
              if (k !== 'whole_config' && k !== 'config_file') merged[k] = _cfgObj[k];
            });
            if (typeof window._jsonViewer === 'function') { _preEl.innerHTML = window._jsonViewer(merged); }
            else { _preEl.style.whiteSpace = 'pre'; _preEl.textContent = _yamlish(merged); }
          })
          .catch(function () { /* keep the bare-path fallback already rendered */ });
      }
      // Snapshot-aware: a read-only bundle has no live /api/composite-resolve,
      // so publish.py bakes the card payload to api/composite-resolve/<id>.json.
      var _mcApi = (window.DataSource && window.DataSource.apiUrl) ? window.DataSource.apiUrl.bind(window.DataSource) : function (p) { return p; };
      var _mcUrl = _isSnapshot()
        ? _mcApi('/api/composite-resolve/' + encodeURIComponent(entry.id) + '.json')
        : '/api/composite-resolve?id=' + encodeURIComponent(entry.id) + '&overrides=' + encodeURIComponent(entry.overridesJson);
      fetch(_mcUrl)
        .then(function (r) { return r.json().then(function (b) { return { status: r.status, body: b }; }); })
        .then(function (res) {
          var body = res.body;
          // A genuine miss (404 / non-JSON / no id) — the composite-resolve
          // route couldn't even identify the spec. A degraded-but-resolved
          // composite (wiring_status:"unavailable", parameters:{}) still has
          // an id/name/parameters shape and renders as the card's own
          // degraded state (never a 500) — same behavior as the Modules view.
          if (res.status !== 200 || !body || !body.id) {
            var note = document.createElement('p');
            note.className = 'muted'; note.style.cssText = 'font-size:0.85em;margin:0';
            note.textContent = 'No resolvable composite for "' + entry.id + '".';
            wrap.querySelector('p').replaceWith(note);
            return;
          }
          var cardHost = document.createElement('div');
          cardHost.innerHTML = window._renderCompositeCardFull(body);
          // Card starts COLLAPSED — click "▶ Explore" to open the inline
          // bigraph-loom explorer (its Configure · graph · Run · Outputs). The
          // Model tab is the study's model surface, but a study can declare
          // several composites, so eagerly mounting every loom is heavy; the
          // reader opens the one they want.
          var cardEl = cardHost.firstElementChild;
          wrap.querySelector('p').replaceWith(cardEl);
          // Seed the Explore loom with the study's config overrides so its
          // bigraph + Configure resolve CONFIG-APPLIED from the first open —
          // the injected processes (permeability, gillespie, …), cache_dir, and
          // knobs from the "Config used" panel above — instead of the bare
          // composite. The loom embed consumes ._overrides on mount
          // (_openCompositeLoomInline → ?id=&overrides=); without this seed the
          // model tab showed the default composite and Apply defaulted to
          // out/cache. Interactive Apply/Reset inside the card still take over.
          try {
            var _ov = (entry.overridesJson && entry.overridesJson !== '{}')
              ? entry.overridesJson : '';
            if (_ov && cardEl && cardEl.querySelector) {
              var _emb = cardEl.querySelector('.ccard-loom-embed');
              if (_emb) _emb._overrides = _ov;
            }
          } catch (e) { /* seeding is best-effort — bare loom still works */ }
          // The model file — each process's config formatted (for viva-smoldyn:
          // species / reactions / bounds) — shown ABOVE the loom explorer.
          // The Model Definition panel above renders each process's config cleanly,
          // so the raw "Model configuration" dump is gone. Collapse the composite
          // card (loom + code) behind an "Explore composite" toggle so the Model tab
          // stays card-like until the user opens the diagram — and the heavy loom is
          // only mounted on demand (it is lazy, so this also avoids load failures for
          // users who never open it).
          // Collapse behind an "Explore composite" toggle ONLY when the cards live
          // in the Composition mount. In the Loom sub-pane (cardsMount !== mount)
          // the card IS the content — show it directly, no toggle.
          if (cardsMount === mount && cardEl && cardEl.parentNode === wrap) {
            cardEl.style.display = 'none';
            var _expl = document.createElement('button');
            _expl.type = 'button';
            _expl.className = 'mdef-explore-btn';
            var _explLbl = function (open) {
              _expl.textContent = (open ? '▾ ' : '▸ ') + 'Explore composite — diagram, config & code';
            };
            _explLbl(false);
            _expl.addEventListener('click', function () {
              var open = cardEl.style.display === 'none';
              cardEl.style.display = open ? '' : 'none';
              _explLbl(open);
            });
            wrap.insertBefore(_expl, cardEl);
          }
        })
        .catch(function () {
          var note = document.createElement('p');
          note.className = 'muted'; note.style.cssText = 'font-size:0.85em;margin:0';
          note.textContent = 'Could not resolve "' + entry.id + '".';
          var p = wrap.querySelector('p'); if (p) p.replaceWith(note);
        });
    });
  }
  window._loadModelCards = _loadModelCards;

  // Coerce a raw <input> string to the composite's declared parameter type —
  // mirrors process_bigraph.composite_spec._cast's canonical type vocabulary
  // (integer/float/string/boolean; list/map are JSON-parsed best-effort) so a
  // saved override behaves the same as a composite-authored default of the
  // same declared type instead of always landing as a raw string.
  function _coerceParamValue(raw, type) {
    switch (type) {
      case 'integer': { var i = parseInt(raw, 10); return isNaN(i) ? raw : i; }
      case 'float': { var f = parseFloat(raw); return isNaN(f) ? raw : f; }
      case 'boolean': return /^(true|1|yes)$/i.test(String(raw).trim());
      case 'list': case 'map':
        try { return JSON.parse(raw); } catch (e) { return raw; }
      default: return raw;
    }
  }

  // Save edited baseline params via the SAME add-then-remove sequence
  // .baseline-composite-set already uses (there is no single "update in
  // place" endpoint — see that handler's own comment). Only params the user
  // actually EDITED this session (input.dataset.edited) are merged into a
  // COPY of the study's current full params (`overrides`) — an untouched
  // param must never be silently promoted from "composite default" to a
  // frozen explicit override just because a sibling field was edited, and an
  // edited param must never wipe every other already-authored override.
  function _saveModelParams(mount, overrides, btn, status) {
    var merged = Object.assign({}, overrides || {});
    var editedKeys = [];
    mount.querySelectorAll('.model-param-input').forEach(function (input) {
      if (input.dataset.edited !== '1') return;
      merged[input.dataset.paramKey] = _coerceParamValue(input.value, input.dataset.paramType);
      editedKeys.push(input.dataset.paramKey);
    });
    if (!editedKeys.length) { status.textContent = 'No changes to save.'; return; }
    var composite = btn.dataset.composite;
    var oldName = btn.dataset.baselineName;
    btn.disabled = true;
    status.textContent = 'Saving…';
    // In-place repoint preserves the baseline entry's name (issue #1618): the
    // old add(<name>-<suffix>)+remove(<name>) swap renamed the baseline on
    // every edit. study-baseline-set updates composite/params under the same
    // name in one call.
    api('POST', '/api/study-baseline-set', {study: studyName(), name: oldName, composite: composite, params: merged})
      .then(function (r) {
        if (r.status === 200) { location.reload(); return; }
        btn.disabled = false;
        status.textContent = 'Error: ' + (r.body && r.body.error || r.status);
      })
      .catch(function (err) {
        btn.disabled = false;
        status.textContent = 'Error: ' + (err.body && err.body.error || err.status);
      });
  }

  function _renderModelConfig(mount, params, overrides, esc, composite, baselineName) {
    var keys = Object.keys(params);
    if (!keys.length) {
      mount.innerHTML = '<p class="muted" style="font-size:0.85em;margin:0">This composite takes no configurable parameters.</p>';
      return;
    }
    var editable = !!baselineName;
    var effective = {};
    var rows = keys.map(function (k) {
      var def = params[k] || {};
      var overridden = overrides && (k in overrides);
      var val = overridden ? overrides[k] : def.default;
      effective[k] = val;
      var shown = (val === undefined || val === null) ? '—' : val;
      var valueCell = editable
        ? '<input type="text" class="model-param-input" data-param-key="' + esc(k) + '" ' +
          'data-param-type="' + esc(def.type || '') + '" value="' + esc(shown === '—' ? '' : shown) + '" ' +
          'style="width:100%;min-width:80px;font-family:monospace;font-size:0.85em;padding:2px 4px;box-sizing:border-box" />'
        : '<code>' + esc(shown) + '</code>';
      return '<tr' + (overridden ? ' style="background:var(--info-bg, #eff6ff)"' : '') + '>' +
        '<td style="padding:3px 8px"><code>' + esc(k) + '</code></td>' +
        '<td style="padding:3px 8px;color:var(--text-muted, #6b7280)">' + esc(def.type || '') + '</td>' +
        '<td style="padding:3px 8px">' + valueCell +
        (overridden ? ' <span style="color:var(--info-fg, #2563eb);font-size:0.72em;font-weight:600">override</span>' : '') + '</td>' +
        '<td style="padding:3px 8px;color:var(--text-muted, #6b7280)">' + esc(def.description || '') + '</td></tr>';
    }).join('');
    mount.innerHTML =
      '<div style="font-size:0.85em;color:#374151;margin-bottom:4px"><strong>Config that runs</strong> ' +
      '<span class="muted">— resolved parameters (composite defaults ⊕ this study\'s overrides)</span></div>' +
      '<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse;font-size:0.85em">' +
      '<thead><tr>' + ['Parameter', 'Type', 'Value', 'Description'].map(function (h) {
        return '<th style="text-align:left;padding:3px 8px;border-bottom:1px solid var(--border, #e5e7eb);color:var(--text-muted, #6b7280);">' + h + '</th>';
      }).join('') + '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
      (editable
        ? '<div style="display:flex;align-items:center;gap:8px;margin-top:6px">' +
          '<button type="button" class="action-btn model-config-save" style="font-size:0.8em">Save parameter changes</button>' +
          '<span class="model-config-status muted" style="font-size:0.8em"></span></div>'
        : '') +
      '<details style="margin-top:6px"><summary class="muted" style="cursor:pointer;font-size:0.82em">Full resolved config (JSON)</summary>' +
      '<pre style="font-size:0.78em;background:var(--subtle, #f8fafc);padding:8px;border-radius:4px;overflow-x:auto;margin:4px 0 0">' +
      esc(JSON.stringify(effective, null, 2)) + '</pre></details>';
    if (!editable) return;
    mount.querySelectorAll('.model-param-input').forEach(function (input) {
      input.addEventListener('input', function () { input.dataset.edited = '1'; });
    });
    var saveBtn = mount.querySelector('.model-config-save');
    var status = mount.querySelector('.model-config-status');
    saveBtn.dataset.composite = composite || '';
    saveBtn.dataset.baselineName = baselineName;
    saveBtn.addEventListener('click', function () {
      _saveModelParams(mount, overrides, saveBtn, status);
    });
  }

  // Simulations tab: the study's runs rendered with the SHARED Simulations-DB
  // table component (sim-table.js), filtered to this study via
  // /api/simulations?study=<slug>. One clean table (Run · Location · Origin ·
  // Emitter · Time · Status · ⬇Data/⬇Analysis) replacing the old bespoke
  // runs-table + baseline + simulation_set representations.
  var _studySimsLoaded = false;
  function _loadStudySims(force) {
    var mount = document.getElementById('study-sim-table');
    if (!mount || !window.SimTable) return;
    if (_studySimsLoaded && !force) return;
    _studySimsLoaded = true;
    var slug = studyName();
    mount.innerHTML = window.ProgressTrack ? window.ProgressTrack.loadingHtml('Loading simulations…') : '<p class="muted" style="margin:0">Loading simulations…</p>';
    var DS = window.DataSource;
    var url = (DS && DS.simulationsUrl) ? DS.apiUrl(DS.simulationsUrl(slug))
      : '/api/simulations?study=' + encodeURIComponent(slug);
    fetch(url).then(function (r) { return r.text(); }).then(function (t) {
      var d = {}; try { d = t ? JSON.parse(t) : {}; } catch (e) { d = {}; }
      var rows = (DS && DS.simulationsFilter) ? DS.simulationsFilter(d.simulations || [], slug) : (d.simulations || []);
      window.SimTable.renderTable(mount, rows, { scope: 'study', onRowClick: _showRunDetail });
      _resumePendingPolls(rows);
    }).catch(function () {
      window.SimTable.renderTable(mount, [], { scope: 'study' });
    });
  }
  window._loadStudySims = _loadStudySims;

  // Per-run detail panel (opened by clicking a row in the study Simulations
  // table): metadata + robust downloads + open-in-Composite-Explorer, PLUS
  // (Task E3) that run's figures/report-cards/results inline, so Simulations
  // is a real per-run hub — no new backend, reuses the run's store_path/
  // db_path/spec_id already on the row and existing endpoints/renderers.
  function _showRunDetail(row) {
    var host = document.getElementById('study-run-detail');
    if (!host || !row) return;
    var S = window.SimTable, e = S.esc;
    var runId = row.run_id || '';
    var hasData = !!(row.store_path || row.db_path);
    var slug = studyName();
    var BP = window.__BASE_PATH__ || "";
    var dl = hasData
      ? '<a class="action-btn" download href="' + BP + '/api/simulation-run-download?run_id=' + encodeURIComponent(runId) + '">⬇ Data (raw emitter)</a>'
      : '<span class="muted" style="font-size:0.85em">no persisted store</span>';
    var an = slug
      ? '<a class="action-btn" download href="' + BP + '/api/study-analysis-zip?study=' + encodeURIComponent(slug) + '">⬇ Analysis (figures / cards)</a>'
      : '';
    // Enforcement: the run opens in the Composite Explorer only when its
    // composite is a registered composite; otherwise we surface the gap.
    var explore = (runId && row.spec_id && row.composite_registered)
      ? '<a class="action-btn" href="' + (window.__BASE_PATH__ || '') + '/?focus=composite-explore&id=' + encodeURIComponent(row.spec_id) + '&run_id=' + encodeURIComponent(runId) + '#composite-explore">↗ Open run in Composite Explorer</a>'
      : '<span style="color:var(--err-fg, #b91c1c);font-size:0.85em">⚠ ' + (row.spec_id
          ? 'composite <code>' + e(row.spec_id) + '</code> is not registered — cannot open in the Explorer'
          : 'no composite associated with this run') + '</span>';
    var kv = function (k, v) {
      return '<div style="display:flex;gap:8px"><span class="muted" style="min-width:90px">' + e(k) + '</span><span>' + v + '</span></div>';
    };
    _currentRunDetailRow = row;
    var figs = _runDetailFiguresHtml(row);
    var rcHtml = _runDetailReportCardsHtml();
    var resultsHtml = _runDetailResultsSummaryHtml(row, figs.count, hasData);
    var sectionLabel = function (label) {
      return '<div class="muted" style="font-size:0.78em;text-transform:uppercase;letter-spacing:.04em;margin-bottom:4px">' + e(label) + '</div>';
    };
    // Provenance of an adopted remote run: these fields are engine-authored onto
    // the run row (lib/simulations_index._row_to_dict → remote_origin/ran_on/
    // source_ref) but were never surfaced in this panel. Render each ONLY when it
    // is actually present on the row — never invent or default a provenance value.
    var _ro = row.remote_origin || null;
    var _sref = row.source_ref || null;
    var _provRows = '';
    // A run computed on a remote backend. remote_origin present → its data is
    // still remote (s3); ran_on alone → the results were landed/adopted into
    // this workspace. The wording reflects what the fields actually say.
    if (_ro) {
      _provRows += kv('Method', 'remote run');
    } else if (row.ran_on) {
      _provRows += kv('Method', 'adopted remote run');
    }
    if (_ro && _ro.deployment) _provRows += kv('Origin host', '<code>' + e(_ro.deployment) + '</code>');
    var _backend = (_ro && _ro.backend) || row.ran_on;
    if (_backend) _provRows += kv('Backend', e(_backend));
    if (_ro && _ro.simulation_id != null) _provRows += kv('Simulation', '<code>' + e(_ro.simulation_id) + '</code>');
    if (_ro && _ro.experiment_id) _provRows += kv('Experiment', '<code>' + e(_ro.experiment_id) + '</code>');
    if (_ro && _ro.s3_uri) _provRows += kv('Source artifact', '<code>' + e(_ro.s3_uri) + '</code>');
    if (_sref && (_sref.commit_short || _sref.commit)) {
      var _short = _sref.commit_short || String(_sref.commit).slice(0, 10);
      var _commitHtml = _sref.commit_url
        ? '<a href="' + e(_sref.commit_url) + '" target="_blank" rel="noopener"><code>' + e(_short) + '</code></a>'
        : '<code>' + e(_short) + '</code>';
      _provRows += kv('Source commit', _commitHtml);
    }
    host.innerHTML =
      '<div class="panel" style="padding:12px 14px">' +
        '<div style="display:flex;align-items:center;gap:8px;margin-bottom:8px">' +
          '<strong>' + e(row.sim_name || row.label || runId) + '</strong>' +
          S.statusChip(row.status) + S.emitterPill(row.emitter_type) + S.originPill(row) +
          '<button type="button" class="btn-mini" style="margin-left:auto" onclick="document.getElementById(\'study-run-detail\').innerHTML=\'\'">✕</button>' +
        '</div>' +
        '<div style="display:grid;gap:4px;font-size:0.88em;margin-bottom:10px">' +
          kv('Run ID', '<code>' + e(runId) + '</code>') +
          kv('Composite', S.composite(row)) +
          kv('Location', S.location(row)) +
          kv('Time', e(S.fmtTime(row.completed_at || row.started_at))) +
          (row.n_steps != null ? kv('Steps', e(row.n_steps)) : '') +
        '</div>' +
        (_provRows
          ? '<div style="margin-bottom:10px">' + sectionLabel('Provenance') +
              '<div style="display:grid;gap:4px;font-size:0.88em">' + _provRows + '</div>' +
            '</div>'
          : '') +
        '<div style="display:flex;flex-wrap:wrap;gap:8px">' + dl + ' ' + an + ' ' + explore + '</div>' +
        '<div style="margin-top:12px">' + sectionLabel('Figures') +
          '<div id="run-detail-figures">' + figs.html + '</div>' +
        '</div>' +
        '<div style="margin-top:10px">' + sectionLabel('Report cards') + rcHtml + '</div>' +
        '<div style="margin-top:10px">' + sectionLabel('Results') + resultsHtml + '</div>' +
      '</div>';
    _wireFigureRunLinks(host);
    host.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  window._showRunDetail = _showRunDetail;

  function _loadCharts(panelId) {
    if (_chartsLoadedFor[panelId]) return;
    var panel = document.getElementById(panelId);
    if (!panel) return;
    _chartsLoadedFor[panelId] = true;
    // Both modes fetch the study-charts payload via DataSource: local mode
    // hits the live /api/study-charts/<slug> endpoint; snapshot mode reads the
    // /api/study-charts/<slug>.json the publisher base64-embedded at build
    // time (static charts only — live charts need a runs.db absent from the
    // snapshot). DataSource resolves the base-path-prefixed URL for either.
    var _cfg = window.__DASH_CONFIG__ || {};
    var _isSnapshot = _cfg.mode === 'snapshot';
    panel.innerHTML = window.ProgressTrack ? window.ProgressTrack.loadingHtml('Loading charts…') : '<p class="muted" style="margin:0">Loading charts…</p>';
    window.DataSource.loadStudyCharts(studyName())
      .then(function(d) {
        if (!d || !d.charts || !d.charts.length) {
          if (_isSnapshot) {
            panel.innerHTML = '<p class="muted" style="margin:0">No pre-rendered charts published for this study.</p>';
          } else {
            panel.innerHTML = (d && d.db_exists === false)
              ? '<p class="muted" style="margin:0">No run data or figures yet for this study.</p>'
              : '<p class="muted" style="margin:0">No chart data available for this study.</p>';
          }
          if (panelId === 'viz-charts-panel') {
            _figuresSourceState.charts = false;
            _updateFiguresEmptyState();
            _chartsCache = [];  // Task E3: settled — no charts to match a run
            _notifyFigureDataAvailable();
          }
          return;
        }
        // Render every pre-rendered chart — 'live' (runs.db), 'declared'
        // (study.yaml-registered viz, the common snapshot case), or unset —
        // except the checked-in 'static' charts, which get their own labeled
        // section below. (Previously only 'live'/unset rendered, so 'declared'
        // charts silently vanished in the published snapshot.)
        // Unify under Audit: behavior-test charts (source: 'live') now render
        // with their verdicts inside the Audit test cards, not here. The
        // Visualizations gallery shows only study/author figures — study.yaml
        // 'declared' visualizations and checked-in 'static' charts.
        var figs = d.charts.filter(function(c) { return c.source !== 'live'; });
        var declared = figs.filter(function(c) { return c.source !== 'static'; });
        var stat = figs.filter(function(c) { return c.source === 'static'; });
        var html = '';
        if (declared.length) {
          html += _renderDeclaredCharts(declared);
        }
        if (stat.length) {
          if (declared.length) {
            html += '<h3 class="section-title" style="margin-top:24px">Pre-rendered charts <span class="muted" style="font-weight:400;font-size:0.85em">(checked-in under <code>studies/' + studyName() + '/charts/</code>)</span></h3>';
          }
          html += stat.map(_renderChartCard).join('');
        }
        panel.innerHTML = html;
        _wireFigureRunLinks(panel);
        if (panelId === 'viz-charts-panel') {
          _figuresSourceState.charts = figs.length > 0;
          _updateFiguresEmptyState();
          _chartsCache = d.charts;  // Task E3: settled — per-item run_id (V3)
          _notifyFigureDataAvailable();
        }
      })
      .catch(function(e) {
        panel.innerHTML = '<p class="muted" style="color:var(--err-fg, #dc2626)">Chart load failed: ' + (e && e.message || e) + '</p>';
        if (panelId === 'viz-charts-panel') {
          _figuresSourceState.charts = false;
          _updateFiguresEmptyState();
        }
      });
  }

  // ── Seed a new study from a follow_up_studies[] entry ────────────────────
  function _seedFollowupStudy(parentStudyName, followupIdx) {
    if (!confirm('Seed a new study from this follow-up?\n\nA new study.yaml will be created under studies/<new-name>/ pre-populated with the follow-up context.')) {
      return;
    }
    api('POST', '/api/study-seed-followup', {parent: parentStudyName, followup_idx: followupIdx})
      .then(function(res) {
        if (res.status !== 200 || res.body.error) {
          alert('Seed failed: ' + (res.body.error || res.status));
          return;
        }
        alert('Created: ' + res.body.new_study_name + '\nOpening it now.');
        window.location.href = (window.__BASE_PATH__ || '') + '/studies/' +
          encodeURIComponent(res.body.new_study_name);
      });
  }
  window._seedFollowupStudy = _seedFollowupStudy;

  // ── Seed a new study from a discovery_implications.followup_study_proposals
  // entry (by id). This is what the "➕ Add to investigation" buttons call;
  // it was previously undefined on the study-detail page (the button did
  // nothing). Delegates to the shared seed endpoint with {parent, proposal_id}.
  function _seedFollowupProposal(parentStudyName, proposalId) {
    if (!confirm('Spawn a new study from this follow-up proposal?\n\n'
        + 'A new study.yaml will be created under studies/<new-name>/ with a '
        + 'leads-to edge back to ' + parentStudyName + '.')) {
      return;
    }
    var body = {parent: parentStudyName};
    if (proposalId) body.proposal_id = proposalId;
    api('POST', '/api/study-seed-followup', body)
      .then(function(res) {
        if (res.status !== 200 || res.body.error) {
          alert('Seed failed: ' + (res.body.error || res.status));
          return;
        }
        alert('Created: ' + res.body.new_study_name + '\nOpening it now.');
        window.location.href = (window.__BASE_PATH__ || '') + '/studies/' +
          encodeURIComponent(res.body.new_study_name);
      });
  }
  window._seedFollowupProposal = _seedFollowupProposal;

  // ── Pop out the bigraph-loom STATIC (read-only) view of a composite. Used by
  // the Build-tab Model block.
  //
  // Snapshot mode (the hosted read-only dashboard) serves pre-resolved composite
  // state as STATIC FILES at <basePath>/api/composite-state/<id>.json and the
  // loom entry point at <basePath>/bigraph-loom/ — BOTH must carry the configured
  // base path (e.g. /v2ecoli/dashboard on a GitHub Pages project site). The live
  // server instead answers the query form /api/composite-state?ref=<id> at the
  // origin root. Using the live form (or omitting the base path) in snapshot mode
  // 404s the pop-out — mirror walkthrough.js _loomStaticPopout here.
  function _openCompositeLoom(composite) {
    if (!composite) return;
    var cfg = (typeof window !== 'undefined' && window.__DASH_CONFIG__) || {};
    var isSnap = cfg.mode === 'snapshot';
    var origin = (typeof location !== 'undefined' && location.origin
                  && /^https?:/.test(location.origin)) ? location.origin : '';
    // basePath applies in BOTH modes now: snapshot (published subpath) and live
    // hosting under a prefix (e.g. /workbench). Empty in normal local serving.
    var base = origin + (cfg.basePath || '');
    var u;
    if (isSnap) {
      // Published bundle: no live backend → read-only wiring from a static snapshot.
      var stateUrl = base + '/api/composite-state/' + encodeURIComponent(composite) + '.json';
      u = base + '/bigraph-loom/index.html?static=1&stateUrl=' + encodeURIComponent(stateUrl);
    } else {
      // Live dashboard: full Setup & Run (loom self-hydrates via ?id= → /api/composite-state?ref=).
      u = base + '/bigraph-loom/index.html?id=' + encodeURIComponent(composite);
    }
    window.open(u, 'loom', 'width=1200,height=840');
  }
  window._openCompositeLoom = _openCompositeLoom;

  // --- Inline-edit (overview fields: objective, conclusion, question, hypothesis, status) ---
  function _saveOverviewField(field, value) {
    var url = '/api/study/' + encodeURIComponent(studyName());
    if (field === 'objective') {
      return api('PATCH', url, {objective: value});
    }
    if (field === 'conclusion') {
      // The consolidated PATCH takes `conclusions` (mirrors study.yaml); the old
      // study-set-conclusion path silently read `markdown`, so sending `text`
      // blanked the field — fixed here.
      return api('PATCH', url, {conclusions: value});
    }
    if (field === 'question' || field === 'hypothesis' || field === 'status') {
      var overview = {};
      overview[field] = value;
      return api('PATCH', url, {overview: overview});
    }
    return Promise.resolve();
  }


  function makeEditable(el) {
    if (!el) return;
    var placeholder = el.dataset.placeholder || '';
    var field = el.dataset.field || el.id.replace(/-text$/, '');
    el.addEventListener('click', function() {
      if (el.querySelector('textarea')) return;
      var current = el.textContent.trim();
      var t = document.createElement('textarea');
      t.value = (current === placeholder) ? '' : current;
      t.rows = 4;
      t.style.width = '100%';
      el.innerHTML = '';
      el.appendChild(t);
      t.focus();
      t.addEventListener('blur', function() {
        _saveOverviewField(field, t.value).then(function() {
          el.textContent = t.value || placeholder;
        });
      });
    });
  }

  document.querySelectorAll('[data-editable="true"]').forEach(function(el) {
    makeEditable(el);
  });

  // --- v4 narrative-spine forms: report / study_card / biological_summary /
  // conclusion_verdicts. Every [data-narrative-path] input saves to the
  // generic /api/study-narrative-set on blur (text/textarea) or change
  // (select). The path is a dotted route into the v4 narrative-spine
  // sub-tree; the backend resolves it, creates parents as needed, and
  // atomically writes study.yaml.
  function _saveNarrative(el) {
    var path = el.dataset.narrativePath;
    if (!path) return;
    var value = el.value;
    el.classList.remove('narrative-saved', 'narrative-error');
    return api('PATCH', '/api/study/' + encodeURIComponent(studyName()), {
      narrative: {path: path, value: value},
    }).then(function(res) {
      // api() returns {status, body}. 200 + body.ok === success.
      if (res && res.status === 200 && res.body && res.body.ok) {
        el.classList.add('narrative-saved');
        setTimeout(function() { el.classList.remove('narrative-saved'); }, 700);
      } else {
        el.classList.add('narrative-error');
        var detail = (res && res.body && res.body.error) || (res && res.status) || 'unknown';
        el.title = 'Save failed: ' + detail;
      }
    }).catch(function(e) {
      el.classList.add('narrative-error');
      el.title = 'Network error: ' + (e && e.message || e);
    });
  }
  // Grow a textarea to fit its content so the caveat/conclusion/biology boxes
  // show all their text at once instead of a fixed 2–3 rows with an inner
  // scrollbar. Runs on init and on every keystroke.
  function _autoGrow(el) {
    if (!el || (el.tagName || '').toLowerCase() !== 'textarea') return;
    el.style.height = 'auto';
    el.style.height = Math.max(el.scrollHeight, 38) + 'px';
  }
  // Re-fit every auto-grow box (used after a tab becomes visible: hidden
  // textareas measure scrollHeight 0 and would otherwise stay at min height).
  window._autoGrowTextareas = function () {
    document.querySelectorAll('.narrative-textarea').forEach(_autoGrow);
  };
  document.querySelectorAll('[data-narrative-path]').forEach(function(el) {
    var tag = (el.tagName || '').toLowerCase();
    // Selects save on change (immediate, no need to wait for blur). Text
    // inputs + textareas save on blur so the user can type without round-
    // tripping per keystroke.
    var evt = (tag === 'select') ? 'change' : 'blur';
    el.addEventListener(evt, function() { _saveNarrative(el); });
    if (tag === 'textarea') {
      _autoGrow(el);                                            // size to initial content
      el.addEventListener('input', function() { _autoGrow(el); });
    }
  });
  // Re-fit on window resize: line-wrapping changes with width, so a full-width
  // box needs fewer rows than the same text at 90ch and vice-versa.
  window.addEventListener('resize', function() {
    document.querySelectorAll('.narrative-textarea').forEach(_autoGrow);
  });

  // Progressive disclosure: an empty optional narrative field renders a quiet
  // "+ Add …" button plus its editor pre-hidden (and already save-bound via the
  // [data-narrative-path] pass above). Clicking the button reveals the editor,
  // focuses it, and hides itself. No re-binding needed — the editor was always
  // in the DOM.
  document.querySelectorAll('.add-field-btn[data-reveal-field]').forEach(function(btn) {
    btn.addEventListener('click', function() {
      var path = btn.dataset.revealField;
      var ed = document.querySelector('[data-field-editor="' + path + '"]');
      if (!ed) return;
      ed.classList.remove('is-hidden');
      btn.classList.add('is-hidden');
      var field = ed.matches('textarea,input,select') ? ed : ed.querySelector('textarea,input,select');
      if (field) {
        field.focus();
        if ((field.tagName || '').toLowerCase() === 'textarea') _autoGrow(field);
      }
    });
  });

  // --- Helpers: attach a click handler to every button matching a CSS class ---
  function bindAll(selector, handler) {
    document.querySelectorAll(selector).forEach(function(btn) {
      btn.addEventListener('click', function(ev) { handler(btn, ev); });
    });
  }

  // ── Read-only study history (Project A) ───────────────────────────────────
  // A git-commit-record view: the commits that touched this study's study.yaml +
  // declared model, merged with its runs. Select a commit → its text + unified
  // diff vs the previous commit; select a run → its outcome + a compare-to picker.
  // No restore. Live reads the three /api/study/<slug>/{history,version,diff}
  // routes; snapshot reads the baked payload (versions/diffs maps inline).
  var _studyHistoryState = null;  // {payload, slug, commits:[entry...]}

  function _shEsc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function _shRelTime(iso) {
    try {
      var then = new Date(iso).getTime();
      var secs = Math.max(0, (Date.now() - then) / 1000);
      var units = [[31536000, 'y'], [2592000, 'mo'], [86400, 'd'],
                   [3600, 'h'], [60, 'm']];
      for (var i = 0; i < units.length; i++) {
        if (secs >= units[i][0]) return Math.floor(secs / units[i][0]) + units[i][1] + ' ago';
      }
      return 'just now';
    } catch (e) { return iso || ''; }
  }

  // Minimal unified-diff renderer (no library): color added/removed/hunk lines.
  function _shRenderDiff(diff) {
    if (!diff) return '<div class="muted">No changes between these versions.</div>';
    var lines = String(diff).split('\n').map(function (ln) {
      var cls = '';
      if (ln[0] === '+' && ln.slice(0, 3) !== '+++') cls = 'color:#1a7f37;background:#e6ffec;';
      else if (ln[0] === '-' && ln.slice(0, 3) !== '---') cls = 'color:#cf222e;background:#ffebe9;';
      else if (ln[0] === '@') cls = 'color:#8250df;';
      else if (ln.slice(0, 4) === 'diff' || ln.slice(0, 3) === '+++' || ln.slice(0, 3) === '---') cls = 'color:#57606a;';
      return '<div style="' + cls + 'white-space:pre;">' + _shEsc(ln) + '</div>';
    });
    return '<div class="study-history-diff" style="font-family:ui-monospace,monospace;font-size:12px;'
      + 'border:1px solid var(--border,#e2e2e2);border-radius:6px;overflow:auto;max-height:50vh;">'
      + lines.join('') + '</div>';
  }

  function _shPrevCommitSha(sha) {
    var commits = (_studyHistoryState && _studyHistoryState.commits) || [];
    for (var i = 0; i < commits.length; i++) {
      if (commits[i].sha === sha) return (commits[i + 1] || {}).sha || null;  // newest-first
    }
    return null;
  }

  async function _shShowCommit(sha, path) {
    var host = document.getElementById('study-history-detail');
    if (!host) return;
    var st = _studyHistoryState;
    if (!st) return;
    host.innerHTML = '<div class="muted">Loading version…</div>';
    var prev = _shPrevCommitSha(sha);
    var DS = window.DataSource;
    var text = null, diff = null, notBaked = false;
    if (DS.isOffline && DS.isOffline()) {
      var versions = (st.payload && st.payload.versions) || {};
      var diffs = (st.payload && st.payload.diffs) || {};
      // The snapshot bakes study.yaml history only — a model-only change isn't
      // in the versions map. Distinguish "not in this snapshot" from "absent".
      notBaked = !Object.prototype.hasOwnProperty.call(versions, sha);
      text = versions[sha];
      diff = diffs[sha];
    } else {
      var vr = await DS.loadStudyVersion(st.slug, sha, path);
      text = vr && vr.text;
      if (prev) {
        var dr = await DS.loadStudyDiff(st.slug, prev, sha, path);
        diff = dr && dr.diff;
      }
    }
    var head = '<h3 style="margin:0 0 6px;">' + _shEsc(path) + '</h3>'
      + '<div class="muted" style="margin-bottom:10px;">commit <code>'
      + _shEsc(String(sha).slice(0, 10)) + '</code>'
      + (prev ? ' · diff vs previous commit' : ' · first commit (no previous)') + '</div>';
    var body;
    if (notBaked) {
      body = '<div class="muted">This change isn\u2019t included in the published snapshot '
        + '(only study.yaml history is baked). Open the interactive version to view it.</div>';
    } else {
      var diffHtml = prev ? ('<h4 style="margin:14px 0 6px;">Diff</h4>' + _shRenderDiff(diff)) : '';
      var textHtml = '<h4 style="margin:14px 0 6px;">File at this version</h4>'
        + '<pre style="white-space:pre;overflow:auto;max-height:50vh;border:1px solid var(--border,#e2e2e2);'
        + 'border-radius:6px;padding:10px;font-size:12px;">'
        + _shEsc(text == null ? '(file absent at this commit)' : text) + '</pre>';
      body = diffHtml + textHtml;
    }
    host.innerHTML = head + body;
  }

  function _shShowRun(runId) {
    var host = document.getElementById('study-history-detail');
    var st = _studyHistoryState;
    if (!host || !st) return;
    var runs = (st.payload.entries || []).filter(function (e) { return e.kind === 'run'; });
    var run = runs.filter(function (r) { return r.run_id === runId; })[0];
    if (!run) { host.innerHTML = '<div class="muted">Run not found.</div>'; return; }
    var cfg = run.config || {};
    var rows = Object.keys(cfg).map(function (k) {
      return '<tr><td style="padding:2px 10px 2px 0;"><code>' + _shEsc(k) + '</code></td><td>'
        + _shEsc(typeof cfg[k] === 'object' ? JSON.stringify(cfg[k]) : cfg[k]) + '</td></tr>';
    }).join('');
    var others = runs.filter(function (r) { return r.run_id !== runId; });
    var opts = others.map(function (r) {
      return '<option value="' + _shEsc(r.run_id) + '">' + _shEsc(r.label || r.run_id)
        + ' · ' + _shRelTime(r.timestamp) + '</option>';
    }).join('');
    var cmp = others.length
      ? ('<h4 style="margin:14px 0 6px;">Compare parameters to another run</h4>'
         + '<select id="study-history-cmp" data-run-id="' + _shEsc(runId) + '">'
         + '<option value="">Choose a run…</option>' + opts + '</select>'
         + '<div id="study-history-cmp-out" style="margin-top:10px;"></div>')
      : '';
    host.innerHTML =
      '<h3 style="margin:0 0 6px;">Run ' + _shEsc(run.label || run.run_id) + '</h3>'
      + '<div class="muted" style="margin-bottom:10px;">' + _shEsc(run.status || 'unknown')
      + ' · ' + _shRelTime(run.timestamp)
      + (run.orphan_run ? ' · <span title="No recorded commit backs this run">⚠ no matching commit</span>' : '')
      + '</div>'
      + (rows ? '<table style="font-size:13px;border-collapse:collapse;">' + rows + '</table>'
              : '<div class="muted">No recorded parameters.</div>')
      + cmp;
    // Delegated change handler (not inline on*, same reason as the timeline).
    var sel = document.getElementById('study-history-cmp');
    if (sel) sel.addEventListener('change', function () {
      _shCompareRuns(sel.dataset.runId, sel.value);
    });
  }

  function _shRunById(id) {
    var st = _studyHistoryState;
    return ((st && st.payload.entries) || []).filter(
      function (e) { return e.kind === 'run' && e.run_id === id; })[0];
  }

  function _shCompareRuns(aId, bId) {
    var out = document.getElementById('study-history-cmp-out');
    if (!out) return;
    if (!bId) { out.innerHTML = ''; return; }
    var a = _shRunById(aId), b = _shRunById(bId);
    if (!a || !b) { out.innerHTML = '<div class="muted">Run not found.</div>'; return; }
    var ca = a.config || {}, cb = b.config || {};
    var keys = Object.keys(ca).concat(Object.keys(cb)).filter(
      function (k, i, arr) { return arr.indexOf(k) === i; }).sort();
    var rows = keys.map(function (k) {
      var va = typeof ca[k] === 'object' ? JSON.stringify(ca[k]) : ca[k];
      var vb = typeof cb[k] === 'object' ? JSON.stringify(cb[k]) : cb[k];
      var same = String(va) === String(vb);
      return '<tr style="' + (same ? '' : 'background:#fff8c5;') + '">'
        + '<td style="padding:2px 10px 2px 0;"><code>' + _shEsc(k) + '</code></td>'
        + '<td style="padding:2px 10px;">' + _shEsc(va == null ? '—' : va) + '</td>'
        + '<td style="padding:2px 10px;">' + _shEsc(vb == null ? '—' : vb) + '</td></tr>';
    }).join('');
    out.innerHTML = '<table style="font-size:13px;border-collapse:collapse;">'
      + '<tr><th style="text-align:left;">param</th><th style="text-align:left;">'
      + _shEsc(a.label || aId) + '</th><th style="text-align:left;">'
      + _shEsc(b.label || bId) + '</th></tr>' + rows + '</table>';
  }
  window._shCompareRuns = _shCompareRuns;

  // Prefer study.yaml as the view target (always baked in snapshot); fall back
  // to the first touched file for a commit that only changed the model.
  function _shCommitViewPath(e) {
    var t = (e && e.touched) || [];
    for (var i = 0; i < t.length; i++) {
      if (/study\.yaml$/.test(t[i])) return t[i];
    }
    return t[0] || '';
  }

  // Handlers are wired via delegated listeners on data-* attributes, NOT inline
  // on* strings: an inline handler built from data runs after the browser
  // entity-decodes the attribute, so escaping cannot protect it (a crafted sha /
  // filename / run label could execute). data-* values are read as literal
  // strings, so _shEsc on them is sufficient.
  function _shTimelineRow(e) {
    var isCommit = e.kind === 'commit';
    var icon = isCommit ? '◆' : '▶';
    var title = isCommit ? (e.subject || e.short)
      : (e.label || e.run_id) + ' · ' + (e.status || '');
    var sub = isCommit ? ('commit ' + (e.short || '')) : 'run';
    var data = isCommit
      ? ('data-kind="commit" data-sha="' + _shEsc(e.sha)
         + '" data-path="' + _shEsc(_shCommitViewPath(e)) + '"')
      : ('data-kind="run" data-run-id="' + _shEsc(e.run_id) + '"');
    return '<button class="study-history-row" ' + data + ' '
      + 'style="display:block;width:100%;text-align:left;border:0;background:none;cursor:pointer;'
      + 'padding:8px 6px;border-bottom:1px solid var(--border,#f0f0f0);">'
      + '<div style="font-weight:600;">' + icon + ' ' + _shEsc(title) + '</div>'
      + '<div class="muted" style="font-size:12px;">' + _shEsc(sub)
      + ' · ' + _shRelTime(e.timestamp) + '</div></button>';
  }

  async function _loadStudyHistory(slug) {
    var timeline = document.getElementById('study-history-timeline');
    if (!timeline || !slug) return;
    timeline.innerHTML = '<div class="study-history-loading muted">Loading history…</div>';
    var payload;
    try {
      payload = await window.DataSource.loadStudyHistory(slug);
    } catch (e) { payload = null; }
    if (!payload) {
      timeline.innerHTML = '<div class="muted">History unavailable.</div>';
      return;
    }
    var entries = payload.entries || [];
    _studyHistoryState = {
      payload: payload, slug: slug,
      commits: entries.filter(function (e) { return e.kind === 'commit'; }),
    };
    if (!entries.length) {
      timeline.innerHTML = '<div class="muted">No history yet'
        + (payload.git_available ? '' : ' — this workspace is not a git repository')
        + '.</div>';
      return;
    }
    var note = payload.git_available ? ''
      : '<div class="muted" style="font-size:12px;padding:6px;">No git history — showing runs only.</div>';
    timeline.innerHTML = note + entries.map(_shTimelineRow).join('');
    // Delegated click (bound once) — see _shTimelineRow on why not inline on*.
    if (!timeline._shBound) {
      timeline.addEventListener('click', function (ev) {
        var row = ev.target.closest && ev.target.closest('.study-history-row');
        if (!row) return;
        if (row.dataset.kind === 'commit') _shShowCommit(row.dataset.sha, row.dataset.path || '');
        else _shShowRun(row.dataset.runId);
      });
      timeline._shBound = true;
    }
    // Open the newest entry by default.
    var first = entries[0];
    if (first.kind === 'commit') _shShowCommit(first.sha, _shCommitViewPath(first));
    else _shShowRun(first.run_id);
  }
  window._shShowCommit = _shShowCommit;
  window._shShowRun = _shShowRun;
  window._loadStudyHistory = _loadStudyHistory;

  function studyName() { return window._studyName; }

  // --- Variants & findings authoring (issue #1618, blocker B) ---
  // Inline onsubmit handlers resolve against global scope, so these are exposed
  // on window. Each posts to an existing (variant) or new (finding) endpoint and
  // reloads so the server-rendered lists/cards refresh.
  function _submitStudyVariantAdd(form) {
    var status = form.parentNode.querySelector('.study-variant-add-status');
    var name = (form.name && form.name.value || '').trim();
    var base = (form.base_composite && form.base_composite.value || '').trim();
    var ovrRaw = (form.overrides && form.overrides.value || '').trim();
    if (!name) { if (status) status.textContent = 'Name required.'; return false; }
    var overrides = {};
    if (ovrRaw) {
      try { overrides = JSON.parse(ovrRaw); }
      catch (e) { if (status) status.textContent = 'Overrides must be valid JSON (e.g. {"k": 2}).'; return false; }
      if (typeof overrides !== 'object' || Array.isArray(overrides)) {
        if (status) status.textContent = 'Overrides must be a JSON object.'; return false;
      }
    }
    if (status) status.textContent = 'Adding…';
    api('POST', '/api/study-variant-add',
        {study: studyName(), name: name, base_composite: base, parameter_overrides: overrides})
      .then(function (r) {
        if (r.status === 200) { location.reload(); return; }
        if (status) status.textContent = 'Error: ' + (r.body && r.body.error || r.status);
      })
      .catch(function (err) { if (status) status.textContent = 'Error: ' + (err.body && err.body.error || err.status); });
    return false;
  }
  window._submitStudyVariantAdd = _submitStudyVariantAdd;

  function _submitStudyInterventionAdd(form) {
    var status = form.parentNode.querySelector('.study-intervention-add-status');
    var name = (form.name && form.name.value || '').trim();
    var description = (form.description && form.description.value || '').trim();
    var variant = (form.variant && form.variant.value || '').trim();
    var ovrRaw = (form.overrides && form.overrides.value || '').trim();
    if (!name) { if (status) status.textContent = 'Name required.'; return false; }
    var overrides = null;
    if (ovrRaw) {
      try { overrides = JSON.parse(ovrRaw); }
      catch (e) { if (status) status.textContent = 'Overrides must be valid JSON (e.g. {"k": 2}).'; return false; }
      if (typeof overrides !== 'object' || Array.isArray(overrides)) {
        if (status) status.textContent = 'Overrides must be a JSON object.'; return false;
      }
    }
    if (status) status.textContent = 'Adding…';
    var body = {study: studyName(), name: name, description: description};
    if (variant) body.variant = variant;
    if (overrides) body.param_overrides = overrides;
    api('POST', '/api/study-intervention-add', body)
      .then(function (r) {
        if (r.status === 200) { location.reload(); return; }
        if (status) status.textContent = 'Error: ' + (r.body && r.body.error || r.status);
      })
      .catch(function (err) { if (status) status.textContent = 'Error: ' + (err.body && err.body.error || err.status); });
    return false;
  }
  window._submitStudyInterventionAdd = _submitStudyInterventionAdd;

  function _submitStudyFindingAdd(form) {
    var status = form.parentNode.querySelector('.study-finding-add-status');
    var statement = (form.statement && form.statement.value || '').trim();
    var st = (form.status && form.status.value || 'novel').trim();
    var explanation = (form.explanation && form.explanation.value || '').trim();
    if (!statement) { if (status) status.textContent = 'Statement required.'; return false; }
    if (status) status.textContent = 'Adding…';
    api('POST', '/api/study-finding-add',
        {study: studyName(), statement: statement, status: st, explanation: explanation})
      .then(function (r) {
        if (r.status === 200) { location.reload(); return; }
        if (status) status.textContent = 'Error: ' + (r.body && r.body.error || r.status);
      })
      .catch(function (err) { if (status) status.textContent = 'Error: ' + (err.body && err.body.error || err.status); });
    return false;
  }
  window._submitStudyFindingAdd = _submitStudyFindingAdd;

  function _submitStudyBehaviorTestAdd(form) {
    var status = form.parentNode.querySelector('.study-behavior-test-add-status');
    var name = (form.name && form.name.value || '').trim();
    var classification = (form.classification && form.classification.value || 'primary').trim();
    var description = (form.description && form.description.value || '').trim();
    if (!name) { if (status) status.textContent = 'Test name required.'; return false; }
    if (status) status.textContent = 'Declaring…';
    api('POST', '/api/study-behavior-test-add',
        {study: studyName(), name: name, classification: classification, description: description})
      .then(function (r) {
        if (r.status === 200) { location.reload(); return; }
        if (status) status.textContent = 'Error: ' + (r.body && r.body.error || r.status);
      })
      .catch(function (err) { if (status) status.textContent = 'Error: ' + (err.body && err.body.error || err.status); });
    return false;
  }
  window._submitStudyBehaviorTestAdd = _submitStudyBehaviorTestAdd;

  // Grading editor (#1618 grading follow-up): reveal the pass_if inputs the
  // chosen operator needs, and write measure/pass_if onto a declared behavior
  // test via /api/study-behavior-test-update. Once both are set, "Run tests"
  // (/api/study-grade) grades it against the latest run with no re-simulation.
  function _studyBtGradingToggle(sel) {
    var form = sel.form || sel.closest('form');
    if (!form) return true;
    var op = sel.value;
    var show = {
      '<=': ['value'], '>=': ['value'],
      'band': ['low', 'high'], 'tol': ['target', 'tolerance'],
    }[op] || [];
    ['value', 'low', 'high', 'target', 'tolerance'].forEach(function (f) {
      var lab = form.querySelector('.study-bt-grading-f-' + f);
      if (lab) lab.style.display = (show.indexOf(f) >= 0) ? '' : 'none';
    });
    return true;
  }
  window._studyBtGradingToggle = _studyBtGradingToggle;

  function _submitStudyBehaviorTestGrading(form) {
    var status = form.querySelector('.study-bt-grading-status');
    var name = (form.getAttribute('data-name') || '').trim();
    var measure = (form.measure && form.measure.value || '').trim();
    var op = form.op && form.op.value;
    var num = function (f) {
      var el = form.querySelector('[name="' + f + '"]');
      var v = el && el.value !== '' ? Number(el.value) : NaN;
      return isFinite(v) ? v : null;
    };
    var pass_if = null;
    if (op === '<=' || op === '>=') {
      var v = num('value');
      if (v !== null) pass_if = {operator: op, value: v};
    } else if (op === 'band') {
      var lo = num('low'), hi = num('high');
      if (lo !== null && hi !== null) pass_if = {low: lo, high: hi};
    } else if (op === 'tol') {
      var t = num('target'), tol = num('tolerance');
      if (t !== null && tol !== null) pass_if = {target: t, tolerance: tol};
    }
    if (!measure && !pass_if) {
      if (status) status.textContent = 'Enter a measure and/or a complete pass_if.';
      return false;
    }
    var body = {study: studyName(), name: name};
    if (measure) body.measure = measure;
    if (pass_if) body.pass_if = pass_if;
    if (status) status.textContent = 'Saving…';
    api('POST', '/api/study-behavior-test-update', body)
      .then(function (r) {
        if (r.status !== 200) {
          if (status) status.textContent = 'Error: ' + (r.body && r.body.error || r.status);
          return;
        }
        if (status) {
          status.textContent = (r.body && r.body.graded)
            ? 'Saved — click “Run tests” above to grade.'
            : 'Saved (still needs both a measure and a pass_if to grade).';
        }
        if (typeof window._reloadStudyAndTests === 'function') window._reloadStudyAndTests();
        else location.reload();
      })
      .catch(function (err) { if (status) status.textContent = 'Error: ' + (err.body && err.body.error || err.status); });
    return false;
  }
  window._submitStudyBehaviorTestGrading = _submitStudyBehaviorTestGrading;

  // --- Analyses (Model tab) ---
  // Reuses /api/study-set-analyses (lib.metadata_mutations.set_investigation_analyses,
  // which despite its name resolves any study by name via study_dir() — flat
  // studies/<name>/ preferred over legacy investigations/<name>/, so this works
  // for an ungrouped study exactly like a grouped one).
  //
  // item 69 (#3, folded in) — populate #study-analyses-list from the live
  // /api/visualization-classes registry (filtered to kind === 'analysis'),
  // preserving any name already declared in window._study.analyses[].name
  // even if the current registry doesn't have it — same honest-degrade
  // convention as _populateBaselineCompositeSelects above, and the identical
  // fix item 69 phase 2 made for the legacy per-investigation panel
  // (walkthrough.js _loadInvAnalyses). window._study is the parsed
  // /api/study/{slug} payload (extra="allow" pass-through of spec.yaml), so
  // analyses[] is read directly — no raw-file scrape needed here.
  function _loadStudyAnalyses() {
    var mount = document.getElementById('study-analyses-list');
    if (!mount || !window.ChecklistSelect) return;
    var declared = ((window._study || {}).analyses || [])
      .map(function (a) { return a && a.name; }).filter(Boolean);
    fetch('/api/visualization-classes').then(function (r) { return r.json(); })
      .then(function (data) { return (data && data.classes || []).filter(function (c) { return c.kind === 'analysis'; }); })
      .catch(function () { return []; })
      .then(function (classes) {
        // No ANALYSIS_REGISTRY entries and nothing declared → the dispatch-time
        // analysis picker is N/A for this workspace; hide the whole control
        // rather than show an empty "No analyses registered / Save" block.
        var section = document.getElementById('study-analyses-section');
        if (!classes.length && !declared.length) {
          if (section) section.style.display = 'none';
          return;
        }
        if (section) section.style.display = '';
        var known = {};
        var items = classes.map(function (c) {
          known[c.name] = true;
          return { value: c.name, label: c.name, selected: declared.indexOf(c.name) >= 0, title: c.doc };
        });
        declared.forEach(function (n) {
          if (!known[n]) items.push({ value: n, label: n, selected: true, flagged: true });
        });
        window.ChecklistSelect.render(mount, {
          items: items,
          filterPlaceholder: 'Filter analyses…',
          emptyText: 'No analyses registered — install a workspace that provides ANALYSIS_REGISTRY entries.',
        });
      });
  }
  window._loadStudyAnalyses = _loadStudyAnalyses;

  function _saveStudyAnalyses() {
    var mount = document.getElementById('study-analyses-list');
    var status = document.getElementById('study-analyses-status');
    if (!mount || !window.ChecklistSelect) return;
    var names = window.ChecklistSelect.selected(mount);
    var analyses = names.map(function (n) { return {name: n, params: {}}; });
    if (status) status.textContent = 'Saving…';
    api('POST', '/api/study-set-analyses', {investigation: studyName(), analyses: analyses})
      .then(function (r) {
        if (status) {
          status.textContent = (r.status === 200)
            ? 'Saved.'
            : 'Error: ' + (r.body && r.body.error || r.status);
        }
      });
  }
  window._saveStudyAnalyses = _saveStudyAnalyses;

  // --- Header actions ---
  bindAll('.btn-rename', function() {
    var n = prompt('New name (lowercase + dashes):', studyName());
    if (!n) return;
    // study-rename handler (_post_study_rename_for_test) uses body key "study"
    api('POST', '/api/study-rename', {study: studyName(), new_name: n})
      .then(function(res) {
        if (res.status === 200) window.location = (window.__BASE_PATH__ || '') + '/studies/' + n;
        else alert(res.body.error || 'Rename failed');
      });
  });

  bindAll('.btn-export', function() {
    // A location assignment bypasses the fetch/XHR/EventSource base-path shim.
    window.location = (window.__BASE_PATH__ || "") + '/api/study-export?study=' + encodeURIComponent(studyName());
  });

  // "Run current spec" — force-relaunch this study's baseline as a brand-new
  // run, RE-DERIVING spec_id/params/n_steps/emitter/etc. from the study's
  // CURRENT study.yaml (POST /api/study-run-baseline, same endpoint the
  // Baseline tab's Run button uses). This is one of TWO deliberately distinct
  // header actions (reproducible-rerun-spine Task 4 / G2) — the other,
  // "Reproduce" (below), replays a run's RECORDED manifest verbatim instead;
  // never conflate the two under one ambiguous "Rerun" button. Live-only: a
  // published read-only snapshot has no backend to launch against, so both
  // buttons are hidden there (see the snapshot-mode block near the end of
  // this file, mirroring the remote-run-panel hide).
  // Mode-aware dispatch: ONE button, the actual target decided by deployment
  // config, never a second button next to it. Items 18/19 exist specifically
  // to eliminate the "which button do I click" choice, not reintroduce it
  // under a new name. A backend's launch plugin may take the dispatch (below);
  // otherwise the study runs on the existing local-engine path.
  // Backend-specific launch UI: a provider's launch script (window.SmsLaunch),
  // loaded before this file when present. It gets only the small interface below and returns
  // {dispatchBaseline, setRemoteConfigured}; absent, the study page is local-only.
  var _CANCELLED = { status: 0, body: { cancelled: true } };
  var _smsLaunch = null;
  if (window.SmsLaunch && typeof window.SmsLaunch.mount === 'function') {
    // A broken plugin must not take the rest of the study page down with it.
    try {
      _smsLaunch = window.SmsLaunch.mount({
        api: api,
        studyName: studyName,
        confirmModal: _confirmModal,
        alertModal: _alertModal,
        cancelled: _CANCELLED,
        loadStudySims: _loadStudySims,
        actionsHost: document.getElementById('sim-run-actions'),
      }) || null;
    } catch (err) {
      // The plugin is present but broken: fail the dispatch visibly. Never fall back to a local run,
      // which on a pinned deployment would run the study somewhere the operator did not choose.
      if (window.console) console.error('launch plugin mount failed', err);
      _smsLaunch = {
        dispatchBaseline: function () { return Promise.reject(new Error('the launch plugin failed to load: ' + (err && err.message || err))); },
        setRemoteConfigured: function () {},
      };
    }
  }

  // Where this study's runs go: the composite card's run-target chip (composite-card.js _runTargetChipHtml), the
  // same control, the same preflight and the same live updates as on every card, at the head of the launch bar,
  // which a published snapshot hides. Every launch on this page then states that target (_withRunTarget); the
  // server resolves the target itself and refuses a launch whose target changed since the chip was drawn.
  // The switch itself (VivEnv: Local/Cloud, branch-source.js) and the sign-in flow (ComposeSignin) live in the
  // dashboard page this study page is framed in (same origin): the chip here uses THOSE, so a choice made on any chip
  // is the one choice, and the dashboard's viv:envchange re-applies this page's chip too. Opened on its own, the page
  // has neither, and its chip shows where the server sends runs.
  function _shareTheDashboardsSwitch(win) {
    var parentWin;
    try { parentWin = win.parent; if (!parentWin || parentWin === win || !parentWin.VivEnv) return false; }
    catch (e) { return false; }   // a cross-origin frame: nothing to share
    if (!win.VivEnv) win.VivEnv = parentWin.VivEnv;
    if (!win.ComposeSignin && parentWin.ComposeSignin) win.ComposeSignin = parentWin.ComposeSignin;
    parentWin.addEventListener('viv:envchange', function () {
      try { win.dispatchEvent(new Event('viv:envchange')); } catch (e) { /* older browsers */ }
    });
    return true;
  }
  (function _mountRunTargetChip() {
    var host = document.getElementById('sim-run-actions');
    if (!host || _isSnapshot() || typeof window._runTargetChipHtml !== 'function') return;
    _shareTheDashboardsSwitch(window);
    var chip = document.createElement('span');
    chip.id = 'study-run-target';
    chip.innerHTML = window._runTargetChipHtml(host.getAttribute('data-composite') || '');
    host.insertBefore(chip, host.firstChild);
    // "Commit and build" (compose-build.js), the same component as on the composite card, on a line of its own under
    // the chip; its Run remotely button is left to this page's own run bar (data-no-run). Hidden until the readiness
    // check says this workspace can build a commit.
    if (window.ComposeBuild) {
      var build = document.createElement('div');
      build.setAttribute('data-role', 'compose-build');
      build.setAttribute('data-no-run', '1');
      build.id = 'study-compose-build';
      build.style.cssText = 'display:none;flex:1 1 100%;min-width:0';
      host.insertBefore(build, chip.nextSibling);
    }
    if (typeof window._refreshRunTargetBadges === 'function') window._refreshRunTargetBadges();
  })();
  function _withRunTarget(body) {
    var t = typeof window._expectedRunTarget === 'function' ? window._expectedRunTarget() : null;
    if (t) body.run_target = t;
    return body;
  }

  function _dispatchCurrentSpecBaseline() {
    // The launch plugin answers first (it may dispatch remotely); null means
    // "not mine" and the study runs on the local engine as before.
    var remote = _smsLaunch
      ? Promise.resolve().then(function () { return _smsLaunch.dispatchBaseline(); })
      : Promise.resolve(null);
    return remote.then(function(res) {
      if (res) return res;
      // In-page confirm (not window.confirm): embedded/automated browsers that
      // suppress native dialogs silently cancel the run otherwise.
      return _confirmModal("Run this study's CURRENT baseline spec as a new run?").then(function (ok) {
        if (!ok) return _CANCELLED;
        // Run-length control (#1618): a positive integer in the steps field sets
        // the run length; blank/invalid omits it so the backend resolves the
        // study/workspace default (run_study_baseline honors body.steps).
        var body = { study: studyName() };
        var stepsEl = document.getElementById('study-run-steps');
        var sv = stepsEl && (stepsEl.value || '').trim();
        if (sv) {
          var n = parseInt(sv, 10);
          if (isFinite(n) && n > 0) body.steps = n;
        }
        return api('POST', '/api/study-run-baseline', _withRunTarget(body));
      });
    });
  }
  window._dispatchCurrentSpecBaseline = _dispatchCurrentSpecBaseline;

  // item 20b: async, DOM-based replacement for window.confirm() ahead of a
  // real remote dispatch. confirm()/alert()/prompt() are the only
  // web-platform APIs that synchronously freeze the page's JS -- including
  // whatever a browser-automation tool injects to read/screenshot the page --
  // which made the dispatch-confirm dialog impossible to drive through
  // Claude-in-Chrome during the 2026-09-11 CD2 Vignette-1 UI-verification
  // push (three real attempts hung on this exact call). A plain DOM modal
  // keeps item 20a's own safety property (a human must see the resolved
  // target and parameters and explicitly click before real spend
  // happens) without ever blocking the event loop, since it's just elements
  // in the page rather than a browser-chrome dialog.
  function _confirmModal(message) {
    return new Promise(function (resolve) {
      var overlay = document.createElement('div');
      overlay.style.cssText = 'position:fixed;inset:0;z-index:1000;background:rgba(0,0,0,0.35);'
        + 'display:flex;align-items:center;justify-content:center';
      var box = document.createElement('div');
      box.style.cssText = 'background:var(--panel-bg,#fff);border:1px solid var(--border,#e2e8f0);'
        + 'border-radius:6px;box-shadow:0 8px 32px rgba(0,0,0,0.25);padding:16px 20px;'
        + 'max-width:520px;width:90%;font:12px/1.5 system-ui,-apple-system,sans-serif';
      var text = document.createElement('div');
      // textContent, not innerHTML -- message embeds form values the user
      // typed (variant/config_filename/raw extra-params JSON); confirm()
      // never interpreted those as markup and this modal must not either.
      text.style.cssText = 'white-space:pre-wrap;margin-bottom:14px';
      text.textContent = message;
      var actions = document.createElement('div');
      actions.style.cssText = 'display:flex;gap:8px;justify-content:flex-end';
      var cancelBtn = document.createElement('button');
      cancelBtn.type = 'button';
      cancelBtn.className = 'btn-mini';
      cancelBtn.textContent = 'Cancel';
      var okBtn = document.createElement('button');
      okBtn.type = 'button';
      okBtn.className = 'btn-mini';
      okBtn.textContent = 'OK';
      actions.appendChild(cancelBtn);
      actions.appendChild(okBtn);
      box.appendChild(text);
      box.appendChild(actions);
      overlay.appendChild(box);
      function done(result) {
        document.removeEventListener('keydown', onKey);
        overlay.remove();
        resolve(result);
      }
      function onKey(ev) { if (ev.key === 'Escape') done(false); }
      cancelBtn.addEventListener('click', function () { done(false); });
      okBtn.addEventListener('click', function () { done(true); });
      overlay.addEventListener('click', function (ev) { if (ev.target === overlay) done(false); });
      document.addEventListener('keydown', onKey);
      document.body.appendChild(overlay);
      okBtn.focus();
    });
  }

  // item 81: same non-blocking-event-loop rationale as _confirmModal above,
  // for the pure-notice case (window.alert()) -- a single OK button, no
  // Cancel (there's nothing to cancel; acknowledgement is the only action).
  function _alertModal(message) {
    return new Promise(function (resolve) {
      var overlay = document.createElement('div');
      overlay.style.cssText = 'position:fixed;inset:0;z-index:1000;background:rgba(0,0,0,0.35);'
        + 'display:flex;align-items:center;justify-content:center';
      var box = document.createElement('div');
      box.style.cssText = 'background:var(--panel-bg,#fff);border:1px solid var(--border,#e2e8f0);'
        + 'border-radius:6px;box-shadow:0 8px 32px rgba(0,0,0,0.25);padding:16px 20px;'
        + 'max-width:520px;width:90%;font:12px/1.5 system-ui,-apple-system,sans-serif';
      var text = document.createElement('div');
      text.style.cssText = 'white-space:pre-wrap;margin-bottom:14px';
      text.textContent = message;
      var actions = document.createElement('div');
      actions.style.cssText = 'display:flex;justify-content:flex-end';
      var okBtn = document.createElement('button');
      okBtn.type = 'button';
      okBtn.className = 'btn-mini';
      okBtn.textContent = 'OK';
      actions.appendChild(okBtn);
      box.appendChild(text);
      box.appendChild(actions);
      overlay.appendChild(box);
      function done() {
        document.removeEventListener('keydown', onKey);
        overlay.remove();
        resolve();
      }
      function onKey(ev) { if (ev.key === 'Escape' || ev.key === 'Enter') done(); }
      okBtn.addEventListener('click', done);
      overlay.addEventListener('click', function (ev) { if (ev.target === overlay) done(); });
      document.addEventListener('keydown', onKey);
      document.body.appendChild(overlay);
      okBtn.focus();
    });
  }


  // ─── item 6: real dispatch progress, polling not SSE ───────────────────
  // Alex, 2026-08-17: dispatch a sim, get a toast, then total silence -- the
  // only way to know a campaign is alive was querying the compute backend directly.
  // Polls GET /api/remote-run-chain-progress (viva-api PR #257's real
  // per-seed counts) on a session-status.js-style interval -- SSE was
  // considered and rejected: the Stanford ALB already flakes to
  // Target.Timeout on long-lived connections (viva-api/CLAUDE.md Pitfall 4),
  // and a campaign runs minutes-to-hours, so nobody needs sub-second push.
  var CHAIN_PROGRESS_POLL_MS = 8000;
  var _chainProgressTimers = {};   // run id -> the timeout of its next poll (several runs may be pending at once)
  var _chainProgressOwner = null;  // the run the status line under the run bar speaks for (the other pending runs
                                   // only update their Runs-table rows)
  var _lastSimRows = [];           // the rows the Runs table last drew, to find pending Cloud runs after a reload

  // Task 4.1: set to the run_id/simulation_id of a Tests-tab-initiated
  // baseline dispatch (runStudyTests' no_run branch) right after that
  // dispatch resolves, so _pollChainProgress's terminal handler knows to
  // reload the Tests tab once THAT SPECIFIC run finishes -- scoped by id
  // (not a bare boolean) so an unrelated "Run current spec" / "Reproduce"
  // click, or a later unrelated run reaching terminal, never triggers it.
  var _gradeAfterRunId = null;
  // item 81: styled, wall-time-aware replacement for the plain ASCII
  // [████░░░░] text bar above -- Alex's own words watching the old bar live
  // (item 80, 2026-08-22): "doesn't meaningfully show anything." Builds the
  // DOM ONCE and updates segment widths/text on each poll (rather than
  // replacing innerHTML wholesale), so CSS transitions actually animate the
  // fill instead of popping between polls.
  var _chainProgressStart = null;
  var _chainProgressStartRun = null;   // the run `_chainProgressStart` belongs to (the click that launched it)

  // Whether THIS workspace has a remote compute backend
  // configured. A local-only workspace (a bench process-bigraph workspace) has
  // none — so the remote-dispatch affordances (⚙ Dispatch composite + the remote
  // chain-progress poller below) must stay hidden and the UI must not even mention
  // the remote backend. Resolved once from /api/source/remote-health by _gateRemoteDispatch();
  // default false so a local workspace is never coupled to a remote it lacks.
  var _remoteConfigured = false;

  function _chainProgressEl() {
    var el = document.getElementById('study-chain-progress');
    if (!el) {
      var btn = document.getElementById('study-run-current-spec');
      var host = btn && btn.parentNode;
      if (!host) return null;
      el = document.createElement('div');
      el.id = 'study-chain-progress';
      el.style.cssText = 'flex:0 0 100%; min-width:0; margin-top:8px; font:12px/1.5 system-ui,-apple-system,sans-serif';
      el.innerHTML =
        '<div class="chain-progress-track" style="position:relative;max-width:640px;height:8px;border-radius:4px;'
          + 'overflow:hidden;background:var(--surface-2,#eef0f3);border:1px solid var(--border,#e2e6eb)">'
          + '<div class="chain-progress-seg-done" style="position:absolute;left:0;top:0;bottom:0;width:0%;'
            + 'background:linear-gradient(90deg,var(--accent,#3a8),var(--accent2,#7c3aed));'
            + 'transition:width 0.6s ease"></div>'
          + '<div class="chain-progress-seg-fail" style="position:absolute;top:0;bottom:0;width:0%;'
            + 'background:#dc2626;transition:width 0.6s ease,left 0.6s ease"></div>'
          + '<div class="chain-progress-seg-live" style="position:absolute;top:0;bottom:0;width:0%;'
            + 'background:var(--accent,#3a8);opacity:0.35;transition:width 0.6s ease,left 0.6s ease;'
            + 'animation:chain-progress-pulse 1.6s ease-in-out infinite"></div>'
        + '</div>'
        + '<div class="chain-progress-label" style="margin-top:4px;color:var(--muted,#8a8fa3)"></div>';
      if (!document.getElementById('chain-progress-pulse-kf')) {
        var kf = document.createElement('style');
        kf.id = 'chain-progress-pulse-kf';
        kf.textContent = '@keyframes chain-progress-pulse {'
          + '0%,100%{opacity:0.25} 50%{opacity:0.55}}'
          + '@keyframes cloud-run-step-pulse {0%,100%{box-shadow:0 0 0 0 rgba(37,99,235,0.45)} 50%{box-shadow:0 0 0 4px rgba(37,99,235,0)}}'
          + '.cloud-run-step-live{animation:cloud-run-step-pulse 1.8s ease-in-out infinite}';
        document.head.appendChild(kf);
      }
      host.insertBefore(el, btn.nextSibling);
    }
    return el;
  }

  // item 53: "Stop campaign" — mirrors configure-run.js's local-engine
  // _stopRun (disable, "Stopping…", let the next poll tick reflect the
  // terminal state; no optimistic UI beyond that). Calls the proxy added for
  // this item, /api/remote-run-cancel -> SmsApiClient.cancel_simulation ->
  // viva-api's real DELETE /api/v1/simulations/{id}/cancel, which walks every
  // seed's own dependsOn chain for a chain-dispatch row (see that handler's
  // own docstring / backlog item 53's file for the full design — this button
  // has zero cancel logic of its own, purely a proxy + confirm).
  function _stopCampaign(runId, btn) {
    var e = escapeHtmlForTests;
    if (!window.confirm('Stop campaign ' + runId + '? This cancels every seed still in flight.')) return;
    btn.disabled = true; btn.textContent = 'Stopping…';
    // study: the server finds the run's own record in this study's runs DB (docs/backend-adapters.md step 1c)
    api('POST', '/api/remote-run-cancel', { simulation_id: runId, study: studyName() })
      .then(function (res) {
        if (res.status !== 200) {
          btn.disabled = false; btn.textContent = '■ Stop campaign';
          var el = _chainProgressEl();
          if (el) el.innerHTML += ' <span class="inv-run-err">stop failed: ' +
            e((res.body && (res.body.error || res.body.reason)) || res.status) + '</span>';
          return;
        }
        // Success: leave the button disabled/"Stopping…" — the next
        // _pollChainProgress tick (still scheduled) will see the now-terminal
        // status and re-render without the button at all.
      })
      .catch(function (err) {
        btn.disabled = false; btn.textContent = '■ Stop campaign';
        var el = _chainProgressEl();
        if (el) el.innerHTML += ' <span class="inv-run-err">' + e(String(err)) + '</span>';
      });
  }

  function _fmtElapsed(ms) {
    var s = Math.round(ms / 1000);
    var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return h > 0 ? (h + 'h ' + m + 'm') : (m > 0 ? (m + 'm ' + sec + 's') : (sec + 's'));
  }

  // A Cloud (compose-api) run: one job, no seeds. Its bar counts generations from the run's own events and says so
  // when it is only an estimate (static/cloud-run-progress.js); the finished line offers Land results.
  // The status line under the run bar goes once the run's results are landed (the table then shows the landed run).
  window._clearCloudRunLine = function () {
    var el = document.getElementById('study-chain-progress');
    if (el) el.style.display = 'none';
    _stopCloudTick();
    _chainProgressOwner = null;
  };

  function _isCloudRunBody(d) {
    return !!(window.CloudRunProgress && d && d.backend === 'compose-api' && d.seeds_total == null &&
              ['queued', 'running', 'done', 'failed'].indexOf(d.phase) >= 0);
  }

  // When a Cloud run was sent, in this browser's clock: from this page's own click, else from the placeholder row's
  // started_at (written by the server when it dispatched; the same machine's clock when the workbench runs locally).
  function _waitingSince(runId) {
    if (_chainProgressStartRun === runId && _chainProgressStart) return _chainProgressStart;   // this run's own click
    var id = 'remote-pending-' + runId;
    for (var i = 0; i < _lastSimRows.length; i++) {
      var r = _lastSimRows[i];
      if (r && r.run_id === id && typeof r.started_at === 'number') return r.started_at * 1000;
    }
    return null;
  }

  var _cloudTick = null;   // stops the once-a-second timer that keeps a running Cloud run's elapsed time moving between polls

  function _stopCloudTick() {
    if (_cloudTick) { _cloudTick(); _cloudTick = null; }
  }

  var _STEP_STYLE = {
    done: 'background:#dcfce7;color:#166534;border-color:#86efac',
    'current-done': 'background:#16a34a;color:#fff;border-color:#16a34a',
    current: 'background:#dbeafe;color:#1e40af;border-color:#2563eb;font-weight:600',
    failed: 'background:#fee2e2;color:#991b1b;border-color:#f87171;font-weight:600',
    todo: 'background:#f3f4f6;color:#6b7280;border-color:#e5e7eb'
  };

  function _stepsHtml(steps) {
    var e = escapeHtmlForTests;
    return steps.map(function (st) {
      var mark = st.state === 'done' || st.state === 'current-done' ? '✓ ' : st.state === 'current' ? '● ' : st.state === 'failed' ? '✕ ' : '';
      var dot = st.state === 'current' ? ' class="cloud-run-step-live"' : '';
      return '<span' + dot + ' style="display:inline-block;padding:3px 10px;border:1px solid;border-radius:12px;font-size:12px;white-space:nowrap;'
        + (_STEP_STYLE[st.state] || _STEP_STYLE.todo) + '">' + mark + e(st.text) + '</span>';
    }).join('<span style="color:#9ca3af;margin:0 4px">›</span>');
  }

  // A Cloud run: labelled steps (one per generation, saving, finished), the elapsed time ticking every second, and a
  // count of the updates the run has sent. No bar: a percentage cannot be known from what compose-api reports.
  function _renderCloudRun(d, runId) {
    var el = _chainProgressEl();
    if (!el) return;
    var CRP = window.CloudRunProgress, e = escapeHtmlForTests;
    var track = el.querySelector('.chain-progress-track');
    var label = el.querySelector('.chain-progress-label');
    var m = CRP.model(d);
    el.style.display = '';
    track.style.display = 'none';
    var stepsEl = el.querySelector('.cloud-run-steps');
    if (!stepsEl) {
      stepsEl = document.createElement('div');
      stepsEl.className = 'cloud-run-steps';
      stepsEl.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;gap:2px;margin-top:2px';
      el.insertBefore(stepsEl, label);
    }
    stepsEl.style.display = '';
    stepsEl.innerHTML = _stepsHtml(m.steps);
    var actions = '';
    if (m.finished) {
      actions = ' <button type="button" class="btn-mini study-land-run-btn">⬇ Land results</button>';
    } else if (!m.failed && !d.terminal) {
      actions = ' <button type="button" class="btn-mini study-stop-campaign-btn">■ Stop</button>';
    }
    _stopCloudTick();
    var waitStart = m.waiting ? _waitingSince(runId) : null;
    if (waitStart != null) {
      // accepted by compose-api, no event from the job yet: the time since the click is the one thing that moves
      label.innerHTML = e(m.label) + ' · waiting <b class="cloud-run-elapsed"></b>' + actions;
      _cloudTick = CRP.tickElapsed(label.querySelector('.cloud-run-elapsed'), Math.max(0, (Date.now() - waitStart) / 1000));
    } else if (m.elapsedS != null) {
      label.innerHTML = e(m.statusText) + ' · elapsed <b class="cloud-run-elapsed"></b>'
        + (m.updates ? ' · ' + m.updates + ' update' + (m.updates === 1 ? '' : 's') + ' received from the run' : '') + actions;
      _cloudTick = CRP.tickElapsed(label.querySelector('.cloud-run-elapsed'), m.elapsedS);
    } else {
      label.innerHTML = e(m.label) + actions;
    }
    var sb = el.querySelector('.study-stop-campaign-btn');
    if (sb) sb.onclick = function () { _stopCampaign(d.simulation_id || runId, sb); };
    var lb = el.querySelector('.study-land-run-btn');
    if (lb) lb.onclick = function () {
      if (typeof window._landVivaRun === 'function') window._landVivaRun(studyName() || '', runId, lb);
    };
  }

  // Keep a pending Cloud run's Runs-table row in step with the run: the row is a placeholder the server cannot
  // refresh without a network call per listing, so the page's poll sets its chip.
  function _followRunInTable(d) {
    if (!_isCloudRunBody(d) || !window.SimTable) return;
    window.CloudRunProgress.patchRow(document, d.run_id || d.simulation_id, window.CloudRunProgress.model(d),
                                     window.SimTable.statusMeta);
  }

  // After the table is (re)drawn: every pending Cloud run it shows gets polled, so a reload (or another tab's run)
  // still says what each run is doing, not "running" for ever.
  function _resumePendingPolls(rows) {
    _lastSimRows = rows || [];
    if (!_remoteConfigured || !window.CloudRunProgress) return;
    window.CloudRunProgress.pendingRunIds(_lastSimRows).forEach(function (id) {
      if (_chainProgressPolling[id]) return;
      var last = _chainProgressLast[id];
      if (last && last.terminal && !(last.detail && last.detail.settled === false)) _followRunInTable(last);  // known: no call
      else _pollChainProgress(id);
    });
  }
  var _chainProgressPolling = {};
  var _chainProgressLast = {};     // run id -> its last progress body: a redrawn table re-takes its chips from these
  var _chainUnsettled = {};        // run id -> polls spent waiting for a finished run's last events
  var CHAIN_UNSETTLED_POLLS = 6;

  function _renderChainProgress(d) {
    var el = _chainProgressEl();
    if (!el) return;
    _stopCloudTick();
    var stepsEl = el.querySelector('.cloud-run-steps');
    if (stepsEl) stepsEl.style.display = 'none';
    var track = el.querySelector('.chain-progress-track');
    var label = el.querySelector('.chain-progress-label');
    if (!d || d.phase === 'not_a_campaign' || d.phase === 'not_found') {
      el.style.display = 'none';
      return;
    }
    el.style.display = '';
    if (d.phase === 'unreachable') {
      track.style.display = 'none';
      label.textContent = '⚠ progress unavailable (remote backend unreachable)';
      return;
    }
    if (d.phase === 'other-backend' || d.phase === 'not-offered') {
      // Refused: the run belongs to another backend than this workbench's (step 1c). Terminal; no Stop button.
      track.style.display = 'none';
      label.textContent = '⚠ ' + (d.error || 'this run belongs to another backend');
      return;
    }
    var e = escapeHtmlForTests;
    var total = d.seeds_total, done = d.seeds_succeeded, failed = d.seeds_failed,
        inProgress = d.seeds_in_progress;
    // item 53's "Stop campaign" button, re-expressed against item 81's
    // segmented DOM bar: the label switches to innerHTML so the escaped
    // status text can carry the (static) button; wiring stays below.
    var stopBtnHtml = d.terminal ? '' :
      ' <button type="button" class="btn-mini study-stop-campaign-btn">■ Stop campaign</button>';
    if (total == null) {
      track.style.display = 'none';
      label.innerHTML = 'run ' + e(String(d.simulation_id)) + ': ' + e(String(d.phase)) + stopBtnHtml;
    } else {
      track.style.display = '';
      var donePct = total > 0 ? (done / total) * 100 : 0;
      var failPct = total > 0 ? (failed / total) * 100 : 0;
      var livePct = total > 0 ? (inProgress / total) * 100 : 0;
      var doneSeg = el.querySelector('.chain-progress-seg-done');
      var failSeg = el.querySelector('.chain-progress-seg-fail');
      var liveSeg = el.querySelector('.chain-progress-seg-live');
      doneSeg.style.width = donePct + '%';
      failSeg.style.left = donePct + '%';
      failSeg.style.width = failPct + '%';
      liveSeg.style.left = (donePct + failPct) + '%';
      liveSeg.style.width = d.terminal ? '0%' : livePct + '%';
      liveSeg.style.animationPlayState = d.terminal ? 'paused' : 'running';
      var pct = Math.round(donePct);
      var failedTxt = failed ? (', ' + failed + ' failed') : '';
      var elapsedTxt = _chainProgressStart ? (' · ' + _fmtElapsed(Date.now() - _chainProgressStart)) : '';
      label.innerHTML = e(pct + '%  ' + done + '/' + total + ' seeds' + failedTxt +
        (d.terminal ? ' — done' : ' — ' + inProgress + ' in progress') + elapsedTxt) + stopBtnHtml;
    }
    var sb = el.querySelector('.study-stop-campaign-btn');
    if (sb) sb.onclick = function () { _stopCampaign(d.simulation_id, sb); };
  }

  function _pollChainProgress(runId) {
    // Local-only workspace: there is no remote backend to report chain progress,
    // so never poll /api/remote-run-chain-progress (it would surface a spurious
    // "remote backend unreachable"). Local runs track progress via the Runs tab refresh.
    if (!_remoteConfigured) return;
    if (_chainProgressTimers[runId]) { clearTimeout(_chainProgressTimers[runId]); delete _chainProgressTimers[runId]; }
    _chainProgressPolling[runId] = true;
    var again = function () {
      _chainProgressTimers[runId] = setTimeout(function () { _pollChainProgress(runId); }, CHAIN_PROGRESS_POLL_MS);
    };
    // Opaque run ids: every run is asked for by run_id, whatever its form (an SMS integer, a
    // /viva/v1 or compose-api string). The server reads run_id and simulation_id alike and the
    // run's record picks the backend -- the id's form decides nothing here.
    api('GET', '/api/remote-run-chain-progress?run_id=' + encodeURIComponent(runId) +
        '&study=' + encodeURIComponent(studyName() || ''))
      .then(function (res) {
        var d = res.body || {};
        // The status line speaks for the run this page launched, else for the first run seen still going or finished
        // and waiting to be landed (a reload must still offer Land results). Never for an old failed placeholder.
        if (_chainProgressOwner == null && _isCloudRunBody(d) && (!d.terminal || d.phase === 'done')) _chainProgressOwner = runId;
        if (_chainProgressOwner === runId) {
          if (_isCloudRunBody(d)) _renderCloudRun(d, runId); else _renderChainProgress(d);
        }
        _chainProgressLast[runId] = d;
        _followRunInTable(d);
        var live = !d.terminal && d.phase !== 'not_a_campaign' && d.phase !== 'not_found';
        // A finished run whose last events have not been ingested yet (detail.settled === false) is asked again a few
        // times, so its generation count and elapsed are not frozen from a half-written record.
        var unsettled = d.terminal && d.detail && d.detail.settled === false &&
                        (_chainUnsettled[runId] = (_chainUnsettled[runId] || 0) + 1) <= CHAIN_UNSETTLED_POLLS;
        if (live || unsettled) {
          again();
          return;
        }
        delete _chainProgressPolling[runId];
        if (_chainProgressOwner === runId) _chainProgressOwner = null;
        // Polling has stopped (real completion, or nothing trackable e.g. a
        // local-engine run with no AWS chain). Only a genuine terminal
        // completion (d.terminal) of THIS SAME run (matched by id) warrants
        // reloading the Tests tab -- a 'not_a_campaign'/'not_found' phase
        // can fire immediately for a local dispatch, long before that run
        // actually finishes, so it must clear the flag without triggering a
        // premature reload; and a terminal event for some OTHER run (e.g. a
        // plain "Run current spec" click while a graded run is still in
        // flight, or vice versa) must never trigger this run's reload.
        if (_gradeAfterRunId != null && String(_gradeAfterRunId) === String(runId)) {
          _gradeAfterRunId = null;
          if (d.terminal && d.phase !== 'other-backend' && d.phase !== 'not-offered') _reloadStudyAndTests();
        }
      })
      .catch(function () {
        // Transient network hiccup -- keep polling, don't give up on one miss. The elapsed clock stops: it would
        // otherwise tick on as if the run were heard from.
        if (_chainProgressOwner === runId) _stopCloudTick();
        again();
      });
  }

  bindAll('#study-run-current-spec', function(btn) {
    var clickedAt = Date.now();
    var orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = '… running';
    _dispatchCurrentSpecBaseline()
      .then(function(res) {
        btn.disabled = false;
        btn.textContent = orig;
        if (res.body && res.body.cancelled) return;
        if (res.status === 200 || res.status === 202) {
          var runId = res.body && (res.body.run_id || res.body.simulation_id);
          var msg = 'Run launched' + (runId ? ' — new run ' + runId : '');
          if (typeof _showToast === 'function') _showToast(msg); else alert(msg);
          if (typeof _loadStudySims === 'function') _loadStudySims(true);
          if (runId) { _chainProgressStart = clickedAt; _chainProgressStartRun = String(runId); if (_remoteConfigured) _chainProgressOwner = runId; _pollChainProgress(runId); }
        } else {
          alert('Run failed: ' + (res.body && res.body.error || res.status));
        }
      })
      .catch(function(err) {
        btn.disabled = false;
        btn.textContent = orig;
        alert('Run failed: network error — ' + err);
      });
  });

  // Gate the remote-dispatch affordances on whether this workspace actually has a
  // remote compute backend configured. A local-only workspace has none, so the
  // remote progress poller (and any launch UI a plugin adds) must not appear.
  // Default-off; enabled only once /api/source/remote-health confirms
  // `configured:true`. In a published snapshot nothing is fetched → stays off,
  // matching the snapshot-mode run-button hide.
  (function _gateRemoteDispatch() {
    if (typeof _isSnapshot === 'function' && _isSnapshot()) return;
    api('GET', '/api/source/remote-health')
      .then(function (r) {
        _remoteConfigured = !!(r && r.status === 200 && r.body && r.body.configured);
        if (_remoteConfigured && _smsLaunch) _smsLaunch.setRemoteConfigured(true);
        if (_remoteConfigured) _resumePendingPolls(_lastSimRows);
      })
      .catch(function () { _remoteConfigured = false; });
  })();

  // "Reproduce" — replay this study's MOST RECENT run's recorded manifest
  // verbatim (POST /api/study-reproduce) rather than re-deriving from the
  // current study.yaml: a spec edit made after that run never changes what
  // this launches (reproducible-rerun-spine Task 4 / G2). Resolves the
  // latest run_id from /api/simulations?study=<slug> (already the source the
  // Simulations tab's table reads, newest-first) rather than requiring the
  // user to pick one — the per-row ↻ Rerun button (Simulations tab) already
  // covers reproducing an ARBITRARY older run.
  bindAll('#study-reproduce', function(btn) {
    var slug = studyName();
    var orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = '… reproducing';
    var _dsR = window.DataSource;
    var _srUrl = (_dsR && _dsR.simulationsUrl) ? _dsR.apiUrl(_dsR.simulationsUrl(slug))
      : '/api/simulations?study=' + encodeURIComponent(slug);
    fetch(_srUrl)
      .then(function(r) { return r.json(); })
      .then(function(d) {
        var sims = (_dsR && _dsR.simulationsFilter) ? _dsR.simulationsFilter((d && d.simulations) || [], slug) : ((d && d.simulations) || []);
        var latest = sims.length ? (sims[0].run_id || '') : '';
        if (!latest) throw new Error('no runs recorded yet for this study');
        return api('POST', '/api/study-reproduce', { study: slug, run_id: latest });
      })
      .then(function(res) {
        btn.disabled = false;
        btn.textContent = orig;
        if (res.status === 200) {
          var msg = 'Reproduce launched' + (res.body && res.body.run_id ? ' — new run ' + res.body.run_id : '');
          if (typeof _showToast === 'function') _showToast(msg); else alert(msg);
          if (typeof _loadStudySims === 'function') _loadStudySims(true);
        } else {
          alert('Reproduce failed: ' + (res.body && res.body.error || res.status));
        }
      })
      .catch(function(err) {
        btn.disabled = false;
        btn.textContent = orig;
        alert('Reproduce failed: ' + (err && err.message ? err.message : err));
      });
  });

  // Gate "↻ Reproduce" on whether the latest run is actually replayable. It
  // replays a run's recorded manifest via /api/study-reproduce → cli_runs.find_run,
  // which only scans study runs.db + the workspace composite-runs.db. A study whose
  // runs come from the canonical runner (store_path under canonical-runs/, db_path
  // null — the norm for a bench workspace like this one) is NOT in those DBs, so
  // reproduce 404s "run not found". Rather than offer a button that always errors,
  // hide it unless the latest run is reproducible (db_path set, e.g. dashboard-
  // managed runs in v2ecoli). "Run current spec" (re-derive + launch) stays as the
  // reliable action. Default-hidden; revealed only once a replayable run is seen.
  (function _gateReproduce() {
    var rbtn = document.getElementById('study-reproduce');
    if (!rbtn) return;
    rbtn.style.display = 'none';
    if (typeof _isSnapshot === 'function' && _isSnapshot()) return;
    var slug = studyName();
    var _ds = window.DataSource;
    var url = (_ds && _ds.simulationsUrl) ? _ds.apiUrl(_ds.simulationsUrl(slug))
      : '/api/simulations?study=' + encodeURIComponent(slug);
    fetch(url)
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var sims = (_ds && _ds.simulationsFilter) ? _ds.simulationsFilter((d && d.simulations) || [], slug) : ((d && d.simulations) || []);
        var latest = sims.length ? sims[0] : null;
        // Replayable iff find_run can locate it: a study/composite runs.db row
        // (db_path set), not a canonical-runs-only output.
        if (latest && latest.run_id && latest.db_path) rbtn.style.display = '';
      })
      .catch(function () { /* leave hidden — err on the side of not offering a broken action */ });
  })();

  // Narrative navigation: "Next study →" follows this investigation's leads-to
  // chain. Works in BOTH contexts: embedded in the investigation graph view (it
  // delegates to the parent so the graph highlight + embedded tab stay in sync),
  // AND standalone (opened from the Studies sidebar) — where it computes "next"
  // from the investigation itself and navigates directly. Hidden only on a
  // genuinely terminal study or outside any investigation.
  // Study navigator: ← prev / next → along the investigation chain, plus a
  // "⇄ Studies" jump menu to ANY study (grouped: this study's parents it builds
  // on, what it leads to, and all). Prev/next prefer the typed DAG edges
  // (parent_studies) and fall back to declared order. Works standalone (full
  // page nav) and embedded in the graph view (opens a tab in the parent).
  (function _wireStudyNav() {
    var nav = document.getElementById('study-nav');
    if (!nav) return;
    // Hide the in-header navigator ONLY in the INLINE investigation porthole
    // (#ws-study-frame), where the graph bar owns study navigation (its own
    // ←/⇄/→ drives this iframe). In the dock Study window (#viv-study-frame) and
    // on the standalone page there is no graph bar, so SHOW it. In the dock window
    // with the titlebar up, CSS (.dock-embedded.dock-titlebar-up #study-nav) hides
    // this copy so the promoted titlebar prev/next is the one shown — no double nav.
    var _frameId = '';
    try { if (window.frameElement) _frameId = window.frameElement.id || ''; } catch (e) { _frameId = ''; }
    if (_frameId === 'ws-study-frame') { nav.style.display = 'none'; return; }
    var prevBtn = document.getElementById('study-prev');
    var nextBtn = document.getElementById('study-next');
    var jumpBtn = document.getElementById('study-jump-btn');
    var jumpMenu = document.getElementById('study-jump-menu');
    var current = studyName();
    var base = (window.__BASE_PATH__ || '');

    function _go(slug) {
      if (!slug) return;
      try {
        var p = window.parent;
        if (p && p !== window && typeof p._openStudyEmbeddedNewTab === 'function') {
          p._openStudyEmbeddedNewTab(slug); return;
        }
      } catch (e) { /* fall through to standalone */ }
      window.location = base + '/studies/' + encodeURIComponent(slug);
    }

    var inv = nav.getAttribute('data-investigation') || (window._study && window._study.investigation);
    if (!inv) { nav.style.display = 'none'; return; }

    fetch(base + '/api/investigation/' + encodeURIComponent(inv))
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) { nav.style.display = 'none'; return; }
        var studies = d.studies || d.members || [];
        var nameOf = function (s) { return (typeof s === 'string') ? s : (s && (s.name || s.slug || s.study)); };
        var titleOf = function (s) { return (s && typeof s === 'object' && s.title) ? s.title : nameOf(s); };
        var order = studies.map(nameOf).filter(Boolean);
        if (!order.length) { nav.style.display = 'none'; return; }
        var byName = {}; studies.forEach(function (s) { var n = nameOf(s); if (n) byName[n] = s; });
        var parentsOf = function (n) {
          var s = byName[n]; var ps = (s && s.parent_studies) || [];
          return ps.map(function (pk) { return (pk && typeof pk === 'object') ? (pk.study || pk.name || pk.slug) : pk; }).filter(Boolean);
        };
        var curParents = parentsOf(current).filter(function (n) { return byName[n]; });
        var curChildren = order.filter(function (n) { return parentsOf(n).indexOf(current) >= 0; });
        var idx = order.indexOf(current);
        var prev = (idx > 0) ? order[idx - 1] : (curParents[0] || null);
        var next = curChildren[0] || ((idx >= 0 && idx < order.length - 1) ? order[idx + 1] : null);

        nav.style.display = 'inline-flex';
        if (prev) { prevBtn.disabled = false; prevBtn.title = 'Previous: ' + prev; prevBtn.onclick = function () { _go(prev); }; }
        else { prevBtn.disabled = true; prevBtn.title = 'No previous study'; }
        if (next) { nextBtn.disabled = false; nextBtn.title = 'Next: ' + next; nextBtn.onclick = function () { _go(next); }; }
        else { nextBtn.disabled = true; nextBtn.title = 'No next study'; }

        function _item(n) {
          return '<button type="button" class="study-jump-item' + (n === current ? ' current' : '')
            + '" data-slug="' + _esc(n) + '">' + _esc(titleOf(byName[n]) || n) + '</button>';
        }
        var html = '';
        if (curParents.length) html += '<div class="study-jump-group">Builds on</div>' + curParents.map(_item).join('');
        if (curChildren.length) html += '<div class="study-jump-group">Leads to</div>' + curChildren.map(_item).join('');
        html += '<div class="study-jump-group">All studies</div>' + order.map(_item).join('');
        jumpMenu.innerHTML = html;
        jumpMenu.querySelectorAll('.study-jump-item').forEach(function (b) {
          b.addEventListener('click', function () {
            var slug = b.getAttribute('data-slug');
            jumpMenu.style.display = 'none'; jumpBtn.setAttribute('aria-expanded', 'false');
            if (slug && slug !== current) _go(slug);
          });
        });
        jumpBtn.onclick = function (ev) {
          ev.stopPropagation();
          var open = jumpMenu.style.display !== 'none' && jumpMenu.style.display !== '';
          jumpMenu.style.display = open ? 'none' : 'block';
          jumpBtn.setAttribute('aria-expanded', open ? 'false' : 'true');
        };
        document.addEventListener('click', function (e) {
          if (!e.target.closest || !e.target.closest('.study-jump-wrap')) {
            jumpMenu.style.display = 'none'; jumpBtn.setAttribute('aria-expanded', 'false');
          }
        }, true);
      })
      .catch(function () { nav.style.display = 'none'; });
  })();

  // Export menu (Phase 4): the "⬇ Export ▾" button in the Overview panel's
  // section toolbar opens a small dropdown (Download figures / Download
  // notebook). The menu items keep the original handlers (wired inline in the
  // template via _vivStudyFiguresFromCard / _vivStudyNotebookFromCard); this
  // only toggles the dropdown open/closed with the same outside-click pattern
  // the study navigator's jump menu uses.
  (function _wireStudyExportMenu() {
    var btn = document.getElementById('study-export-btn');
    var menu = document.getElementById('study-export-menu');
    if (!btn || !menu) return;
    // Pop the menu OUT of the horizontally-scrolling .study-tabs bar. That nav
    // is overflow-x:auto, which CLIPS an absolutely-positioned dropdown — so the
    // menu opened INSIDE the bar and had to be scrolled to. Fixed positioning,
    // right-aligned under the button, escapes the clip and overlays the page,
    // matching the investigation-level ↓ Export dropdown.
    function _place() {
      var r = btn.getBoundingClientRect();
      menu.style.position = 'fixed';
      // When the in-page Shortcuts button is hidden (single-panel dock: the actions
      // live UP in the dock title bar, and the parent proxies this button's click),
      // its rect collapses to 0 — fall back to the top-right of the study viewport.
      if (r.width === 0 && r.height === 0) {
        menu.style.top = '8px';
        menu.style.left = 'auto';
        menu.style.right = '12px';
        return;
      }
      menu.style.top = (r.bottom + 4) + 'px';
      menu.style.left = 'auto';
      menu.style.right = Math.max(8, window.innerWidth - r.right) + 'px';
    }
    btn.addEventListener('click', function (ev) {
      ev.stopPropagation();
      var open = menu.style.display !== 'none' && menu.style.display !== '';
      if (open) {
        menu.style.display = 'none';
        btn.setAttribute('aria-expanded', 'false');
      } else {
        menu.style.display = 'block';
        _place();
        btn.setAttribute('aria-expanded', 'true');
      }
    });
    // Keep it anchored while open (the fixed menu would otherwise drift from the
    // button on scroll/resize); cheap and only runs while the menu is open.
    ['scroll', 'resize'].forEach(function (evt) {
      window.addEventListener(evt, function () {
        if (menu.style.display === 'block') _place();
      }, true);
    });
    // Close after choosing an item (the item's own onclick runs the download).
    menu.querySelectorAll('[role="menuitem"]').forEach(function (it) {
      it.addEventListener('click', function () {
        menu.style.display = 'none'; btn.setAttribute('aria-expanded', 'false');
      });
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest || !e.target.closest('.study-export-wrap')) {
        menu.style.display = 'none'; btn.setAttribute('aria-expanded', 'false');
      }
    }, true);
  })();

  // btn-delete has class "btn-delete danger" — selector ".btn-delete" still matches.
  // Deletes THIS study via /api/study-delete. Previously this reused
  // /api/investigation-delete and relied on that route resolving studies/
  // first; investigation-delete is now investigations-only (issue #1618,
  // bug 11), so the study page uses the dedicated study-delete route.
  bindAll('.btn-delete', function(btn) {
    // Guard: only the header delete button has data-study; variant/run deletes
    // use different class names so this handler won't fire for those.
    if (!btn.dataset.study) return;
    if (!confirm('Delete this study and all its runs?')) return;
    api('POST', '/api/study-delete', {name: studyName()})
      .then(function() { window.location = (window.__BASE_PATH__ || '') + '/studies'; });
  });

  // --- Baseline ---
  // Repoint a baseline entry's composite ref IN PLACE, preserving its name
  // (issue #1618, blocker A). The old flow added a <name>-<timestamp> entry
  // then removed the original — a dance forced only by the lack of a single
  // "replace" route, which left every repointed study with a suffixed baseline
  // name in the UI. study-baseline-set updates the entry under the same name.
  // Params reset to {} — a fresh composite ref starts from its own defaults,
  // matching what "+ Study" itself does.
  bindAll('.baseline-composite-set', function(btn) {
    var name = btn.dataset.baselineName;
    var input = document.querySelector('.baseline-composite-input[data-baseline-name="' + name + '"]');
    var status = document.querySelector('.baseline-composite-status[data-baseline-name="' + name + '"]');
    var composite = input ? input.value.trim() : '';
    if (!composite) { if (status) status.textContent = 'Enter a composite ref first.'; return; }
    if (status) status.textContent = 'Setting…';
    api('POST', '/api/study-baseline-set', {study: studyName(), name: name, composite: composite, params: {}})
      .then(function (r) {
        if (r.status === 200) location.reload();
        else if (status) status.textContent = 'Error: ' + (r.body && r.body.error || r.status);
      })
      .catch(function (err) {
        if (status) status.textContent = 'Error: ' + (err.body && err.body.error || err.status);
      });
  });

  // --- Variants & findings (issue #1618, blocker B) ---
  bindAll('.study-variant-del', function(btn) {
    var variant = btn.dataset.variant;
    if (!confirm('Delete variant “' + variant + '”?')) return;
    api('POST', '/api/study-variant-delete', {study: studyName(), variant: variant})
      .then(function (r) {
        if (r.status === 200) location.reload();
        else alert('Error: ' + (r.body && r.body.error || r.status));
      });
  });
  bindAll('.study-variant-run', function(btn) {
    var variant = btn.dataset.variant;
    btn.disabled = true;
    var prev = btn.textContent;
    btn.textContent = 'Running…';
    api('POST', '/api/study-run-variant', _withRunTarget({study: studyName(), variant: variant}))
      .then(function (r) {
        if (r.status === 200) { location.reload(); return; }
        if (r.status === 202) {
          // Sent to the remote backend: it is tracked (and landed) from the Runs table, as a baseline's is.
          btn.disabled = false; btn.textContent = prev;
          var id = r.body && (r.body.run_id || r.body.simulation_id);
          var warn = r.body && [r.body.warning, r.body.manifest_warning].filter(Boolean).join(' ');
          var msg = 'Variant sent to the remote backend' + (id ? ' — run ' + id : '') + (warn ? '. ' + warn : '');
          if (typeof _showToast === 'function') _showToast(msg);
          if (typeof _loadStudySims === 'function') _loadStudySims(true);
          return;
        }
        btn.disabled = false; btn.textContent = prev;
        alert('Error: ' + (r.body && r.body.error || r.status));
      })
      .catch(function (err) {
        btn.disabled = false; btn.textContent = prev;
        alert('Error: ' + (err.body && err.body.error || err.status));
      });
  });
  bindAll('.study-finding-del', function(btn) {
    var id = btn.dataset.id;
    if (!confirm('Delete this finding?')) return;
    api('POST', '/api/study-finding-delete', {study: studyName(), id: id})
      .then(function (r) {
        if (r.status === 200) location.reload();
        else alert('Error: ' + (r.body && r.body.error || r.status));
      });
  });
  bindAll('.study-intervention-del', function(btn) {
    var name = btn.dataset.name;
    if (!confirm('Delete intervention “' + name + '”?')) return;
    api('POST', '/api/study-intervention-delete', {study: studyName(), name: name})
      .then(function (r) {
        if (r.status === 200) location.reload();
        else alert('Error: ' + (r.body && r.body.error || r.status));
      });
  });
  bindAll('.study-behavior-test-del', function(btn) {
    var name = btn.dataset.name;
    if (!confirm('Delete behavior test “' + name + '”? (its grading, if any, is removed too)')) return;
    api('POST', '/api/study-behavior-test-delete', {study: studyName(), name: name})
      .then(function (r) {
        if (r.status === 200) location.reload();
        else alert('Error: ' + (r.body && r.body.error || r.status));
      });
  });

  // --- Runs ---
  bindAll('.btn-view-run', function(btn) {
    // Per-run viewer: open the study-level Visualizations tab (#visualize-section).
    _gotoStudyTab('visualize', 'visualize-section');
  });

  // study-run-delete → _post_investigation_run_delete
  bindAll('.btn-delete-run', function(btn) {
    var runId = btn.dataset.runId;
    if (!confirm('Delete this run?')) return;
    api('POST', '/api/study-run-delete', {
      study: studyName(), run_id: runId,
    }).then(function() { location.reload(); });
  });

  // --- Viz ---


  // ----- Tests tab -----

  // Verdict -> pill colour (matches the behavioral pill palette).
  var _RC_PILL = {
    within_tol: ['#16a34a', '#fff', 'within tol'],
    drift:      ['#d97706', '#fff', 'drift'],
    mismatch:   ['#dc2626', '#fff', 'mismatch'],
    ungraded:   ['#64748b', '#fff', 'ungraded']
  };

  // Fill each `kind: report_card` test's mount with the embedded card + verdict.
  // Tests tab: report_card-kind rows no longer re-mount the full card (that lives
  // on the Report Cards tab). We only recolour each row's verdict pill from the
  // card's verdict, so the Tests row shows PASS/FAIL at a glance + links across.
  function _fillReportCardModules(spec) {
    var urls = (spec && spec.report_card_urls) || {};
    var pills = document.querySelectorAll('.report-card-verdict[data-card]');
    Array.prototype.forEach.call(pills, function(pill) {
      if (pill.dataset.filled) return;           // idempotent
      var card = pill.getAttribute('data-card');
      var rc = urls[card];
      if (!rc || !rc.url) {
        pill.title = 'report card ' + String(card) + ' not generated yet — run the comparison';
        pill.dataset.filled = '1';
        return;
      }
      var v = (rc.verdict || 'ungraded');
      var p = _RC_PILL[v] || _RC_PILL.ungraded;
      pill.style.background = p[0]; pill.style.color = p[1]; pill.textContent = p[2];
      pill.title = 'report card verdict: ' + p[2] + ' — view the full card on the Tests tab';
      pill.dataset.filled = '1';
    });
  }

  // C6: each `kind: report_card` row (Behavioral tests, below) now expands
  // INLINE with its own full _renderRichReportCard(card) — this top panel
  // would double-render every card if it ALSO emitted the per-card stack
  // (rc.url / rc.groups tables etc.). So it is narrowed to ONLY the
  // cross-card interactive plotly comparison, which has no per-row
  // equivalent and must not be lost. The host mount only exists in the DOM
  // when the template server-gated it on `comparison_plotly_url` (absent !=
  // empty — no empty box when there's no comparison to show); when there IS
  // a mount but no plotly URL (e.g. stale client-side spec), clear it rather
  // than leave the "Loading…" placeholder stuck.
  function _fillReportCardsTab(spec) {
    var host = document.getElementById('report-cards-panel');
    if (!host) return;
    var pUrl = spec && spec.comparison_plotly_url;
    if (!pUrl) {
      host.innerHTML = '';
      return;
    }
    host.innerHTML = '<details open style="margin:0">'
      + '<summary style="cursor:pointer;font-weight:700;color:var(--text, #111827);font-size:1.02em">'
      + 'Interactive comparison — v2ecoli vs vEcoli (plotly)</summary>'
      + '<iframe class="viz-embed" src="' + escapeHtmlForTests(pUrl) + '" loading="lazy" '
      + 'style="width:100%;height:900px;border:1px solid var(--border, #e2e8f0);border-radius:8px;background:var(--card, #fff);margin-top:8px"></iframe>'
      + '</details>';
  }

  // C6: bind each report_card-kind row's inline <details> expander to
  // lazily mount that card's rich content — reusing _renderRichReportCard,
  // the SAME renderer the (now plotly-only) top panel used to call for
  // every card, so there is exactly one renderer and it fires once per card
  // (on first expand), not once per card PLUS once at the top. Idempotent —
  // safe to call again after the tests list re-renders.
  function _bindReportCardRowExpanders() {
    var rows = document.querySelectorAll('details.report-card-row-expander[data-card]');
    Array.prototype.forEach.call(rows, function (row) {
      if (row.dataset.bound) return;
      row.dataset.bound = '1';
      row.addEventListener('toggle', function () {
        if (!row.open) return;
        var mount = row.querySelector('.report-card-row-mount');
        if (!mount || mount.dataset.filled) return;
        mount.dataset.filled = '1';
        var card = row.getAttribute('data-card');
        mount.innerHTML = _renderRichReportCard(card);
      });
    });
  }

  // Verdict vocab: colour + glyph (matches the grade_card / render_html palette).
  var _RC_GL = {
    within_tol: ['#16a34a', '✓', 'within tol'],
    drift:      ['#d97706', '≈', 'drift'],
    mismatch:   ['#dc2626', '✗', 'mismatch'],
    ungraded:   ['#64748b', '−', 'ungraded']
  };

  function _rcPill(verdict) {
    var p = _RC_GL[verdict || 'ungraded'] || _RC_GL.ungraded;
    return '<span style="font-size:0.72em;font-family:monospace;padding:2px 10px;'
      + 'border-radius:9999px;background:' + p[0] + ';color:#fff">' + p[1] + ' ' + p[2] + '</span>';
  }

  function _rcCounts(groups) {
    var c = { within_tol: 0, drift: 0, mismatch: 0, ungraded: 0 };
    Object.keys(groups || {}).forEach(function (gn) {
      ((groups[gn] || {}).axes || []).forEach(function (a) {
        var v = a.verdict || 'ungraded';
        if (c[v] == null) c.ungraded++; else c[v]++;
      });
    });
    return c;
  }

  // Inline "1✓ 0≈ 3✗ 0−" tally used inside the dark header pill and group chips.
  function _rcTally(c) {
    return ['within_tol', 'drift', 'mismatch', 'ungraded'].map(function (v) {
      return '<span style="margin-left:8px;opacity:0.95">' + c[v] + _RC_GL[v][1] + '</span>';
    }).join('');
  }

  function _rcGroupChip(v, n) {
    var p = _RC_GL[v];
    return '<span style="display:inline-block;padding:2px 9px;border-radius:9999px;background:'
      + p[0] + ';color:#fff;font-size:0.72em;margin-left:5px">' + p[1] + ' ' + n + ' ' + p[2] + '</span>';
  }

  // Cross-iteration diff (Slice 3): the since-last-run change for one axis,
  // matched on (card, group, id) against window._study.test_diff.per[]
  // (written by composite_flush._write_test_diff via
  // viva_superpowers.diff_reports, surfaced into the payload by study_spec).
  // Returns null when there's no diff yet (first run, or a stale/snapshot
  // payload with no test_diff at all) or no matching entry — callers must
  // guard for null and render nothing.
  function _axisChange(card, group, id) {
    var td = window._study && window._study.test_diff;
    var per = td && td.per;
    if (!per) return null;
    for (var i = 0; i < per.length; i++) {
      var r = per[i];
      if (r.card === card && r.group === group && r.id === id) return r;
    }
    return null;
  }

  // change -> [colour, label] for the small badge beside the verdict pill.
  // Only the four "something happened" changes get a badge — new/gone/
  // unchanged are not surfaced here (unchanged is the common case and would
  // just be noise; new/gone axes already read clearly from the table itself).
  var _CHANGE_GL = {
    fixed:     ['#16a34a', 'fixed'],
    broke:     ['#dc2626', 'broke'],
    improved:  ['#0284c7', 'improved'],
    regressed: ['#d97706', 'regressed']
  };

  function _changeBadge(change) {
    var g = _CHANGE_GL[change];
    if (!g) return '';
    return '<span class="axis-change-badge axis-change-' + change + '" style="margin-left:6px;'
      + 'font-size:0.68em;font-family:monospace;padding:1px 7px;border-radius:9999px;'
      + 'background:' + g[0] + ';color:#fff">' + g[1] + '</span>';
  }

  // Signed margin bar: a.margin (a report_card_verdict/v2 axis extra, in
  // roughly [-1,1]) rendered as a horizontal bar growing from centre,
  // coloured by the axis's own verdict (matches its pill). a.severity
  // 'directional'/'soft' thins + greys the bar since those axes are
  // informational signals, not hard pass/fail gates. Returns '' when the
  // axis carries no numeric margin (v1 cards, or an ungraded axis).
  function _marginBar(a) {
    if (a.margin == null || typeof a.margin !== 'number') return '';
    var m = Math.max(-1, Math.min(1, a.margin));
    var pct = Math.abs(m) * 50;                    // half-width max, centred
    var soft = (a.severity === 'directional' || a.severity === 'soft');
    var color = soft ? '#94a3b8' : (_RC_GL[a.verdict] || _RC_GL.ungraded)[0];
    var barStyle = 'position:absolute;top:0;bottom:0;background:' + color + ';'
      + (m >= 0 ? 'left:50%;width:' + pct + '%' : 'right:50%;width:' + pct + '%');
    return '<div class="axis-margin-bar-track" style="position:relative;width:100%;'
      + 'height:' + (soft ? '4px' : '8px') + ';background:var(--subtle, #eef2f7);border-radius:3px;overflow:hidden">'
      + '<div class="axis-margin-bar" style="' + barStyle + '"></div>'
      + '<div style="position:absolute;left:50%;top:0;bottom:0;width:1px;background:var(--border, #cbd5e1)"></div>'
      + '</div>'
      + '<div style="font-size:0.72em;color:var(--text-muted, #94a3b8);margin-top:2px">' + m.toFixed(2) + '</div>';
  }

  // The graded-scorecard look (dark header + overall pill w/ tally + per-group
  // count chips + per-axis tables) rendered from the study's verdict.json, PLUS
  // the rendered comparison trajectories (and an interactive plotly overlay when
  // one is available) in a drill-down.
  function _renderRichReportCard(card) {
    var e = escapeHtmlForTests;
    var rc = (window._study && window._study.report_card_urls || {})[card] || {};
    var groups = rc.groups || {};
    var counts = _rcCounts(groups);
    var overall = rc.verdict || 'ungraded';
    var op = _RC_GL[overall] || _RC_GL.ungraded;

    var header =
      '<div style="background:linear-gradient(135deg,#1f2937,#0b1220);color:#fff;'
      + 'padding:14px 18px;border-radius:10px 10px 0 0">'
      + '<div style="font-weight:700;font-size:1.02em;letter-spacing:0.01em">'
      + e(card) + ' — report card</div>'
      + '<div style="margin-top:9px"><span style="display:inline-block;padding:3px 12px;'
      + 'border-radius:9999px;background:' + op[0] + ';color:#fff;font-weight:700;'
      + 'font-size:0.82em;letter-spacing:0.04em">'
      + String(overall).toUpperCase().replace(/_/g, ' ') + _rcTally(counts) + '</span></div></div>';

    var sections = Object.keys(groups).map(function (gname) {
      var g = groups[gname] || {};
      var axes = g.axes || [];
      var gc = { within_tol: 0, drift: 0, mismatch: 0, ungraded: 0 };
      axes.forEach(function (a) { var v = a.verdict || 'ungraded'; if (gc[v] == null) gc.ungraded++; else gc[v]++; });
      var rows = axes.map(function (a) {
        var meter = a.meter || (a.value != null ? String(a.value) : '');
        var val = (a.value != null && typeof a.value === 'number') ? a.value.toPrecision(4) : '';
        var chg = _axisChange(card, gname, a.id);
        return '<tr class="rc-row-' + (a.verdict || 'ungraded') + '">'
          + '<td style="padding:7px 10px;border-bottom:1px solid var(--subtle, #eef2f7);border-left:3px solid ' + (_RC_GL[a.verdict] || _RC_GL.ungraded)[0] + '">'
          + '<div style="display:flex;align-items:center;gap:8px"><span style="font-weight:600;color:var(--text, #1f2937)">'
          + e(String(a.label || a.id || '')) + '</span>' + _rcPill(a.verdict)
          + (chg ? _changeBadge(chg.change) : '') + '</div></td>'
          + '<td style="padding:7px 10px;border-bottom:1px solid var(--subtle, #eef2f7);font-variant-numeric:tabular-nums;color:var(--text-muted, #334155)">' + e(val) + '</td>'
          + '<td style="padding:7px 10px;border-bottom:1px solid var(--subtle, #eef2f7);color:var(--text-muted, #475569);font-size:0.9em">' + e(String(meter)) + '</td>'
          + '<td style="padding:7px 10px;border-bottom:1px solid var(--subtle, #eef2f7);min-width:90px">' + _marginBar(a) + '</td>'
          + '</tr>';
      }).join('');
      return '<section style="background:var(--card, #fff);border:1px solid var(--border, #e5e7eb);border-top:0;padding:12px 14px">'
        + '<div style="display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:6px">'
        + '<h4 style="margin:0;font-size:0.98em;color:var(--text, #111827)">' + e(gname.replace(/_/g, ' ')) + '</h4>'
        + _rcGroupChip('within_tol', gc.within_tol) + _rcGroupChip('drift', gc.drift)
        + _rcGroupChip('mismatch', gc.mismatch) + _rcGroupChip('ungraded', gc.ungraded) + '</div>'
        + (axes.length
          ? '<table style="width:100%;border-collapse:collapse;font-size:0.9em">'
            + '<thead><tr style="text-align:left;color:var(--text-muted, #94a3b8);font-size:0.78em">'
            + '<th style="padding:4px 10px">Axis</th><th style="padding:4px 10px">Value</th>'
            + '<th style="padding:4px 10px">Summary</th><th style="padding:4px 10px">Δ / Margin</th>'
            + '</tr></thead><tbody>' + rows + '</tbody></table>'
          : '<div class="muted" style="padding:4px 10px">no axes recorded</div>')
        + '</section>';
    }).join('');

    // The actual comparison TRAJECTORIES are the study-level interactive plotly
    // (v2ecoli vs vEcoli time-series overlays) rendered once at the top of the
    // Report Cards tab — NOT rc.url. rc.url is the rendered report-card HTML,
    // i.e. the same scorecard already shown above as native tables; embedding it
    // under a "Comparison trajectories" label showed a second report card, which
    // is exactly the confusion we're removing. So no per-card iframe here.
    var viz = '';
    if (!Object.keys(groups).length) {
      viz = '<div class="muted" style="padding:8px">Verdict recorded, but the card body '
        + 'has not been rendered yet — run the comparison to generate it.</div>';
    }

    return '<div class="report-card-block" style="margin-bottom:28px;border-radius:10px;'
      + 'box-shadow:0 1px 3px rgba(0,0,0,0.06)">' + header + sections + '</div>' + viz;
  }

  // Tests tab entry point (Task 10): ONE audit for report cards + behavioral
  // gates. Renders the gate/audit summary strip, then fills the report-cards
  // subsection and the behavioral-tests list — each via its existing renderer,
  // single-sourced from spec.outcome_rollup / spec.latest_outcomes so the
  // strip can't drift from the row pills below it.
  function _loadTestsPanel(spec) {
    _renderTestsGateSummary(spec);
    _fillReportCardsTab(spec);
    loadTestsTab(spec);
  }
  window._loadTestsPanel = _loadTestsPanel;

  // Snapshot-aware URL for the per-study Assurance endpoints (rigor / audit /
  // test-audit / loop-state). Live: /api/<endpoint>?study=<slug>. Read-only
  // bundle: /api/<endpoint>/<slug>.json (publish bakes these), so the Audit +
  // Build tabs render instead of "unavailable (HTTP 404)".
  function _assuranceUrl(endpoint, slug) {
    var api = (window.DataSource && window.DataSource.apiUrl)
      ? window.DataSource.apiUrl.bind(window.DataSource) : function (p) { return p; };
    return _isSnapshot()
      ? api('/api/' + endpoint + '/' + encodeURIComponent(slug) + '.json')
      : '/api/' + endpoint + '?study=' + encodeURIComponent(slug);
  }

  // ── G5: Quality check group (rigor scorecard) ───────────────────────────
  // GET /api/study-rigor?study=<slug> → discovery_engine.rigor.study_rigor,
  // already computed in CI but never rendered on the page until now. Fetched
  // client-side (same pattern as _loadReadouts / _loadAnalyses above)
  // into #check-group-quality. Study-spine reorg (spec §3.7): this mount
  // MOVED from the Tests panel into Assurance › Audit's Checks band,
  // dispatched by _loadAudit below — the fetch/render logic is unchanged.
  //
  // Rigor's own severity vocabulary (ok/warn/gap/not_applicable) is NOT the
  // G3 outcome-token vocabulary — in particular rigor's "gap" means "this
  // dimension was checked and found deficient" (closest to a FAILING test),
  // which is a different meaning from the G3 token map's pre-existing 'GAP'
  // entry (a report-card axis that was never assessed -> "not assessable").
  // Reusing that spelling would silently relabel a real deficiency as
  // "nothing to see here". So severities are proxied through the EXISTING
  // token whose MEANING matches (ok->PASS, warn->PARTIAL, gap->FAIL,
  // not_applicable->SKIP) rather than fed to outcomeLabel/_class/_glyph
  // verbatim — same four-value vocabulary + glyphs as the rest of the page,
  // honestly mapped.
  var _RIGOR_SEVERITY_PROXY = { ok: 'PASS', warn: 'PARTIAL', gap: 'FAIL', not_applicable: 'SKIP' };
  var _RIGOR_OUTCOME_COLORS = {
    'met':            { bg: '#d1fae5', fg: '#065f46' },
    'conditional':    { bg: 'var(--warn-bg, #fef3c7)', fg: 'var(--warn-fg, #92400e)' },
    'not-met':        { bg: 'var(--err-bg, #fee2e2)', fg: 'var(--err-fg, #991b1b)' },
    'not-assessable': { bg: 'var(--chip, #f1f5f9)', fg: 'var(--text-muted, #475569)' }
  };

  function _renderQualityDimension(d) {
    var e = escapeHtmlForTests;
    var sev = String((d && d.severity) || '').toLowerCase();
    var tok = _RIGOR_SEVERITY_PROXY[sev] || '';
    var cls = tok ? outcomeClass(tok) : 'not-assessable';
    var glyph = tok ? outcomeGlyph(tok) : '○';
    var label = tok ? outcomeLabel(tok) : 'not assessable';
    var oc = _RIGOR_OUTCOME_COLORS[cls] || _RIGOR_OUTCOME_COLORS['not-assessable'];
    var comments = ((d && d.comments) || []).join(' ');
    return '<li class="quality-check-item outcome-' + cls + '" data-severity="' + e(sev) + '" '
      + 'style="display:flex;gap:10px;align-items:flex-start;padding:7px 0;border-top:1px solid var(--chip, #f1f5f9)">'
      + '<span class="outcome-chip outcome-' + cls + '" title="rigor severity: ' + e(sev || 'unknown') + '" '
      + 'style="font-size:0.75em;font-weight:600;padding:2px 9px;border-radius:9999px;flex-shrink:0;'
      + 'background:' + oc.bg + ';color:' + oc.fg + '">' + glyph + '&nbsp;' + e(label) + '</span>'
      + '<div><strong>' + e((d && (d.label || d.id)) || '') + '</strong>'
      + (comments ? ' <span class="muted" style="font-size:0.8em">' + e(comments) + '</span>' : '')
      + '<div class="muted" style="font-size:0.88em;margin-top:2px">' + e((d && d.detail) || '') + '</div>'
      + '</div></li>';
  }

  // Uniform per-section explainer for the Audit tab: one line of "what this means"
  // and one of "what you can do about it", so every section reads the same and a
  // reviewer never has to guess what a check is for. (workbench feedback)
  var _AUDIT_EXPLAIN = {
    readiness: ['Deterministic file-completeness checks a reviewer relies on.',
      'Each gap names a field to fix — expand below, or “Copy for agent”.'],
    sufficiency: ['Whether the test set is itself rigorous enough to discriminate — not just that it passed.',
      'Address any gap or warning to strengthen the tests before you lock them.'],
    quality: ['A rubric scoring scientific rigor: controls, replication, falsifiability, alternatives.',
      'A conditional-pass or gap says what is missing — add the control, replicate, or exclude an alternative.'],
    reproducibility: ['Whether the recorded result can be regenerated from the study’s own artifacts.',
      'Close any level that is unavailable or failed to make the result reproducible.'],
    gates: ['The pre-registered acceptance tests, code-graded against the recorded run.',
      'Run the tests, or fix the model or thresholds for any that fail.'],
    sourcing: ['Where the model came from (reuse vs build) and its provenance.',
      'Prefer reusing an existing module; justify building a new one.']
  };
  function _auditExplain(key) {
    var x = _AUDIT_EXPLAIN[key];
    if (!x) return '';
    return '<div class="audit-explain" style="font-size:0.84em;color:var(--text-muted, #64748b);'
      + 'margin:3px 0 8px;line-height:1.45">' + x[0]
      + ' <span style="opacity:0.85">→ ' + x[1] + '</span></div>';
  }

  // Returns {state, html} for the #check-group-quality mount's INNER content
  // (the mount div itself keeps its id/class; only its contents are replaced).
  function _qualityCheckGroupHtml(rigor) {
    var e = escapeHtmlForTests;
    var header = '<div class="check-group-header" style="display:flex;align-items:center;'
      + 'gap:8px;flex-wrap:wrap"><strong>Quality</strong> '
      + '<span class="muted" style="font-size:0.85em">rigor scorecard &mdash; '
      + '<code>discovery_engine.rigor</code></span>';
    if (!rigor || rigor.unavailable) {
      var reason = (rigor && rigor.reason) || 'could not be computed';
      return {
        state: 'unavailable',
        html: header + '</div>' + _auditExplain('quality')
          + '<p class="empty-message">unavailable(' + e(reason) + ')</p>'
      };
    }
    var dims = (rigor && rigor.dimensions) || [];
    var score = (rigor && rigor.score) || {};
    var bits = [];
    if (score.gap) bits.push(score.gap + (score.gap === 1 ? ' gap' : ' gaps'));
    if (score.warn) bits.push(score.warn + ' warn');
    if (score.ok) bits.push(score.ok + ' ok');
    if (score.na) bits.push(score.na + ' n/a');
    var summaryText = bits.length ? bits.join(' · ') : (rigor.summary || '');
    header += summaryText
      ? ' <span class="muted" style="margin-left:auto;font-size:0.85em">' + e(summaryText) + '</span></div>'
      : '</div>';
    if (!dims.length) {
      return {
        state: 'empty',
        html: header + '<p class="empty-message">No rigor dimensions computed for this study.</p>'
      };
    }
    return {
      state: 'ready',
      // The actionable `gap` dimensions now surface in the "What to close"
      // action queue at the top of the tab, so the full per-dimension scorecard
      // collapses to one click here — the header still shows the gap/ok summary.
      html: header + _auditExplain('quality')
        + '<details style="margin-top:4px"><summary class="muted" style="cursor:pointer;font-size:0.82em">'
        + 'Full rigor scorecard (' + dims.length + ' dimension' + (dims.length === 1 ? '' : 's') + ')</summary>'
        + '<ul class="quality-check-list" style="list-style:none;padding-left:0;margin:8px 0 0 0">'
        + dims.map(_renderQualityDimension).join('') + '</ul></details>'
    };
  }

  var _qualityChecksLoaded = false;
  function _loadQualityChecks(spec) {
    var host = document.getElementById('check-group-quality');
    if (!host) return;
    if (_qualityChecksLoaded) return;
    _qualityChecksLoaded = true;
    var slug = (spec && spec.name) || studyName();
    if (!slug) {
      host.dataset.state = 'unavailable';
      host.innerHTML = '<p class="empty-message">unavailable(no study slug)</p>';
      return;
    }
    fetch(_assuranceUrl('study-rigor', slug), { headers: { Accept: 'application/json' } })
      .then(function(r) {
        return r.json().then(function(j) { return { ok: r.ok, status: r.status, json: j }; })
          .catch(function() { return { ok: r.ok, status: r.status, json: null }; });
      })
      .then(function(res) {
        var payload = res.json;
        if (!res.ok) {
          payload = { unavailable: true, reason: (payload && payload.error) || ('HTTP ' + res.status) };
        }
        var built = _qualityCheckGroupHtml(payload);
        host.dataset.state = built.state;
        host.innerHTML = built.html;
      })
      .catch(function() {
        host.dataset.state = 'unavailable';
        host.innerHTML = '<p class="empty-message">unavailable(request failed)</p>';
      });
  }
  window._loadQualityChecks = _loadQualityChecks;

  // ── G6: Reproducibility check group (L0-L5 study_audit) ─────────────────
  // GET /api/study-audit?study=<slug> → discovery_engine.study_audit
  // (audit_workspace, filtered to this slug) — already computed in CI as the
  // reproducibility gate, never rendered on the page until now. Same fetch
  // pattern as _loadQualityChecks, into #check-group-reproducibility.
  // Study-spine reorg (spec §3.7): this mount also MOVED from the Tests
  // panel into Assurance › Audit — dispatched by _loadAudit below.
  //
  // Unlike rigor's ok/warn/gap/not_applicable (G5's severity proxy had to
  // dodge a real name collision with the pre-existing G3 'GAP' token —
  // see the comment above _RIGOR_SEVERITY_PROXY), study_audit's own
  // vocabulary is already exactly three-valued: pass/warn/fail, with no
  // token that collides with or means something different from a G3 token.
  // So the proxy here is a direct, honest match on MEANING, not a spelling
  // coincidence: pass (check satisfied) -> PASS, warn (soft/non-blocking
  // deficiency, tier="soft") -> PARTIAL, fail (check violated; tier may be
  // "hard" or "soft") -> FAIL. There is no study_audit status that means
  // "never assessed" (unlike rigor's not_applicable / the G3 SKIP/GAP
  // family), so that arm of the proxy is intentionally absent — an
  // individual check or level with no proxy match renders "not assessable"
  // via the same fallback _renderAuditCheckRow/_renderAuditLevelGroup use
  // for any unrecognized token, never fabricated as pass.
  var _AUDIT_STATUS_PROXY = { pass: 'PASS', warn: 'PARTIAL', fail: 'FAIL' };

  function _auditWorstStatus(checks) {
    var worst = 'pass';
    for (var i = 0; i < (checks || []).length; i++) {
      var st = String((checks[i] && checks[i].status) || '').toLowerCase();
      if (st === 'fail') return 'fail';
      if (st === 'warn') worst = 'warn';
    }
    return worst;
  }

  // Groups the flat checks[] list by ``level`` ("L0".."L5"), preserving the
  // order levels first appear in (study_audit already emits them in level
  // order), so the UI shows one row per level rather than re-listing rigor's
  // per-dimension style flat list — the mockup (Fable §10.1) shows "L0-L3
  // pass · L4 warn", a per-LEVEL state, not a per-check one.
  function _groupAuditChecksByLevel(checks) {
    var order = [];
    var byLevel = {};
    (checks || []).forEach(function(c) {
      var lvl = (c && c.level) || '?';
      if (!byLevel[lvl]) { byLevel[lvl] = []; order.push(lvl); }
      byLevel[lvl].push(c);
    });
    return order.map(function(lvl) { return { level: lvl, checks: byLevel[lvl] }; });
  }

  // "L0-L3 pass · L4 warn" — compress consecutive levels sharing the same
  // worst status into one range, per the Fable §10.1 mockup line.
  function _summarizeAuditLevels(groups) {
    var runs = [];
    groups.forEach(function(g) {
      var status = _auditWorstStatus(g.checks);
      var last = runs[runs.length - 1];
      if (last && last.status === status) {
        last.to = g.level;
      } else {
        runs.push({ from: g.level, to: g.level, status: status });
      }
    });
    return runs.map(function(r) {
      return (r.from === r.to ? r.from : (r.from + '-' + r.to)) + ' ' + r.status;
    }).join(' · ');
  }

  function _renderAuditCheckRow(c) {
    var e = escapeHtmlForTests;
    var status = String((c && c.status) || '').toLowerCase();
    var tok = _AUDIT_STATUS_PROXY[status] || '';
    var cls = tok ? outcomeClass(tok) : 'not-assessable';
    var glyph = tok ? outcomeGlyph(tok) : '○';
    var label = tok ? outcomeLabel(tok) : 'not assessable';
    var oc = _RIGOR_OUTCOME_COLORS[cls] || _RIGOR_OUTCOME_COLORS['not-assessable'];
    return '<li class="audit-check-item outcome-' + cls + '" data-status="' + e(status) + '" '
      + 'style="display:flex;gap:10px;align-items:flex-start;padding:5px 0 5px 20px;border-top:1px solid var(--subtle, #f8fafc)">'
      + '<span class="outcome-chip outcome-' + cls + '" title="audit status: ' + e(status || 'unknown') + '" '
      + 'style="font-size:0.72em;font-weight:600;padding:1px 8px;border-radius:9999px;flex-shrink:0;'
      + 'background:' + oc.bg + ';color:' + oc.fg + '">' + glyph + '&nbsp;' + e(label) + '</span>'
      + '<div><code style="font-size:0.85em">' + e((c && c.name) || '') + '</code>'
      + ' <span class="muted" style="font-size:0.78em">(' + e((c && c.tier) || '') + ')</span>'
      + ((c && c.detail) ? '<div class="muted" style="font-size:0.85em;margin-top:2px">' + e(c.detail) + '</div>' : '')
      + '</div></li>';
  }

  function _renderAuditLevelGroup(g) {
    var e = escapeHtmlForTests;
    var status = _auditWorstStatus(g.checks);
    var tok = _AUDIT_STATUS_PROXY[status] || '';
    var cls = tok ? outcomeClass(tok) : 'not-assessable';
    var glyph = tok ? outcomeGlyph(tok) : '○';
    var label = tok ? outcomeLabel(tok) : 'not assessable';
    var oc = _RIGOR_OUTCOME_COLORS[cls] || _RIGOR_OUTCOME_COLORS['not-assessable'];
    return '<li class="audit-level-item outcome-' + cls + '" data-level="' + e(g.level) + '" '
      + 'style="padding:7px 0;border-top:1px solid var(--chip, #f1f5f9)">'
      + '<div style="display:flex;gap:10px;align-items:center">'
      + '<strong style="min-width:26px">' + e(g.level) + '</strong>'
      + '<span class="outcome-chip outcome-' + cls + '" title="' + e(g.level) + ' status: ' + e(status || 'unknown') + '" '
      + 'style="font-size:0.75em;font-weight:600;padding:2px 9px;border-radius:9999px;flex-shrink:0;'
      + 'background:' + oc.bg + ';color:' + oc.fg + '">' + glyph + '&nbsp;' + e(label) + '</span>'
      + '</div>'
      + '<ul style="list-style:none;padding-left:0;margin:2px 0 0 0">'
      + g.checks.map(_renderAuditCheckRow).join('') + '</ul></li>';
  }

  // Returns {state, html} for the #check-group-reproducibility mount's INNER
  // content (the mount div itself keeps its id/class; only its contents are
  // replaced) — same contract as _qualityCheckGroupHtml.
  // Compact chip. study_audit is a STATIC contract check of the study.yaml +
  // a few disk probes (schema canonical? composite resolves? claimed runs exist
  // and still re-grade?) — NOT a re-run. For a healthy study it is all-green, so
  // it collapses to one chip and only expands when something is wrong. A "no
  // block" result means the slug isn't a top-level studies/<slug> entry (folded
  // into an arm, renamed, or nested) → "not applicable", never "not reproducible".
  function _reproducibilityCheckGroupHtml(audit) {
    var e = escapeHtmlForTests;
    var wrap = function (inner) {
      return '<div class="check-group-header" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
        + '<strong>Reproducibility contract</strong> '
        + '<span class="muted" style="font-size:0.82em">static check of the study’s own artifacts &mdash; <code>study_audit</code></span>'
        + inner + '</div>';
    };
    var chip = function (txt, bg, fg) {
      return ' <span style="margin-left:auto;font-size:0.78em;font-weight:600;padding:2px 10px;border-radius:9999px;'
        + 'background:' + bg + ';color:' + fg + '">' + txt + '</span>';
    };
    if (!audit || audit.unavailable) {
      var reason = String((audit && audit.reason) || 'could not be computed');
      if (/no block for/i.test(reason)) {
        return { state: 'empty',
          html: wrap(chip('not applicable', 'var(--subtle, #f1f5f9)', 'var(--text-muted, #475569)'))
            + '<p class="muted" style="font-size:0.82em;margin:7px 0 0">This slug isn’t a top-level '
            + '<code>studies/&lt;slug&gt;</code> entry, so there’s no contract to check — it was most '
            + 'likely folded into an arm of another study, renamed, or is nested under an investigation.</p>' };
      }
      return { state: 'unavailable',
        html: wrap(chip('unavailable', 'var(--subtle, #f1f5f9)', 'var(--text-muted, #475569)'))
          + '<p class="muted" style="font-size:0.82em;margin:7px 0 0">' + e(reason) + '</p>' };
    }
    var checks = audit.checks || [];
    if (!checks.length) {
      return { state: 'empty', html: wrap(chip('no checks', 'var(--subtle, #f1f5f9)', 'var(--text-muted, #475569)')) };
    }
    var fails = checks.filter(function (c) { return c.status === 'fail'; });
    var warns = checks.filter(function (c) { return c.status === 'warn'; });
    var hardFails = fails.filter(function (c) { return c.tier === 'hard'; });
    var worst = fails.length ? 'fail' : (warns.length ? 'warn' : 'pass');
    if (worst === 'pass') {
      return { state: 'ready', html: wrap(chip('✓ contract holds', '#d1fae5', '#065f46')) };
    }
    var statusChip = worst === 'fail'
      ? chip('✗ ' + hardFails.length + ' hard failure' + (hardFails.length === 1 ? '' : 's'), 'var(--err-bg, #fee2e2)', 'var(--err-fg, #991b1b)')
      : chip('⚠ ' + warns.length + ' warning' + (warns.length === 1 ? '' : 's'), 'var(--warn-bg, #fef3c7)', 'var(--warn-fg, #92400e)');
    var flagged = fails.concat(warns);
    var rows = flagged.map(function (c) {
      var dot = c.status === 'fail' ? 'var(--err-fg, #dc2626)' : '#f59e0b';
      return '<li style="margin-top:5px;line-height:1.4"><span style="color:' + dot + ';font-weight:700">●</span> '
        + '<code style="font-size:0.8em">' + e(String(c.level || '')) + '</code> ' + e(String(c.name || ''))
        + (c.detail ? '<div class="muted" style="margin:2px 0 0 16px;font-size:0.9em">' + e(String(c.detail)) + '</div>' : '')
        + '</li>';
    }).join('');
    return { state: 'ready',
      html: wrap(statusChip)
        + '<details open style="margin-top:6px"><summary class="muted" style="cursor:pointer;font-size:0.82em">'
        + flagged.length + ' check' + (flagged.length === 1 ? '' : 's') + ' to resolve</summary>'
        + '<ul style="list-style:none;padding-left:0;margin:6px 0 0">' + rows + '</ul></details>' };
  }

  var _reproducibilityChecksLoaded = false;
  function _loadReproducibilityChecks(spec) {
    var host = document.getElementById('check-group-reproducibility');
    if (!host) return;
    if (_reproducibilityChecksLoaded) return;
    _reproducibilityChecksLoaded = true;
    var slug = (spec && spec.name) || studyName();
    if (!slug) {
      host.dataset.state = 'unavailable';
      host.innerHTML = '<p class="empty-message">unavailable(no study slug)</p>';
      return;
    }
    fetch(_assuranceUrl('study-audit', slug), { headers: { Accept: 'application/json' } })
      .then(function(r) {
        return r.json().then(function(j) { return { ok: r.ok, status: r.status, json: j }; })
          .catch(function() { return { ok: r.ok, status: r.status, json: null }; });
      })
      .then(function(res) {
        var payload = res.json;
        if (!res.ok) {
          payload = { unavailable: true, reason: (payload && payload.error) || ('HTTP ' + res.status) };
        }
        var built = _reproducibilityCheckGroupHtml(payload);
        host.dataset.state = built.state;
        host.innerHTML = built.html;
      })
      .catch(function() {
        host.dataset.state = 'unavailable';
        host.innerHTML = '<p class="empty-message">unavailable(request failed)</p>';
      });
  }
  window._loadReproducibilityChecks = _loadReproducibilityChecks;

  // ── Audit tab (Assurance) — Sufficiency group ────────────────────────────
  // GET /api/study-test-audit?study=<slug> →
  // viva_superpowers.test_audit.build_audit_report + audit_gate (spec §3.7,
  // lib.audit_panel_views.build_study_test_audit). Is the study's OWN Test
  // set rigorous enough that passing it means something — reuses the
  // report_card_verdict/v2 axis vocabulary (within_tol/drift/mismatch),
  // which the shared outcomeClass/_label/_glyph map already covers, so this
  // renders in the same visual language as the Quality/Reproducibility
  // groups alongside it.
  function _renderAuditSufficiencyAxis(ax) {
    var e = escapeHtmlForTests;
    var cls = outcomeClass(ax && ax.verdict);
    var glyph = outcomeGlyph(ax && ax.verdict);
    var label = outcomeLabel(ax && ax.verdict);
    var oc = _RIGOR_OUTCOME_COLORS[cls] || _RIGOR_OUTCOME_COLORS['not-assessable'];
    var detail = (ax && ax.detail) || null;
    var bits = [];
    if (detail && typeof detail === 'object') {
      Object.keys(detail).forEach(function(k) {
        var v = detail[k];
        if (!Array.isArray(v) || !v.length) return;
        // Surface WHICH items, not just how many — an audit that says "1
        // uncovered card" isn't actionable; "uncovered_cards: metabolism" is.
        var names = v.map(function(item) {
          if (item && typeof item === 'object') return item.name || item.path || item.id || JSON.stringify(item);
          return String(item);
        });
        var shown = names.slice(0, 4).join(', ');
        if (names.length > 4) shown += ' (+' + (names.length - 4) + ' more)';
        bits.push(k + ': ' + shown);
      });
    }
    return '<li class="audit-axis-item outcome-' + cls + '" data-axis="' + e((ax && ax.id) || '') + '" '
      + 'style="display:flex;gap:10px;align-items:flex-start;padding:7px 0;border-top:1px solid var(--chip, #f1f5f9)">'
      + '<span class="outcome-chip outcome-' + cls + '" title="verdict: ' + e((ax && ax.verdict) || 'unknown') + '" '
      + 'style="font-size:0.75em;font-weight:600;padding:2px 9px;border-radius:9999px;flex-shrink:0;'
      + 'background:' + oc.bg + ';color:' + oc.fg + '">' + glyph + '&nbsp;' + e(label) + '</span>'
      + '<div><strong>' + e((ax && (ax.label || ax.id)) || '') + '</strong>'
      + (bits.length ? '<div class="muted" style="font-size:0.85em;margin-top:2px">' + e(bits.join(' · ')) + '</div>' : '')
      + '</div></li>';
  }

  var _AUDIT_GATE_COLORS = {
    pass: { bg: '#d1fae5', fg: '#065f46' },
    warn: { bg: 'var(--warn-bg, #fef3c7)', fg: 'var(--warn-fg, #92400e)' },
    fail: { bg: 'var(--err-bg, #fee2e2)', fg: 'var(--err-fg, #991b1b)' }
  };

  // Returns {state, html} for the #audit-sufficiency mount's INNER content —
  // same {state, html} contract as _qualityCheckGroupHtml /
  // _reproducibilityCheckGroupHtml.
  // Compact. test_audit grades the TEST SET's pre-registration rigor from the
  // authored study.yaml (not the runs), so it reads the same across runs of a
  // locked suite. Show one gate verdict + ONLY the flagged axes (each with its
  // "what to fix" detail); roll the met / not-assessable axes into one line
  // instead of a paragraph each. (workbench feedback: too long / felt pre-rendered)
  function _sufficiencyCheckGroupHtml(report) {
    var e = escapeHtmlForTests;
    var wrap = function (gateChip) {
      return '<div class="check-group-header" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
        + '<strong>Test-suite sufficiency</strong> '
        + '<span class="muted" style="font-size:0.82em">is the test set itself rigorous &mdash; <code>test_audit</code></span>'
        + gateChip + '</div>';
    };
    if (!report || report.unavailable) {
      var reason = (report && report.reason) || 'could not be computed';
      return { state: 'unavailable',
        html: wrap('') + '<p class="muted" style="font-size:0.82em;margin:7px 0 0">unavailable(' + e(reason) + ')</p>' };
    }
    var gate = String(report.gate || 'pass').toLowerCase();
    var gc = _AUDIT_GATE_COLORS[gate] || _AUDIT_GATE_COLORS.pass;
    var gateChip = ' <span style="margin-left:auto;font-size:0.78em;font-weight:600;padding:2px 10px;border-radius:9999px;'
      + 'background:' + gc.bg + ';color:' + gc.fg + '">gate: ' + e(gate) + '</span>';
    var note = '<div class="muted" style="font-size:0.82em;margin:4px 0 2px">Grades the test set’s '
      + 'pre-registration rigor — read from the authored tests, not the run results.</div>';
    var axes = [];
    var groups = report.groups || {};
    Object.keys(groups).forEach(function (g) { ((groups[g] && groups[g].axes) || []).forEach(function (ax) { axes.push(ax); }); });
    if (!axes.length) {
      return { state: 'empty', html: wrap(gateChip) + note + '<p class="muted" style="font-size:0.85em">No tests to audit yet.</p>' };
    }
    var flagged = [], met = 0, na = 0;
    axes.forEach(function (ax) {
      var cls = outcomeClass(ax && ax.verdict);
      if (cls === 'met') met++;
      else if (cls === 'not-assessable') na++;
      else flagged.push(ax);
    });
    var rollBits = [];
    if (met) rollBits.push(met + ' met');
    if (na) rollBits.push(na + ' not assessable');
    var roll = rollBits.length ? '<div class="muted" style="font-size:0.8em;margin-top:6px">' + e(rollBits.join(' · ')) + '</div>' : '';
    if (!flagged.length) {
      return { state: 'ready', html: wrap(gateChip) + note
        + '<div style="font-size:0.88em;color:var(--ok-fg, #166534);margin-top:4px">✓ no sufficiency gaps — the test set is adequately rigorous.</div>' + roll };
    }
    return { state: 'ready', html: wrap(gateChip) + note
      + '<ul class="audit-axis-list" style="list-style:none;padding-left:0;margin:6px 0 0 0">'
      + flagged.map(_renderAuditSufficiencyAxis).join('') + '</ul>' + roll };
  }

  var _auditSufficiencyLoaded = false;
  function _loadAuditSufficiency(spec) {
    var host = document.getElementById('audit-sufficiency');
    if (!host) return;
    if (_auditSufficiencyLoaded) return;
    _auditSufficiencyLoaded = true;
    var slug = (spec && spec.name) || studyName();
    if (!slug) {
      host.dataset.state = 'unavailable';
      host.innerHTML = '<p class="empty-message">unavailable(no study slug)</p>';
      return;
    }
    fetch(_assuranceUrl('study-test-audit', slug), { headers: { Accept: 'application/json' } })
      .then(function(r) {
        return r.json().then(function(j) { return { ok: r.ok, status: r.status, json: j }; })
          .catch(function() { return { ok: r.ok, status: r.status, json: null }; });
      })
      .then(function(res) {
        var payload = res.json;
        if (!res.ok) {
          payload = { unavailable: true, reason: (payload && payload.error) || ('HTTP ' + res.status) };
        }
        var built = _sufficiencyCheckGroupHtml(payload);
        host.dataset.state = built.state;
        host.innerHTML = built.html;
      })
      .catch(function() {
        host.dataset.state = 'unavailable';
        host.innerHTML = '<p class="empty-message">unavailable(request failed)</p>';
      });
  }
  window._loadAuditSufficiency = _loadAuditSufficiency;

  // ── Sourcing sub-panel (Slice 3) ─────────────────────────────────────────
  // viva_superpowers.module_sourcing.build_sourcing_report + sourcing_gate.
  // "Where did this model come from — reuse / compose / build-new — and was
  // that choice sound?" Reads the study spec's own `sourcing:`/`requires:`
  // blocks straight off window._study (a pass-through spec via
  // /api/study/{slug}, StudyDetail extra="allow") — NO server fetch, unlike
  // Sufficiency. Reuses _renderAuditSufficiencyAxis + the gate-chip pattern,
  // so the source_fit/reinvention/novelty_justified/survey_recorded axes
  // render in the same within_tol/drift/mismatch visual language. The mount
  // hides itself for the common case of a study with no sourcing decision.
  var _SOURCING_AXIS_ORDER = ['source_fit', 'reinvention', 'novelty_justified', 'survey_recorded'];
  var _SOURCING_AXIS_LABELS = {
    source_fit: 'Source fit', reinvention: 'Reinvention',
    novelty_justified: 'Novelty justified', survey_recorded: 'Survey recorded'
  };
  var _SOURCING_AXIS_KIND = {
    source_fit: 'hard', reinvention: 'hard',
    novelty_justified: 'soft', survey_recorded: 'soft'
  };

  // Returns {state, html} — state 'absent' (no sourcing block) → mount hidden.
  function _sourcingCheckGroupHtml(sourcing, requires) {
    var e = escapeHtmlForTests;
    if (!sourcing || typeof sourcing !== 'object') return { state: 'absent', html: '' };
    var audit = sourcing.audit || {};
    var header = '<div class="check-group-header" style="display:flex;align-items:center;'
      + 'gap:8px;flex-wrap:wrap"><strong>Sourcing</strong> '
      + '<span class="muted" style="font-size:0.85em">where the model came from &mdash; '
      + '<code>viva_superpowers.module_sourcing</code></span>';
    var gate = String(audit.gate || 'pass').toLowerCase();
    var gc = _AUDIT_GATE_COLORS[gate] || _AUDIT_GATE_COLORS.pass;
    header += ' <span class="outcome-chip" style="margin-left:auto;font-size:0.78em;font-weight:600;'
      + 'padding:2px 9px;border-radius:9999px;background:' + gc.bg + ';color:' + gc.fg + '">gate: '
      + e(gate) + '</span></div>';
    var decision = sourcing.decision || '—';
    var modules = Array.isArray(sourcing.modules) ? sourcing.modules : [];
    var reqs = Array.isArray(requires) ? requires : [];
    var summary = _auditExplain('sourcing')
      + '<div class="sourcing-decision muted" style="font-size:0.9em;margin:6px 0 2px 0">'
      + '<strong style="color:var(--text-muted, #334155)">' + e(decision) + '</strong>'
      + (modules.length ? ' &middot; ' + e(modules.join(', ')) : '')
      + (reqs.length ? ' &nbsp;<span title="required capabilities">requires: ' + e(reqs.join(', ')) + '</span>' : '')
      + '</div>';
    if (sourcing.rationale) {
      summary += '<div class="muted" style="font-size:0.85em;font-style:italic;margin-bottom:4px">&ldquo;'
        + e(sourcing.rationale) + '&rdquo;</div>';
    }
    var axesDict = audit.axes || {};
    var keys = _SOURCING_AXIS_ORDER.filter(function(k) { return k in axesDict; });
    Object.keys(axesDict).forEach(function(k) { if (keys.indexOf(k) < 0) keys.push(k); });
    if (!keys.length) {
      return { state: 'empty', html: header + summary
        + '<p class="empty-message">No sourcing axes computed for this study.</p>' };
    }
    var axes = keys.map(function(k) {
      var kind = _SOURCING_AXIS_KIND[k];
      return {
        id: k, verdict: axesDict[k],
        label: (_SOURCING_AXIS_LABELS[k] || k.replace(/_/g, ' ')) + (kind ? ' · ' + kind : '')
      };
    });
    var footer = '';
    if (audit.catches_if_wrong) {
      footer = '<p class="muted" style="font-size:0.82em;margin:8px 0 0 0">Catches if wrong: '
        + e(audit.catches_if_wrong) + '</p>';
    }
    return {
      state: 'ready',
      html: header + summary
        + '<ul class="audit-axis-list" style="list-style:none;padding-left:0;margin:8px 0 0 0">'
        + axes.map(_renderAuditSufficiencyAxis).join('') + '</ul>' + footer
    };
  }

  function _loadAuditSourcing(spec) {
    var host = document.getElementById('audit-sourcing');
    if (!host) return;
    var src = (spec && spec.sourcing) || (window._study && window._study.sourcing) || null;
    var reqs = (spec && spec.requires) || (window._study && window._study.requires) || [];
    var built = _sourcingCheckGroupHtml(src, reqs);
    if (built.state === 'absent') {
      host.style.display = 'none';
      host.dataset.state = 'absent';
      host.innerHTML = '';
      return;
    }
    host.style.display = '';
    host.dataset.state = built.state;
    host.innerHTML = built.html;
  }
  window._loadAuditSourcing = _loadAuditSourcing;

  // Audit tab entry point — fills all three Checks-band groups (Sufficiency,
  // Quality, Reproducibility) plus the Sourcing sub-panel. Quality/
  // Reproducibility MOVED here from the Tests panel's old _loadTestsPanel
  // (spec §3.6/§3.7); their loaders are unchanged, just dispatched from here.
  // Readiness gaps as the actionable TOP of Audit — the same deterministic
  // report linter the header "⚠ N readiness gaps" dropdown reads (_reportLint),
  // but expanded and grouped by check, so the exact fixes to make the study
  // release-ready lead the audit. Re-computes from the live linter (responsive
  // to the current study state), AI-free.
  // Readiness gaps render into the Audit tab (#audit-readiness) — the single
  // home for the deterministic linter now (the Decide tab's #decide-readiness
  // mount was removed). The host list stays plural/filtered so a missing mount
  // is simply skipped. Per-host guard so each populates once.
  function _renderAuditReadiness(spec) {
    var hosts = ['audit-readiness', 'decide-readiness']
      .map(function (id) { return document.getElementById(id); })
      .filter(function (h) { return h && !h._readinessDone; });
    if (!hosts.length) return;
    var _setAll = function (html) { hosts.forEach(function (h) { h.innerHTML = html; h._readinessDone = true; }); };
    var slug = hosts[0].getAttribute('data-slug') || (spec && spec.name) || studyName() || '';
    _reportLint().then(function (j) {
      var findings = (j.findings || []).filter(function (f) { return (f.study || '') === slug; });
      if (!findings.length) {
        _setAll('<div style="display:flex;align-items:center;gap:8px;padding:10px 13px;'
          + 'border:1px solid #bbf7d0;background:var(--ok-bg, #f0fdf4);border-radius:8px;font-size:0.9em;color:var(--ok-fg, #166534)">'
          + '<strong>✓ Ready</strong><span style="color:var(--ok-fg, #166534)">no readiness gaps — the report '
          + 'linter finds nothing to fix.</span></div>');
        return;
      }
      var sev = { error: 0, warning: 0, info: 0 };
      findings.forEach(function (f) { var s = f.severity || 'info'; if (sev[s] != null) sev[s]++; else sev.info++; });
      var gaps = sev.error + sev.warning;
      var byCheck = {};
      findings.forEach(function (f) { var c = f.check || 'other'; (byCheck[c] = byCheck[c] || []).push(f); });
      var checks = Object.keys(byCheck).sort(function (a, b) { return byCheck[b].length - byCheck[a].length; });
      var groups = checks.map(function (c) {
        var items = byCheck[c].map(function (f) {
          var s = f.severity || 'info';
          var dot = s === 'error' ? 'var(--err-fg, #dc2626)' : (s === 'warning' ? '#f59e0b' : 'var(--info-fg, #3b82f6)');
          var fix = f.fix || f.hint || f.suggestion || '';
          var loc = f.field_path ? ' <code style="font-size:0.78em;color:var(--text-muted, #94a3b8)">' + _esc(f.field_path) + '</code>' : '';
          return '<li style="margin-top:5px;line-height:1.4"><span style="color:' + dot + ';font-weight:700">●</span> '
            + _esc(f.message || '') + loc
            + (fix ? '<div class="muted" style="margin:2px 0 0 16px;font-size:0.92em">→ ' + _esc(fix) + '</div>' : '')
            + '</li>';
        }).join('');
        return '<div style="margin-top:10px"><code>' + _esc(c) + '</code> '
          + '<span class="muted" style="font-size:0.82em">(' + byCheck[c].length + ')</span>'
          + '<ul style="margin:3px 0 0 18px;font-size:0.9em;padding:0;list-style:none">' + items + '</ul></div>';
      }).join('');
      var headColor = sev.error ? 'var(--err-fg, #dc2626)' : (sev.warning ? 'var(--warn-fg, #92400e)' : 'var(--info-fg, #1e40af)');
      var counts = [];
      if (sev.error) counts.push(sev.error + ' error' + (sev.error === 1 ? '' : 's'));
      if (sev.warning) counts.push(sev.warning + ' warning' + (sev.warning === 1 ? '' : 's'));
      if (sev.info) counts.push(sev.info + ' note' + (sev.info === 1 ? '' : 's'));
      // A ready-to-paste prompt so a human or an agent can act on the gaps directly.
      var copyText = '[study ' + slug + '] Close these ' + gaps + ' report-linter readiness gap'
        + (gaps === 1 ? '' : 's') + ':\n'
        + findings.map(function (f, i) {
            var fx = f.fix || f.hint || f.suggestion || '';
            return (i + 1) + '. [' + (f.severity || 'info') + '] ' + (f.message || '')
              + (f.field_path ? ' (' + f.field_path + ')' : '') + (fx ? '\n   fix: ' + fx : '');
          }).join('\n');
      // Collapsed by default when there are many gaps, so the tab reads as a summary, not a wall.
      _setAll(
        '<div style="border:1px solid var(--warn-border, #fde68a);background:var(--warn-bg, #fffbeb);border-radius:8px;padding:12px 14px">'
        + '<details' + (gaps <= 3 ? ' open' : '') + '>'
        + '<summary style="display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;cursor:pointer">'
        + '<strong style="color:' + headColor + ';font-size:1.02em">⚠ ' + gaps + ' readiness gap'
        + (gaps === 1 ? '' : 's') + ' to close</strong>'
        + '<span class="muted" style="font-size:0.82em">' + _esc(counts.join(' · ')) + '</span>'
        + '<button type="button" class="audit-copy-gaps" title="Copy the gaps as a prompt an agent can act on" '
        + 'style="margin-left:auto;font-size:0.8em;padding:2px 9px;border:1px solid var(--border, #cbd5e1);'
        + 'border-radius:6px;background:var(--surface, #fff);cursor:pointer">⧉ Copy for agent</button>'
        + '</summary>'
        + '<div class="muted" style="margin:2px 0 0;font-size:0.78em">code-computed — report linter (deterministic)</div>'
        + _auditExplain('readiness')
        + groups + '</details></div>');
      hosts.forEach(function (h) {
        var btn = h.querySelector('.audit-copy-gaps');
        if (!btn) return;
        btn.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var done = function () { var o = btn.textContent; btn.textContent = '✓ Copied'; setTimeout(function () { btn.textContent = o; }, 1200); };
          if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(copyText).then(done).catch(done); else done();
        });
      });
    }).catch(function () { /* allow retry on next tab open (no host marked done) */ });
  }
  window._renderAuditReadiness = _renderAuditReadiness;

  // ── Audit status strip — the honest headline, read straight off the spec ──
  // One compact row answering "where does this study stand": the reconciled
  // confidence, the code-computed verdict (+ its test counts), the severity
  // gate, and the pins-vs-acceptance split — plus a loud flag when the authored
  // verdict diverges from the computed one. All fields are server-enriched onto
  // the spec (study_spec.load_study_detail_spec); this renders them, never
  // recomputes. (workbench feedback: make the audit a standard status surface.)
  function _auditChip(label, value, bg, fg, title) {
    return '<span title="' + (title ? escapeHtmlForTests(title) : '') + '" '
      + 'style="display:inline-flex;align-items:baseline;gap:6px;font-size:0.82em;'
      + 'padding:4px 11px;border-radius:9999px;background:' + bg + ';color:' + fg
      + ';border:1px solid rgba(100,116,139,0.18)' + (title ? ';cursor:help' : '') + '">'
      + (label ? '<span style="opacity:0.72;font-weight:500">' + label + '</span>' : '')
      + '<strong>' + value + '</strong></span>';
  }
  function _renderAuditStatusStrip(spec) {
    var host = document.getElementById('audit-status-strip');
    if (!host || !spec) return;
    var e = escapeHtmlForTests;
    var chips = [];
    var CONF = { accepted: ['#d1fae5', '#065f46'], investigating: ['#dbeafe', '#1e40af'],
      refuted: ['#fee2e2', '#991b1b'], planned: ['#f1f5f9', '#475569'] };
    var conf = String(spec.confidence || '').toLowerCase();
    if (conf) { var cc = CONF[conf] || CONF.planned; chips.push(_auditChip('confidence', e(String(spec.confidence)), cc[0], cc[1],
      'How settled the conclusion is — Accepted: supported by the evidence · Investigating: still being checked · Refuted: disproven · Planned: not started.')); }
    var cgv = spec.computed_gate_verdict || {};
    var VRD = { passed: ['#d1fae5', '#065f46'], failed: ['#fee2e2', '#991b1b'],
      needs_calibration: ['#fef3c7', '#92400e'], blocked: ['#f1f5f9', '#475569'],
      not_started: ['#f1f5f9', '#475569'] };
    var verd = String(cgv.result || '').toLowerCase();
    if (cgv.result) {
      var vc = VRD[verd] || VRD.not_started;
      var cnt = cgv.counts || {};
      var cp = [];
      if (cnt.PASS) cp.push(cnt.PASS + ' passed');
      if (cnt.FAIL) cp.push(cnt.FAIL + ' failed');
      if (cnt.SKIP) cp.push(cnt.SKIP + ' skipped');
      chips.push(_auditChip('verdict', e(String(cgv.result).replace(/_/g, ' '))
        + (cp.length ? ' · ' + cp.join(' · ') : ''), vc[0], vc[1],
        'The code-computed pass/fail over this study’s acceptance tests, read straight from the recorded run.'));
    }
    var g = spec.gate || {};
    var GT = { pass: ['#d1fae5', '#065f46'], warn: ['#fef3c7', '#92400e'], fail: ['#fee2e2', '#991b1b'] };
    if (g.status) { var gc2 = GT[g.status] || GT.warn; chips.push(_auditChip('severity gate', e(String(g.status)), gc2[0], gc2[1],
      'Whether any HARD-severity test mismatched. Only hard mismatches fail; softer drifts warn.')); }
    var vcs = spec.verdict_count_split || {};
    if (vcs.label) chips.push(_auditChip('', e(String(vcs.label)), 'var(--subtle, #f8fafc)', 'var(--text-muted, #334155)',
      'Pins = regression guards (things that should NOT change). Acceptance = the criteria that decide the scientific claim. Shown as passed / total.'));
    var ps = spec.preregistration_status || {};
    if (ps.preregistered) chips.push(_auditChip('', 'pre-registered ✓', '#eef2ff', '#3730a3',
      'The acceptance tests were registered BEFORE the run, so a pass can’t be cherry-picked after seeing the result.'));
    // Plain-English one-liner: what this status means and whether anything needs doing.
    var summary;
    if (cgv.diverges_from_authored) {
      summary = '⚠ The written verdict and the code-computed one disagree — reconcile them before relying on this result.';
    } else if (verd === 'passed' && conf === 'accepted') {
      summary = '✓ Every acceptance criterion passes and the conclusion is accepted — nothing here needs your attention.';
    } else if (verd === 'passed' && conf === 'investigating') {
      summary = 'The acceptance criteria pass, but the conclusion is still marked “Investigating” (not locked). Use the gaps below to settle it, or accept it on the Decide tab.';
    } else if (verd === 'failed') {
      summary = 'An acceptance criterion failed — the study doesn’t yet support its claim. The gaps below say what to fix.';
    } else if (verd === 'needs_calibration') {
      summary = 'Some criteria pass but the model needs calibration before the claim holds — see the gaps below.';
    } else if (verd === 'blocked' || verd === 'not_started' || !cgv.result) {
      summary = 'No acceptance criterion has a graded result yet — run the tests (Behavioral tests, below) to establish a verdict.';
    } else {
      summary = '';
    }
    var strip = '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">' + chips.join('') + '</div>';
    if (summary) {
      strip += '<div style="margin-top:9px;font-size:0.88em;line-height:1.5;color:var(--text, #1e293b)">' + summary + '</div>';
    }
    if (!chips.length) {
      strip = '<div class="muted" style="font-size:0.88em">Not yet evaluated — run the tests to establish a verdict.</div>';
    }
    // A small glossary so the terms are learnable in place, not guessed at.
    var glossary = '<details style="margin-top:9px"><summary class="muted" style="cursor:pointer;font-size:0.78em">What do these mean?</summary>'
      + '<dl style="margin:6px 0 0;font-size:0.8em;color:var(--text-muted, #475569);line-height:1.5">'
      + '<div><strong>confidence</strong> — how settled the conclusion is (Accepted / Investigating / Refuted / Planned).</div>'
      + '<div><strong>verdict</strong> — the code-computed pass/fail over the acceptance tests, from the recorded run.</div>'
      + '<div><strong>acceptance</strong> — the criteria that decide the scientific claim (passed / total); <strong>pins</strong> are regression guards.</div>'
      + '<div><strong>severity gate</strong> — fails only on a hard-severity test mismatch; softer drifts warn.</div>'
      + '<div><strong>pre-registered</strong> — the tests were fixed before the run, so a pass isn’t cherry-picked.</div>'
      + '</dl></details>';
    host.innerHTML = '<div style="border:1px solid var(--border, #e2e8f0);background:var(--card, #fff);border-radius:10px;padding:12px 14px">'
      + '<div style="font-size:0.72em;letter-spacing:0.04em;text-transform:uppercase;color:var(--text-muted, #64748b);margin-bottom:8px">Study status</div>'
      + strip + glossary + '</div>';
  }
  window._renderAuditStatusStrip = _renderAuditStatusStrip;

  // ── Action queue — ONE ranked "what to close" list ───────────────────────
  // Merges the two actionable, per-study engine signals into a single list a
  // reviewer (or an agent) can work top-down: the report-linter readiness gaps
  // (deterministic file-completeness) + the rigor scorecard's `gap` dimensions
  // (scientific-hygiene to-dos). Errors/gaps first, then warnings, then notes;
  // each item names what to fix, with one "Copy for agent" for the whole queue.
  // Replaces the standalone readiness block as the Audit tab's actionable core.
  function _renderAuditActionQueue(spec) {
    var hosts = ['audit-readiness', 'decide-readiness']
      .map(function (id) { return document.getElementById(id); })
      .filter(function (h) { return h && !h._queueDone; });
    if (!hosts.length) return;
    var setAll = function (html) { hosts.forEach(function (h) { h.innerHTML = html; h._queueDone = true; }); };
    var slug = hosts[0].getAttribute('data-slug') || (spec && spec.name) || studyName() || '';
    Promise.all([
      _reportLint().catch(function () { return { findings: [] }; }),
      fetch(_assuranceUrl('study-rigor', slug), { headers: { Accept: 'application/json' } })
        .then(function (r) { return r.json(); }).catch(function () { return {}; })
    ]).then(function (res) {
      var lint = res[0] || {}; var rigor = res[1] || {};
      var items = [];
      (lint.findings || []).filter(function (f) { return (f.study || '') === slug; }).forEach(function (f) {
        var sev = f.severity || 'info';
        items.push({ rank: sev === 'error' ? 0 : (sev === 'warning' ? 1 : 2), sev: sev,
          source: 'readiness', label: f.message || '', fix: f.fix || f.hint || f.suggestion || '', field: f.field_path || '' });
      });
      (rigor.dimensions || []).forEach(function (d) {
        if (String(d.severity || '').toLowerCase() !== 'gap') return;
        items.push({ rank: 0, sev: 'gap', source: 'rigor',
          label: (d.label || d.id || ''), fix: d.detail || '', field: '' });
      });
      if (!items.length) {
        setAll('<div style="display:flex;align-items:center;gap:8px;padding:10px 13px;border:1px solid #bbf7d0;'
          + 'background:var(--ok-bg, #f0fdf4);border-radius:8px;font-size:0.9em;color:var(--ok-fg, #166534)">'
          + '<strong>✓ Nothing to close</strong><span>No readiness gaps or rigor gaps — this study is review-ready.</span></div>');
        return;
      }
      items.sort(function (a, b) { return a.rank - b.rank; });
      var toClose = items.filter(function (i) { return i.rank < 2; }).length;
      var notes = items.length - toClose;
      var sevDot = function (i) {
        return (i.sev === 'error' || i.sev === 'gap') ? 'var(--err-fg, #dc2626)'
          : (i.sev === 'warning' ? '#f59e0b' : 'var(--info-fg, #3b82f6)');
      };
      var srcTag = function (i) {
        return '<code style="font-size:0.72em;color:var(--text-muted, #94a3b8)">' + _esc(i.source)
          + (i.sev === 'gap' ? '·gap' : (i.sev === 'error' ? '·error' : (i.sev === 'warning' ? '·warn' : '·note'))) + '</code>';
      };
      var rows = items.map(function (i) {
        var loc = i.field ? ' <code style="font-size:0.78em;color:var(--text-muted, #94a3b8)">' + _esc(i.field) + '</code>' : '';
        return '<li style="margin-top:6px;line-height:1.4"><span style="color:' + sevDot(i) + ';font-weight:700">●</span> '
          + srcTag(i) + ' ' + _esc(i.label) + loc
          + (i.fix ? '<div class="muted" style="margin:2px 0 0 18px;font-size:0.92em">→ ' + _esc(i.fix) + '</div>' : '')
          + '</li>';
      }).join('');
      var copyText = '[study ' + slug + '] Close these ' + toClose + ' audit item'
        + (toClose === 1 ? '' : 's') + ':\n'
        + items.map(function (i, n) {
            return (n + 1) + '. [' + i.source + '/' + i.sev + '] ' + i.label
              + (i.field ? ' (' + i.field + ')' : '') + (i.fix ? '\n   fix: ' + i.fix : '');
          }).join('\n');
      var headColor = items.some(function (i) { return i.sev === 'error' || i.sev === 'gap'; })
        ? 'var(--err-fg, #dc2626)' : 'var(--warn-fg, #92400e)';
      var countBits = [];
      if (toClose) countBits.push(toClose + ' to close');
      if (notes) countBits.push(notes + ' note' + (notes === 1 ? '' : 's'));
      setAll(
        '<div style="border:1px solid var(--warn-border, #fde68a);background:var(--warn-bg, #fffbeb);border-radius:8px;padding:12px 14px">'
        + '<details' + (toClose <= 3 ? ' open' : '') + '>'
        + '<summary style="display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;cursor:pointer">'
        + '<strong style="color:' + headColor + ';font-size:1.02em">⚑ What to close</strong>'
        + '<span class="muted" style="font-size:0.82em">' + _esc(countBits.join(' · ')) + '</span>'
        + '<button type="button" class="audit-copy-gaps" title="Copy the queue as a prompt an agent can act on" '
        + 'style="margin-left:auto;font-size:0.8em;padding:2px 9px;border:1px solid var(--border, #cbd5e1);'
        + 'border-radius:6px;background:var(--surface, #fff);cursor:pointer">⧉ Copy for agent</button>'
        + '</summary>'
        + '<div class="muted" style="margin:2px 0 0;font-size:0.78em">readiness gaps (report linter) + rigor gaps (scorecard) — the actionable items, ranked</div>'
        + '<ul style="margin:6px 0 0;padding:0;list-style:none">' + rows + '</ul>'
        + '</details></div>');
      hosts.forEach(function (h) {
        var btn = h.querySelector('.audit-copy-gaps');
        if (!btn) return;
        btn.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var done = function () { var o = btn.textContent; btn.textContent = '✓ Copied'; setTimeout(function () { btn.textContent = o; }, 1200); };
          if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(copyText).then(done).catch(done); else done();
        });
      });
    }).catch(function () { /* allow retry on next tab open */ });
  }
  window._renderAuditActionQueue = _renderAuditActionQueue;

  function _loadAudit(spec) {
    _renderAuditStatusStrip(spec);
    _renderAuditActionQueue(spec);
    _loadAuditSufficiency(spec);
    _loadQualityChecks(spec);
    _loadReproducibilityChecks(spec);
    _loadAuditSourcing(spec);
  }
  window._loadAudit = _loadAudit;

  // (The typed-interface contract table used to render here too; it was a
  // duplicate of the Model tab's and now lives in Model only.)

  // ── Build tab (Assurance) — model-build loop provenance ──────────────────
  // GET /api/study-loop-state?study=<slug> → viva_superpowers.loop_state
  // reading .pbg/loop/<study>.json (spec §3.8,
  // lib.loop_provenance_views.build_study_loop_state). Was the pass earned
  // honestly? Locked-tests hash, the reopen trail, iteration history,
  // current state. GRACEFUL empty state (`present: false`) when a study was
  // never run through /viva:model-build — the common case, not an error.
  var _BUILD_STATE_COLORS = {
    DONE: { bg: '#d1fae5', fg: '#065f46' },
    GIVE_UP: { bg: 'var(--err-bg, #fee2e2)', fg: 'var(--err-fg, #991b1b)' }
  };

  // verdict → colors for per-test margin cells (matches the audit-panel vocabulary)
  var _LOOP_VERDICT_COLORS = {
    within_tol: { bg: '#d1fae5', fg: '#065f46' },
    drift: { bg: 'var(--warn-bg, #fef3c7)', fg: 'var(--warn-fg, #92400e)' },
    mismatch: { bg: 'var(--err-bg, #fee2e2)', fg: 'var(--err-fg, #991b1b)' }
  };

  // The integrity ribbon — the honesty guarantees at a glance.
  function _buildIntegrityRibbon(state) {
    var e = escapeHtmlForTests;
    var budget = state.budget || {};
    var prereg = state.prereg_record || {};
    var priorHashes = prereg.prior_hashes || [];
    var rb = function (label, val, ok) {
      return '<span style="font-family:ui-monospace,Menlo,monospace;font-size:0.72rem;padding:3px 9px;'
        + 'border-radius:8px;border:1px solid var(--border, #e2e8f0);background:var(--card, #fff);color:var(--text-muted, #64748b)">' + e(label)
        + ' <strong style="color:' + (ok ? 'var(--ok-fg, #059669)' : 'var(--text, #0f172a)') + '">' + e(val) + '</strong></span>';
    };
    var reopens = state.reopen_count != null ? state.reopen_count : 0;
    return '<div style="display:flex;flex-wrap:wrap;gap:7px;margin-top:10px">'
      + rb('state', state.state || '?', state.state === 'DONE')
      + rb('edits', (budget.spent != null ? budget.spent : 0) + ' / ' + (budget.max_iterations != null ? budget.max_iterations : '—'), false)
      + rb('reopens', reopens, reopens === 0)
      + (priorHashes.length ? rb('prior hashes', priorHashes.length, false) : '')
      + '<span style="font-family:ui-monospace,Menlo,monospace;font-size:0.72rem;padding:3px 9px;border-radius:8px;'
      + 'border:1px solid var(--border, #e2e8f0);background:var(--card, #fff);color:var(--text-muted, #64748b)" title="locked-tests hash">'
      + e((state.locked_tests_hash || 'not locked').slice(0, 20)) + '…</span></div>';
  }

  // Signed-margin matrix (rows = tests, cols = iterations) — rendered only when
  // the loop_state history carries per-test verdicts (h.tests: [{name, verdict,
  // margin}]). Older/aggregate history without that falls back to the ladder.
  function _renderMarginMatrix(history) {
    var e = escapeHtmlForTests;
    var withTests = history.filter(function (h) { return h && h.tests && h.tests.length; });
    if (!withTests.length) return null;
    var names = [];
    history.forEach(function (h) {
      (h.tests || []).forEach(function (t) { if (names.indexOf(t.name) < 0) names.push(t.name); });
    });
    var head = '<th style="text-align:left">signed margin</th>' + history.map(function (h) {
      return '<th>iter ' + e(h.iteration != null ? h.iteration : '') + '</th>';
    }).join('');
    var rows = names.map(function (nm) {
      var cells = history.map(function (h) {
        var t = (h.tests || []).filter(function (x) { return x.name === nm; })[0];
        if (!t) return '<td style="color:var(--border, #cbd5e1)">—</td>';
        var c = _LOOP_VERDICT_COLORS[t.verdict] || { bg: 'var(--subtle, #f8fafc)', fg: 'var(--text-muted, #64748b)' };
        var m = (t.margin == null) ? '—' : (t.margin >= 0 ? '+' : '') + Number(t.margin).toFixed(2);
        return '<td style="background:' + c.bg + ';color:' + c.fg + ';font-family:ui-monospace,Menlo,monospace">' + e(m) + '</td>';
      }).join('');
      return '<tr><td style="text-align:left;font-weight:600">' + e(nm) + '</td>' + cells + '</tr>';
    }).join('');
    return '<div style="margin-top:12px"><strong style="font-size:0.9em">Iteration trajectory</strong>'
      + '<div style="overflow-x:auto;border:1px solid var(--border, #e2e8f0);border-radius:10px;margin-top:6px">'
      + '<table style="border-collapse:collapse;width:100%;font-size:0.78rem;text-align:center">'
      + '<thead><tr>' + head + '</tr></thead><tbody>' + rows + '</tbody></table></div>'
      + '<p class="muted" style="font-size:0.78rem;margin:6px 0 0">Each cell is the real signed margin to the band edge; green→met, red→missed. Read a row to watch one test converge.</p></div>';
  }

  // Fallback ladder — one row per iteration with the edit, gate, and the actual
  // margin-delta values (not just a count).
  function _renderIterationLadder(history) {
    var e = escapeHtmlForTests;
    var rows = history.map(function (h) {
      var md = (h && h.margin_deltas) || {};
      var deltas = Object.keys(md).map(function (k) {
        var v = md[k]; var s = (typeof v === 'number') ? (v >= 0 ? '+' : '') + v.toFixed(2) : v;
        return '<code style="font-size:0.75rem;background:var(--chip, #f1f5f9);padding:1px 5px;border-radius:4px;margin-right:4px">' + e(k) + ' ' + e(s) + '</code>';
      }).join('');
      var g = _LOOP_VERDICT_COLORS[(h && h.gate) === 'pass' ? 'within_tol' : (h && h.gate) === 'warn' ? 'drift' : 'mismatch'] || { bg: 'var(--chip, #f1f5f9)', fg: 'var(--text-muted, #475569)' };
      return '<li style="padding:8px 0;border-top:1px solid var(--chip, #f1f5f9);font-size:0.86em">'
        + '<span style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
        + '<strong>iter ' + e((h && h.iteration) != null ? h.iteration : '') + '</strong>'
        + '<span>' + e((h && h.edit) || '') + (h && h.target ? ' &rarr; <code>' + e(h.target) + '</code>' : '') + '</span>'
        + '<span class="outcome-chip" style="margin-left:auto;font-size:0.72rem;font-weight:600;padding:2px 8px;border-radius:9999px;background:' + g.bg + ';color:' + g.fg + '">gate: ' + e((h && h.gate) || '?') + '</span></span>'
        + (deltas ? '<div style="margin-top:5px">' + deltas + '</div>' : '')
        + '</li>';
    }).join('');
    return '<div style="margin-top:12px"><strong style="font-size:0.9em">Iteration trajectory</strong>'
      + '<ul style="list-style:none;padding-left:0;margin:6px 0 0 0">' + rows + '</ul></div>';
  }

  function _buildPanelHtml(state) {
    var e = escapeHtmlForTests;
    if (!state || !state.present) {
      // Directly-authored studies have no loop artifact (.pbg/loop/<study>.json
      // is written only by /viva:model-build). Explain that plainly and point to
      // where the model + its bar actually live, instead of a bare dead-end.
      return '<div class="empty-message">'
        + '<p>This model was <strong>authored directly</strong> — wrapped and composed via '
        + '<code>/viva:model</code> — not iterated through the <code>/viva:model-build</code> loop '
        + 'that records a draft → frozen-tests → iteration trajectory. There is no loop '
        + 'provenance to show here.</p>'
        + '<p style="margin-top:8px">See <strong>Model</strong> for the composite structure and '
        + '<strong>Tests</strong> for the behavior tests this model has to clear.</p>'
        + '</div>';
    }
    var history = state.history || [];
    var sc = _BUILD_STATE_COLORS[state.state] || { bg: 'var(--chip, #f1f5f9)', fg: 'var(--text-muted, #475569)' };
    // header + state chip
    var html = '<div class="check-group-header" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
      + '<strong>Was it earned?</strong> <span class="muted" style="font-size:0.85em">the model-building loop &mdash; '
      + '<code>viva_superpowers.loop_state</code></span>'
      + '<span class="outcome-chip" style="margin-left:auto;font-size:0.78em;font-weight:600;padding:2px 9px;'
      + 'border-radius:9999px;background:' + sc.bg + ';color:' + sc.fg + '">' + e(state.state || '?') + '</span></div>';
    // the contract line
    html += '<div style="margin-top:8px;font-size:0.9em"><strong>Question:</strong> ' + e(state.question || '—') + '</div>';
    // the integrity ribbon
    html += _buildIntegrityRibbon(state);
    // result / honest give-up
    if (state.state === 'GIVE_UP') {
      html += '<div style="margin-top:12px;padding:10px 12px;border-radius:8px;background:' + sc.bg
        + ';color:' + sc.fg + ';border:1px solid rgba(153,27,27,0.25);font-size:0.9em">'
        + '<strong>Honest give-up:</strong> ' + e(state.give_up_reason || 'the loop stopped without a pass rather than fake one')
        + '</div>';
    } else if (state.state === 'DONE') {
      html += '<div style="margin-top:12px;padding:10px 12px;border-radius:8px;background:' + sc.bg
        + ';color:' + sc.fg + ';border:1px solid rgba(6,95,70,0.2);font-size:0.9em">'
        + '<strong>Done &mdash; the tests passed, honestly:</strong> the locked tests were never weakened '
        + '(' + e(state.reopen_count != null ? state.reopen_count : 0) + ' reopens), and the pass was earned by editing the model.</div>';
    }
    // the iteration trajectory — matrix when per-test verdicts are present, else ladder
    if (history.length) {
      html += _renderMarginMatrix(history) || _renderIterationLadder(history);
    }
    // Agent notes + conversation — the loop's running commentary, rendered only
    // when the loop recorded it (viva_superpowers.loop_state).
    html += _renderBuildNotes(state);
    return html;
  }

  // Agent notes (free text / list) + the build conversation (role-tagged turns),
  // surfaced when the loop artifact carries them. Absent → renders nothing.
  function _renderBuildNotes(state) {
    var e = escapeHtmlForTests;
    var out = '';
    var notes = state && state.notes;
    if (notes) {
      var txt = Array.isArray(notes) ? notes.join('\n') : String(notes);
      out += '<div style="margin-top:14px"><strong style="font-size:0.9em">Agent notes</strong>'
        + '<div style="margin-top:4px;font-size:0.86em;white-space:pre-wrap;color:var(--text-muted, #475569)">' + e(txt) + '</div></div>';
    }
    var conv = state && state.conversation;
    if (Array.isArray(conv) && conv.length) {
      var turns = conv.map(function (m) {
        var role = (m && m.role) ? m.role : '';
        var text = (m && (m.text || m.content)) ? (m.text || m.content) : (typeof m === 'string' ? m : '');
        return '<li style="padding:6px 0;border-top:1px solid var(--chip, #f1f5f9);font-size:0.85em">'
          + (role ? '<strong>' + e(role) + ':</strong> ' : '') + e(text) + '</li>';
      }).join('');
      out += '<details style="margin-top:12px"><summary class="muted" style="cursor:pointer;font-size:0.88em">'
        + 'Build conversation (' + conv.length + ')</summary>'
        + '<ul style="list-style:none;padding-left:0;margin:6px 0 0">' + turns + '</ul></details>';
    }
    return out;
  }

  var _buildLoaded = false;
  function _loadBuild(spec) {
    var host = document.getElementById('build-loop-state');
    if (!host) return;
    if (_buildLoaded) return;
    _buildLoaded = true;
    var slug = (spec && spec.name) || studyName();
    if (!slug) {
      host.innerHTML = '<p class="empty-message">unavailable(no study slug)</p>';
      return;
    }
    fetch(_assuranceUrl('study-loop-state', slug), { headers: { Accept: 'application/json' } })
      .then(function(r) {
        return r.json().then(function(j) { return { ok: r.ok, status: r.status, json: j }; })
          .catch(function() { return { ok: r.ok, status: r.status, json: null }; });
      })
      .then(function(res) {
        var payload = res.json;
        if (!res.ok) {
          payload = { present: false, reason: (payload && payload.error) || ('HTTP ' + res.status) };
        }
        host.innerHTML = _buildPanelHtml(payload);
      })
      .catch(function() {
        host.innerHTML = '<p class="empty-message">unavailable(request failed)</p>';
      });
  }
  window._loadBuild = _loadBuild;

  // "N/M gates passed" score line ONLY. Every declared behavior test (kind:
  // behavioral or report_card) is a gate; the aggregate count comes from
  // spec.outcome_rollup (falling back to spec.latest_outcomes) so it can't
  // drift from the per-gate detail. The per-gate detail itself renders ONCE,
  // below, in the behavioral-tests list (#tests-list, server-rendered from
  // the same source) — this strip must not re-list the gates (Fable §4.6:
  // "one score line + one list", not the gate set rendered twice).
  function _renderTestsGateSummary(spec) {
    var host = document.getElementById('tests-gate-summary');
    if (!host) return;
    var tests = (spec && (spec.behavior_tests || spec.expected_behavior || spec.tests)) || [];
    var outcomes = (spec && spec.latest_outcomes) || {};
    var roll = (spec && spec.outcome_rollup) || null;

    if (!tests.length) {
      host.innerHTML = '<p class="empty-message">No gates declared for this study yet.</p>';
      return;
    }

    var passed = roll ? (roll.PASS || 0) : 0;
    var total = roll ? (roll.total || tests.length) : tests.length;
    if (!roll) {
      tests.forEach(function (t) {
        var o = t && t.name ? outcomes[t.name] : null;
        // Control-aware: a negative control counts as passed when it FAILED as
        // designed (#2092).
        if (o && _effectiveResult(t, o.result) === 'PASS') passed++;
      });
    }

    var e = escapeHtmlForTests;
    var html = '<div style="font-weight:600">' + passed + '/' + total + ' gates passed</div>'
      + _auditExplain('gates');

    // Task 4.2 (fixed): tie Tests to the Decision — a short line naming the
    // pipeline_gate's proceed condition and the SAME 3-state gate status
    // (pass/warn/fail) as the severity-gate badge in loadTestsTab, via the
    // shared _gateStatusInfo — so this line can never contradict that badge
    // (a `warn` study used to show green "gate passes" here while the badge
    // showed amber "gate: warn"). Omitted when the study declares no
    // pipeline_gate (older specs / studies with no downstream dependent).
    var pg = spec && spec.pipeline_gate;
    if (pg && pg.proceed_condition) {
      var cond = String(pg.proceed_condition);
      if (cond.length > 140) cond = cond.slice(0, 137) + '…';
      var gateStatus = spec && spec.gate && spec.gate.status;
      var gi = gateStatus ? _gateStatusInfo(gateStatus) : null;
      html += '<div class="muted" style="margin-top:4px;font-size:0.85em">'
        + 'Decision: proceed when <em>' + e(cond) + '</em> — '
        + (gi
            ? '<span style="color:' + gi[0] + ';font-weight:600">' + e(gi[2]) + '</span>'
            : '<span class="muted">gate not yet evaluated</span>')
        + '</div>';
    }
    host.innerHTML = html;
  }

  // Gate status (spec.gate.status: pass/warn/fail) → [color, badge label,
  // decision-line label] — the SINGLE source both the severity-gate badge
  // (loadTestsTab) and the tab-header Decision line (_renderTestsGateSummary,
  // above) read, so the two can never disagree about the same gate.
  var _GATE_STATUS_GL = {
    pass: ['#16a34a', '✓ gate: pass', 'gate passes'],
    warn: ['#d97706', '≈ gate: warn', 'gate: warn — proceed with caution'],
    fail: ['#dc2626', '✗ gate: fail', 'gate fails']
  };
  function _gateStatusInfo(status) {
    return _GATE_STATUS_GL[status] || ['#64748b', 'gate: ' + status, 'gate: ' + status];
  }

  // Verdict-chip vocabulary for a test's graded axis (outcome.axis.verdict) —
  // wording distinct from the report-card pill (_rcPill) since a test card
  // reads as a sentence ("within tolerance") rather than a table cell, but
  // reuses _RC_GL's colours so a test card and a report-card axis row stay
  // visually consistent across the tab.
  var _TEST_VERDICT_LABEL = {
    within_tol: '✓ within tolerance',
    drift: '≈ drift',
    mismatch: '✗ mismatch',
    ungraded: 'pending'
  };

  // PASS/FAIL/SKIP/PARTIAL pill colours — mirrors the server-rendered
  // _pill_bg/_pill_fg/_pill_text mapping in study-detail.html (kept in sync
  // by hand; both read the same closed result vocabulary).
  var _TEST_RESULT_PILL = {
    PASS: ['#d1fae5', '#065f46', '✓ PASS'],
    FAIL: ['var(--err-bg, #fee2e2)', 'var(--err-fg, #991b1b)', '✗ FAIL'],
    SKIP: ['var(--warn-bg, #fef3c7)', 'var(--warn-fg, #92400e)', '⏭ SKIP'],
    PARTIAL: ['var(--warn-border, #fde68a)', 'var(--warn-fg, #92400e)', '◐ PARTIAL']
  };

  // A negative/diagnostic control is DESIGNED to fail: its FAIL is the desired
  // behaviour. Mirrors discovery_engine.study.verdict.is_expected_fail (and
  // lib/gate_rigor) — a test with expected_result: fail/failed, classification:
  // diagnostic, or control: negative. (#2092)
  function _isExpectedFail(test) {
    if (!test || typeof test !== 'object') return false;
    var er = String(test.expected_result || '').trim().toLowerCase();
    if (er === 'fail' || er === 'failed') return true;
    if (String(test.classification || '').trim().toLowerCase() === 'diagnostic') return true;
    if (String(test.control || '').trim().toLowerCase() === 'negative') return true;
    return false;
  }

  // The result pill for a test, control-aware. For a control, a FAIL reads amber
  // "EXPECTED FAIL" (it behaved) and a PASS reads red "UNEXPECTED PASS" (it did
  // not discriminate) — matching lib/behavior_test_card._result_pill, so the
  // Tests tab never shows a behaving control as a plain red FAIL.
  function _testResultPill(test, result) {
    var res = String(result || '').toUpperCase();
    if (_isExpectedFail(test)) {
      if (res === 'FAIL') return ['var(--warn-bg, #fef3c7)', 'var(--warn-fg, #92400e)', '✓ EXPECTED FAIL'];
      if (res === 'PASS') return ['var(--err-bg, #fee2e2)', 'var(--err-fg, #991b1b)', '✗ UNEXPECTED PASS'];
      if (_TEST_RESULT_PILL[res]) return [_TEST_RESULT_PILL[res][0], _TEST_RESULT_PILL[res][1], 'EXPECTED FAIL · ' + res];
    }
    return _TEST_RESULT_PILL[res] || null;
  }

  // The result that counts toward pass/fail for a test, control-aware: a
  // control's FAIL counts as PASS, its PASS counts as FAIL. (#2092)
  function _effectiveResult(test, result) {
    var res = String(result || '').toUpperCase();
    if (_isExpectedFail(test)) {
      if (res === 'FAIL') return 'PASS';
      if (res === 'PASS') return 'FAIL';
    }
    return res;
  }

  // Classification badge tint — mirrors the four-way border colour the
  // server template already uses for the <li> left border (primary/
  // supporting/diagnostic/regression), plus "secondary" (the DATA CONTRACT's
  // spelling for this task) mapped onto the same blue as "supporting".
  var _CLASS_BADGE = {
    primary: ['#d1fae5', '#065f46'],
    secondary: ['var(--info-bg, #dbeafe)', '#1e3a8a'],
    supporting: ['var(--info-bg, #dbeafe)', '#1e3a8a'],
    diagnostic: ['var(--warn-bg, #fef3c7)', 'var(--warn-fg, #92400e)'],
    regression: ['var(--chip, #f1f5f9)', 'var(--text-muted, #475569)']
  };

  // Format a number for display: integers print bare, everything else is
  // rounded to 4 significant figures with trailing zeros trimmed. Pure
  // display helper — never used for grading.
  function _fmtNum(n) {
    if (typeof n !== 'number' || !isFinite(n)) return String(n);
    if (n % 1 === 0) return String(n);
    var s = n.toPrecision(4);
    if (s.indexOf('e') === -1 && s.indexOf('.') !== -1) {
      s = s.replace(/0+$/, '').replace(/\.$/, '');
    }
    return s;
  }

  // Render a study.yaml `pass_if` block as a human sentence fragment
  // ("expected within [0.7, 1.0]", "expected ≤ 10", "expected ≈ 5 (±10%)"…).
  // Covers the closed op vocabulary study_evaluator._expected_from_pass_if
  // grades (range/band, comparators + synonyms, ==/tolerance, predicate) —
  // mirrored here for display only; grading itself stays server-side.
  function _humanPassIf(passIf) {
    if (!passIf || typeof passIf !== 'object') return '';
    var op = String(passIf.op || passIf.operator || '').trim();
    var num = function (k) { var v = passIf[k]; return (typeof v === 'number') ? v : null; };
    var lo = num('low') != null ? num('low') : num('lo');
    var hi = num('high') != null ? num('high') : num('hi');
    if (lo != null && hi != null) {
      return 'expected within [' + _fmtNum(lo) + ', ' + _fmtNum(hi) + ']';
    }
    var target = num('value');
    if (target == null) target = num('target');
    if (target == null) target = num('threshold');
    var tol = num('tolerance');
    var tolf = num('tolerance_fraction');
    if (['<=', 'max_le', 'at_most', 'less-than-or-equal'].indexOf(op) !== -1 && target != null) {
      return 'expected ≤ ' + _fmtNum(target);
    }
    if (['<', 'max_lt', 'less-than'].indexOf(op) !== -1 && target != null) {
      return 'expected < ' + _fmtNum(target);
    }
    if (['>=', 'min_ge', 'at_least', 'greater-than-or-equal', 'greater-than'].indexOf(op) !== -1 && target != null) {
      return 'expected ≥ ' + _fmtNum(target);
    }
    if (['>', 'min_gt'].indexOf(op) !== -1 && target != null) {
      return 'expected > ' + _fmtNum(target);
    }
    if (['==', 'eq', 'equals'].indexOf(op) !== -1 && target != null) {
      if (tolf != null) return 'expected ≈ ' + _fmtNum(target) + ' (±' + (tolf * 100).toFixed(0) + '%)';
      if (tol != null) return 'expected ≈ ' + _fmtNum(target) + ' (±' + _fmtNum(tol) + ')';
      return 'expected = ' + _fmtNum(target);
    }
    if (passIf.statement) return 'expected ' + String(passIf.statement);
    if (op) return 'expected ' + op + (target != null ? ' ' + _fmtNum(target) : '');
    return '';
  }

  // Meter-normalized margin bar for a test report card: a track with the
  // pass boundary fixed at 50% and a fill to axis.meter (already computed by
  // test_contract.check() to be scale-normalized into [0,1], 0.5 = boundary
  // — see viva_superpowers/test_contract.py _meter/check). Ported from the
  // server-side reference renderer vivarium_workbench/lib/behavior_test_card.py
  // _margin_bar_html so the client and the (behavior-tests card's) server
  // rendering agree pixel-for-pixel on what the bar means. Colored by
  // axis.verdict via _RC_GL (same palette used everywhere else on this tab).
  // Returns '' when axis carries no numeric meter — never guesses from
  // margin, which is a different, unnormalized quantity.
  function _meterBar(axis) {
    if (!axis || typeof axis.meter !== 'number' || !isFinite(axis.meter)) return '';
    var pct = Math.max(0, Math.min(1, axis.meter)) * 100;
    var color = (_RC_GL[axis.verdict] || _RC_GL.ungraded)[0];
    var left, width;
    if (pct >= 50) { left = 50; width = pct - 50; } else { left = pct; width = 50 - pct; }
    width = Math.max(width, 1.5);
    var marginLabel = '';
    if (typeof axis.margin === 'number' && isFinite(axis.margin)) {
      marginLabel = '<span style="color:var(--text-muted, #475569);font-size:0.82em;font-variant-numeric:tabular-nums">'
        + 'Δ-to-pass ' + (axis.margin >= 0 ? '+' : '') + axis.margin.toPrecision(3)
        + (axis.severity ? ' · ' + escapeHtmlForTests(String(axis.severity)) : '') + '</span>';
    }
    return '<div style="display:flex;align-items:center;gap:8px;margin-top:8px">'
      + '<div style="position:relative;height:9px;flex:1;max-width:220px;background:var(--subtle, #eef2f7);'
        + 'border-radius:5px" title="pass boundary at centre">'
      + '<div style="position:absolute;left:50%;top:-2px;bottom:-2px;width:1px;background:var(--text-muted, #94a3b8)"></div>'
      + '<div style="position:absolute;left:' + left.toFixed(1) + '%;width:' + width.toFixed(1) + '%;'
        + 'top:0;bottom:0;background:' + color + ';border-radius:5px;opacity:0.85"></div>'
      + '</div>' + marginLabel + '</div>';
  }

  // Statuses that count as "completed" for canonical-run selection — mirrors
  // viva_workspace.outcomes._COMPLETE exactly.
  var _COMPLETE_RUN_STATUSES = { complete: 1, completed: 1, ran: 1, done: 1 };

  // The canonical run: an explicit canonical:true run (last one wins), else
  // the newest COMPLETED run by timestamp, else the last run, else null.
  // Ported verbatim from viva_workspace.outcomes.canonical_run — the SAME
  // selection spec.latest_outcomes (and so every test card's outcome) is
  // built from server-side, so the footer run link always points at the run
  // that actually produced the shown value (fix for a prior version that
  // picked the array-LAST run merely containing this test's outcome, which
  // can be a different run than the canonical one).
  function _canonicalRunForLink() {
    var runs = ((window._study && window._study.runs) || []).filter(function (r) {
      return r && typeof r === 'object';
    });
    if (!runs.length) return null;
    var flagged = runs.filter(function (r) { return r.canonical === true; });
    if (flagged.length) return flagged[flagged.length - 1];
    var completed = runs.filter(function (r) {
      return !!_COMPLETE_RUN_STATUSES[String(r.status || '').toLowerCase()];
    });
    if (completed.length) {
      return completed.reduce(function (best, r) {
        return (String(r.timestamp || '') > String(best.timestamp || '')) ? r : best;
      }, completed[0]);
    }
    return runs[runs.length - 1];
  }

  // Task 4.2: the redesigned per-test report card — the single, self-
  // contained rendering of one declared behavior test over its already-
  // graded outcome. Replaces the plain server-rendered body of each
  // #bt-<name> <li> (report_card-kind rows are untouched — they keep their
  // own inline _renderRichReportCard expander). Escapes all interpolated
  // text via escapeHtmlForTests; reuses _marginBar (margin-bar styling),
  // _changeBadge (since-last-run badge) and _RC_GL (verdict colours) rather
  // than re-deriving any of that.
  function _renderTestReportCard(test, outcome, diff) {
    var e = escapeHtmlForTests;
    test = test || {};
    var name = test.name || '(unnamed)';
    var cls = test.classification || 'unclassified';
    var clsColor = _CLASS_BADGE[cls] || ['var(--chip, #f1f5f9)', 'var(--text-muted, #475569)'];
    var axis = (outcome && outcome.axis && typeof outcome.axis === 'object') ? outcome.axis : null;
    var vKey = (axis && axis.verdict) || 'ungraded';
    var vColor = (_RC_GL[vKey] || _RC_GL.ungraded)[0];
    var vLabel = _TEST_VERDICT_LABEL[vKey] || _TEST_VERDICT_LABEL.ungraded;
    var resPill = outcome && _testResultPill(test, outcome.result);

    // 1. Header — name · classification badge · verdict chip · result pill.
    var header = '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">'
      + '<strong style="font-size:0.95em;color:var(--text, #111827)">' + e(name) + '</strong>'
      + '<span style="font-size:0.7em;font-weight:600;padding:2px 9px;border-radius:9999px;'
        + 'background:' + clsColor[0] + ';color:' + clsColor[1] + '">' + e(cls) + '</span>'
      + '<span style="font-size:0.72em;font-family:monospace;padding:2px 10px;border-radius:9999px;'
        + 'background:' + vColor + ';color:#fff">' + e(vLabel) + '</span>'
      + (resPill
          ? '<span style="font-size:0.72em;font-family:monospace;padding:2px 9px;border-radius:9999px;'
            + 'background:' + resPill[0] + ';color:' + resPill[1] + '">' + e(resPill[2]) + '</span>'
          : '')
      + (test.requires_simulation
          ? '<span class="muted" style="font-size:0.72em;margin-left:auto">requires: <code>'
            + e(String(test.requires_simulation)) + '</code></span>'
          : '')
      + '</div>';

    // 2. What it checks.
    var whatItChecks = test.description
      ? '<div style="margin-top:6px;font-size:0.92em;color:var(--text-muted, #334155)">' + e(String(test.description)) + '</div>'
      : '';

    // 3. Band + measured — carry the test's declared UNITS onto both the
    // expected range and the measured value so the card reads as a quantity
    // (e.g. "expected within [40, 91] °C · measured: 59 °C"), not a bare number.
    var passIf = test.pass_if || test.expect || null;
    var units = (test.units != null && String(test.units).trim()) ? String(test.units).trim() : '';
    var dimless = (units === '' || units === 'dimensionless' || units === '1');
    var uSuffix = dimless ? '' : (' ' + units);
    var bandText = _humanPassIf(passIf);
    if (bandText && uSuffix) bandText += uSuffix;
    var mv = outcome ? outcome.measured_value : null;
    var mvText;
    if (mv == null) mvText = '—  (not yet graded)';
    else if (typeof mv === 'number') mvText = _fmtNum(mv) + uSuffix;
    else if (typeof mv === 'object') { try { mvText = JSON.stringify(mv); } catch (err) { mvText = String(mv); } }
    else mvText = String(mv);
    var unitTag = (units && dimless)
      ? ' <span class="muted" style="font-size:0.9em">· ' + e(units) + '</span>' : '';
    var bandLine = '<div style="margin-top:8px;font-size:0.85em;color:var(--text-muted, #475569)">'
      + (bandText ? e(bandText) : '<span class="muted">no pass_if band declared</span>')
      + ' <span style="margin-left:10px"><strong>measured:</strong> ' + e(mvText) + '</span>'
      + unitTag
      + '</div>';

    // 4. Margin bar — fixed: this MUST read axis.meter (check() already
    // scale-normalizes it to [0,1], boundary at 0.5), NOT axis.margin (a
    // raw, unnormalized signed value in the test's own physical units —
    // clamping that straight to [-1,1] saturates or vanishes the bar for
    // most real tests). _marginBar(axis) reads .margin and is the wrong
    // helper here; _meterBar(axis) below ports the correct reference
    // renderer (vivarium_workbench/lib/behavior_test_card.py's
    // _margin_bar_html) to JS. Omits gracefully when axis.meter is absent.
    var marginBarHtml = _meterBar(axis);

    // 5. Evidence — basis + cites/calibration_anchor (checked on pass_if
    // first per the DATA CONTRACT, falling back to the older top-level
    // b.cites/b.calibration_anchor spelling for older specs).
    var prov = (passIf && passIf.provenance) || {};
    var cites = (passIf && passIf.cites) || test.cites || [];
    var anchor = (passIf && passIf.calibration_anchor) || test.calibration_anchor || null;
    var evidenceBits = [];
    var basisNote = prov.note || test.band_basis || null;
    if (basisNote) evidenceBits.push('<span class="muted">basis:</span> ' + e(String(basisNote)));
    if (Array.isArray(cites) && cites.length) {
      evidenceBits.push('<span class="muted">cites:</span> ' + e(cites.join('; ')));
    }
    if (anchor) {
      var anchorText = (typeof anchor === 'string') ? anchor : JSON.stringify(anchor);
      evidenceBits.push('<span class="muted">calibration anchor:</span> ' + e(anchorText));
    }
    var evidence = evidenceBits.length
      ? '<div style="margin-top:8px;font-size:0.82em;color:var(--text-muted, #475569);padding:6px 8px;'
        + 'background:var(--subtle, #f8fafc);border:1px solid var(--border, #e2e8f0);border-radius:4px">'
        + evidenceBits.join('<br>') + '</div>'
      : '';

    // 6. Since last run.
    var diffLine = '';
    if (diff && diff.change) {
      var badge = _changeBadge(diff.change);
      if (badge) {
        var mdText = (typeof diff.margin_delta === 'number' && diff.margin_delta !== 0)
          ? ' <span class="muted" style="font-size:0.78em">(Δmargin '
            + (diff.margin_delta > 0 ? '+' : '') + diff.margin_delta.toFixed(2) + ')</span>'
          : '';
        diffLine = '<div style="margin-top:8px;font-size:0.82em">'
          + '<span class="muted">since last run:</span> ' + badge + mdText + '</div>';
      }
    }

    // 7. Footer — run link + collapsed Assertion. Fixed: attribute the link
    // to the CANONICAL run (the run latest_outcomes/this outcome actually
    // came from), not merely the array-last run that happens to mention this
    // test name — those can differ, which used to point the link at a run
    // that didn't produce the value shown above it. Only shown when there is
    // an outcome to attribute (a pending/absent test has no run to link).
    var runIdent = null;
    if (outcome) {
      var _canonRun = _canonicalRunForLink();
      runIdent = _canonRun ? (_canonRun.run_id || _canonRun.name) : null;
    }
    var runLink = runIdent
      ? '<a href="#run-' + e(runIdent) + '" onclick="_setStudyTab(\'simulate\')" style="color:var(--info-fg, #3b82f6)">'
        + 'from run ' + e(runIdent) + ' ↗</a>'
      : '<span class="muted">no run recorded yet</span>';
    var assertionRaw;
    try {
      assertionRaw = JSON.stringify({ measure: test.measure || null, pass_if: passIf || test.expect || null }, null, 2);
    } catch (err) {
      assertionRaw = String(err);
    }
    var footer = '<div style="margin-top:8px;font-size:0.82em">' + runLink + '</div>'
      + '<details style="margin-top:6px;font-size:0.82em">'
      + '<summary class="muted" style="cursor:pointer">Assertion</summary>'
      + '<pre style="background:var(--card, #fff);padding:8px;margin:4px 0 0 0;border:1px solid var(--border, #e2e8f0);'
        + 'border-radius:3px;overflow-x:auto">' + e(assertionRaw) + '</pre></details>';

    return '<div class="test-report-card" data-verdict="' + e(vKey) + '">'
      + header + whatItChecks + bandLine + marginBarHtml + evidence + diffLine + footer
      + '</div>';
  }
  window._renderTestReportCard = _renderTestReportCard;

  function loadTestsTab(spec) {
    var cfg = (spec && spec.tests) || {};
    var summary = document.getElementById('tests-summary');
    if (!summary) return;

    // Single-sourced rollup from study_spec._latest_outcomes (spec.outcome_rollup)
    // so this header can't drift from the row pills / Conclusions rollup. Older
    // specs without it fall back to re-deriving from runs[].outcomes here.
    var roll = spec && spec.outcome_rollup;
    var passed = 0, failed = 0, skipped = 0, runRefs = 0;
    if (roll && typeof roll === 'object') {
      passed = roll.PASS || 0; failed = roll.FAIL || 0; skipped = roll.SKIP || 0;
      runRefs = roll.runs || 0;
    } else {
      (spec && spec.runs || []).forEach(function(r) {
        if (!r.outcomes) return;
        runRefs++;
        Object.keys(r.outcomes).forEach(function(tname) {
          var res = (r.outcomes[tname] || {}).result;
          if (res === 'PASS') passed++;
          else if (res === 'FAIL') failed++;
          else if (res === 'SKIP') skipped++;
        });
      });
    }

    if (passed + failed + skipped > 0) {
      var lastRun = (spec.runs || [])[spec.runs.length - 1] || {};
      summary.innerHTML =
        '<span class="ok">' + passed + ' passed</span>' +
        ' / <span class="fail">' + failed + ' failed</span>' +
        ' / <span class="skip">' + skipped + ' skipped</span>' +
        ' <span class="muted">(' + runRefs + ' run' + (runRefs === 1 ? '' : 's') + ' recorded; latest: ' +
        (lastRun.started_at || '?') + ')</span>';
    } else if (cfg.last_results) {
      var lr = cfg.last_results;
      summary.innerHTML =
        '<span class="ok">' + (lr.passed || 0) + ' passed</span>' +
        ' / <span class="fail">' + (lr.failed || 0) + ' failed</span>' +
        ' / <span class="skip">' + (lr.skipped || 0) + ' skipped</span>' +
        ' <span class="muted">(' + ((lr.duration_s || 0).toFixed(2)) + 's' +
        (lr.timestamp ? ', ' + lr.timestamp : '') + ')</span>';
    } else {
      summary.textContent = 'Not run yet — click "Run tests" to grade the acceptance tests against the latest run.';
    }

    // Severity-aware study gate (spec.gate from run_dir/report.json): a single
    // pass/fail/warn badge over the graded report-card AXES — only hard-severity
    // mismatches fail; soft/drift warn; directional never gates. Distinct from
    // the per-test-outcome rollup above.
    var _gate = spec && spec.gate;
    if (_gate && _gate.status) {
      var _gc = _gateStatusInfo(_gate.status);
      var _nhard = (_gate.gated_by || []).length;
      var _glabel = _gc[1] + (_gate.status === 'fail' && _nhard
        ? ' (' + _nhard + ' hard axis' + (_nhard === 1 ? '' : 'es') + ')' : '');
      summary.insertAdjacentHTML('beforeend',
        ' <span class="study-gate-badge" data-gate="' + _gate.status +
        '" title="severity-aware gate: only hard-severity axis mismatches fail"' +
        ' style="margin-left:8px;padding:1px 7px;border-radius:9px;font-weight:600;' +
        'color:#fff;background:' + _gc[0] + '">' + _glabel + '</span>');
    }

    // --- Task 4.2: per-test report cards ---------------------------------
    // Enrich each server-rendered #bt-<name> item (behavioral-kind rows only
    // — report_card-kind rows keep their own inline _renderRichReportCard
    // expander, untouched) into the full report-card layout, single-sourced
    // from spec.latest_outcomes (the SAME canonical-run outcome the gate
    // summary/rollup above reads, so a card can't disagree with the strip)
    // and spec.test_diff.per — matched via the SAME (card, group, id) triple
    // _axisChange already uses for report-card axis rows (test_diff.per[]
    // entries are keyed on that triple, per viva_superpowers/test_diff.py;
    // matching by id alone risks attaching a same-named axis from an
    // unrelated card). A plain behavioral test carries no card/group of its
    // own, so it has no valid triple to match — the badge is then gracefully
    // omitted (see _diffForBehaviorTest) rather than guessed. Runs BEFORE the
    // legacy per-test computed-outcomes block below so that block's
    // insertAdjacentHTML('beforeend', ...) still lands after this card,
    // inside the same <li> — nothing is duplicated for studies that don't
    // populate the separate (parallel) computed_outcomes surface.
    var _btAll = (spec && (spec.behavior_tests || spec.expected_behavior)) || [];
    if (_btAll.length) {
      var _latestOutcomes = (spec && spec.latest_outcomes) || {};
      var _diffForBehaviorTest = function (t) {
        if (!t || !t.card || !t.group) return null;
        return _axisChange(t.card, t.group, t.name);
      };
      _btAll.forEach(function (t) {
        if (!t || !t.name) return;
        if ((t.kind || 'behavioral') === 'report_card') return;
        var li = document.getElementById('bt-' + t.name);
        if (!li) return;
        li.innerHTML = _renderTestReportCard(t, _latestOutcomes[t.name] || null, _diffForBehaviorTest(t));
      });
      // Grouped: primary tests first, then secondary, then everything else —
      // a DOM reorder of the existing <li> nodes (moves, doesn't recreate),
      // so #bt-<name> anchors and any bound listeners survive untouched.
      var _testsList = document.getElementById('tests-list');
      if (_testsList && _testsList.classList.contains('expected-behavior-list')) {
        var _clsOrder = { primary: 0, secondary: 1 };
        Array.prototype.slice.call(_testsList.children).sort(function (a, b) {
          var ca = a.getAttribute('data-classification') || 'unclassified';
          var cb = b.getAttribute('data-classification') || 'unclassified';
          var ra = _clsOrder.hasOwnProperty(ca) ? _clsOrder[ca] : 2;
          var rb = _clsOrder.hasOwnProperty(cb) ? _clsOrder[cb] : 2;
          return ra - rb;
        }).forEach(function (li) { _testsList.appendChild(li); });
      }
    }

    // Unify under Audit: render each behavior test's chart (source: 'live')
    // inside its own #bt-<name> card, so a test's verdict and its chart live
    // together — the Visualizations tab shows only study/author figures. Charts
    // with no image (a declared observable with no run data) carry no new signal
    // beyond the test's own verdict, so they are skipped here rather than shown
    // as empty cards.
    try {
      window.DataSource.loadStudyCharts(studyName()).then(function (d) {
        if (!d || !d.charts) return;
        d.charts.forEach(function (c) {
          if (c.source !== 'live' || !c.key) return;
          if (!(c.svg || c.img || c.iframe_url || c.srcdoc)) return;
          var li = document.getElementById('bt-' + String(c.key).replace(/^v4-/, ''));
          if (!li) return;
          var old = li.querySelector('.bt-chart');
          if (old && old.parentNode) old.parentNode.removeChild(old);  // idempotent
          var wrap = document.createElement('div');
          wrap.className = 'bt-chart';
          wrap.style.marginTop = '10px';
          wrap.innerHTML = _renderChartCard(c);
          li.appendChild(wrap);
          _wireFigureRunLinks(wrap);
        });
      }).catch(function () {});
    } catch (e) {}

    // --- Per-test code-computed outcomes (spine B3) ---------------------
    // NOTE (Task 4.2): this is a SEPARATE, parallel data surface
    // (runs[].computed_outcomes — the code-vs-authored reconciliation
    // ledger) from the graded outcomes/axis the report card above renders.
    // Kept as-is (not retired) because tests/test_spine_present_b_outcomes.py
    // asserts _renderComputedOutcomeRow and its markup are still present;
    // it only appends anything when a run actually carries computed_outcomes,
    // which the report card above does not otherwise surface.
    // Render each test's LATEST code-computed outcome (measured_value /
    // result / operator / evaluated_by) connected to the run that produced
    // it and the pass_if band it was judged against — with the code-computed
    // value visually SEPARATE from any human-authored outcome and a
    // reconcile:divergent badge when they disagree. Follows the
    // param-enforcement-banner pattern (surfaced · connected · code-vs-authored).
    // Replaces the prior aggregate-only tally (now a one-line summary header).
    //
    // perTest[name] = {computed, authored, runIdent} — last run wins.
    var perTest = {};
    var cPassed = 0, cFailed = 0, cAgent = 0;
    var cAgree = 0, cDivergent = 0, cNoAuthored = 0;
    var anyComputed = false;
    (spec && spec.runs || []).forEach(function(r) {
      var co = r.computed_outcomes;
      if (!co || typeof co !== 'object' || Array.isArray(co)) return;
      var runIdent = r.run_id || r.name || '';
      Object.keys(co).forEach(function(tname) {
        if (tname === '_status') return;
        var entry = co[tname];
        if (!entry || typeof entry !== 'object') return;
        anyComputed = true;
        var authored = (r.outcomes && typeof r.outcomes === 'object') ? r.outcomes[tname] : null;
        perTest[tname] = {computed: entry, authored: authored || null, runIdent: runIdent};
        var evaluatedBy = entry.evaluated_by || '';
        if (evaluatedBy === 'code') {
          if (entry.result === 'PASS') cPassed++;
          else if (entry.result === 'FAIL') cFailed++;
          else cAgent++;
        } else {
          cAgent++;
        }
        var reconcile = entry.reconcile || '';
        if (reconcile === 'agree') cAgree++;
        else if (reconcile === 'divergent') cDivergent++;
        else if (reconcile === 'no_authored') cNoAuthored++;
      });
    });

    if (anyComputed) {
      // One-line summary header (kept; per-test detail now lives on each row).
      var compEl = document.getElementById('tests-computed-summary');
      if (!compEl) {
        compEl = document.createElement('div');
        compEl.id = 'tests-computed-summary';
        compEl.className = 'tests-summary muted';
        summary.insertAdjacentElement('afterend', compEl);
      }
      var cHtml =
        '<span class="muted">Code-computed: </span>' +
        '<span class="ok">' + cPassed + ' passed</span>' +
        ' / <span class="fail">' + cFailed + ' failed</span>' +
        ' / <span class="muted">' + cAgent + ' agent</span>';
      if (cDivergent > 0) {
        cHtml += '  <span class="fail" style="font-weight:600">' +
          '⚠ ' + escapeHtmlForTests(String(cDivergent)) +
          ' divergent from authored</span>';
      }
      var muted = [];
      if (cAgree > 0) muted.push(escapeHtmlForTests(String(cAgree)) + ' agree');
      if (cNoAuthored > 0) muted.push(escapeHtmlForTests(String(cNoAuthored)) + ' no_authored');
      if (muted.length) {
        cHtml += ' <span class="muted">(' + muted.join(', ') + ')</span>';
      }
      compEl.innerHTML = cHtml;

      // Per-test rows: inject a computed-outcome block into each test card.
      var testByName = {};
      (spec.behavior_tests || spec.expected_behavior || []).forEach(function(t) {
        if (t && t.name) testByName[t.name] = t;
      });
      Object.keys(perTest).forEach(function(tname) {
        var li = document.getElementById('bt-' + tname);
        if (!li) return;
        if (li.querySelector('.computed-outcome-row')) return;  // idempotent
        var passIf = (testByName[tname] || {}).pass_if || (testByName[tname] || {}).expect || null;
        li.insertAdjacentHTML('beforeend',
          _renderComputedOutcomeRow(tname, perTest[tname], passIf));
      });
    }
    _fillReportCardModules(spec);
    _bindReportCardRowExpanders();
  }

  // Render one test's code-computed outcome as a styled row: the measured
  // value + result + operator + evaluated_by in a CODE-COMPUTED chip, the
  // human-authored outcome in a SEPARATE AUTHORED chip, a prominent
  // reconcile:divergent badge when they disagree, a link to the run that
  // produced the value, and the pass_if band it was judged against.
  function _renderComputedOutcomeRow(tname, info, passIf) {
    var c = info.computed || {};
    var a = info.authored || null;
    var runIdent = info.runIdent || '';
    var e = escapeHtmlForTests;
    var divergent = (c.reconcile === 'divergent');

    var mv = c.measured_value;
    var mvStr;
    if (mv == null) mvStr = '—';
    else if (typeof mv === 'object') mvStr = JSON.stringify(mv);
    else mvStr = String(mv);
    if (mvStr.length > 220) mvStr = mvStr.slice(0, 217) + '…';

    // CODE-COMPUTED chip.
    var codeBits = [];
    if (c.result != null) codeBits.push('<strong>' + e(String(c.result)) + '</strong>');
    if (c.operator) codeBits.push('op <code>' + e(String(c.operator)) + '</code>');
    codeBits.push('by <code>' + e(String(c.evaluated_by || '?')) + '</code>');
    var codeChip =
      '<span class="outcome-chip outcome-chip-computed" ' +
      'style="display:inline-block;padding:4px 8px;border-radius:4px;background:#eef2ff;' +
      'border:1px solid #c7d2fe;color:#3730a3;font-size:0.82em">' +
      '<span class="muted" style="font-size:0.85em">code computed</span> ' +
      codeBits.join(' · ') + '</span>';

    // SEPARATE AUTHORED chip (only when an authored outcome exists).
    var authoredChip = '';
    if (a && (a.result != null)) {
      authoredChip =
        ' <span class="outcome-chip outcome-chip-authored" ' +
        'style="display:inline-block;padding:4px 8px;border-radius:4px;background:var(--subtle, #f8fafc);' +
        'border:1px solid var(--border, #e2e8f0);color:var(--text-muted, #475569);font-size:0.82em">' +
        '<span class="muted" style="font-size:0.85em">authored</span> ' +
        '<strong>' + e(String(a.result)) + '</strong></span>';
    }

    var divBadge = divergent
      ? ' <span class="reconcile-divergent" ' +
        'style="display:inline-block;padding:4px 8px;border-radius:4px;background:var(--err-bg, #fee2e2);' +
        'border:1px solid #fca5a5;color:var(--err-fg, #991b1b);font-weight:600;font-size:0.82em">' +
        '⚠ reconcile: divergent</span>'
      : '';

    var runLink = runIdent
      ? '<div class="muted small" style="margin-top:4px">from run ' +
        '<a href="#run-' + e(runIdent) + '" onclick="_setStudyTab(\'simulate\')" ' +
        'style="color:var(--info-fg, #3b82f6)">' + e(runIdent) + '</a></div>'
      : '';

    var bandLine = passIf
      ? '<div class="pass_if-band muted small" style="margin-top:2px">judged against ' +
        '<code>pass_if: ' + e(JSON.stringify(passIf)) + '</code></div>'
      : '';

    var detail = (c.detail || c.reason)
      ? '<div class="muted small" style="margin-top:2px">' + e(String(c.detail || c.reason)) + '</div>'
      : '';

    return '<div class="computed-outcome-row" ' +
      'style="margin-top:6px;padding:8px 10px;background:var(--card, #fff);border:1px solid ' +
      (divergent ? '#fca5a5' : 'var(--border, #e2e8f0)') + ';border-radius:4px;font-size:0.85em">' +
      '<div><strong>measured_value:</strong> <code>' + e(mvStr) + '</code></div>' +
      '<div style="margin-top:4px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">' +
      codeChip + authoredChip + divBadge + '</div>' +
      runLink + bandLine + detail +
      '</div>';
  }

  function escapeHtmlForTests(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }

  function renderTestResults(body) {
    var list = document.getElementById('tests-list');
    if (!list) return;
    list.innerHTML = '';
    if (body.note === 'no tests directory') {
      list.innerHTML = '<li class="placeholder">No tests/ directory found in this study.</li>';
      return;
    }
    var icons = {passed: '✅', failed: '❌', skipped: '⏭'};
    (body.tests || []).forEach(function(t) {
      var li = document.createElement('li');
      li.className = 'test-row test-' + t.outcome;
      var icon = icons[t.outcome] || '•';
      var tb = t.traceback
        ? '<details><summary>detail</summary><pre>' + escapeHtmlForTests(t.traceback) + '</pre></details>'
        : '';
      var dur = t.duration
        ? '<span class="test-duration">' + (t.duration).toFixed(3) + 's</span>' : '';
      li.innerHTML =
        '<span class="test-icon">' + icon + '</span>' +
        '<code class="test-nodeid">' + escapeHtmlForTests(t.nodeid) + '</code>' +
        dur + tb;
      list.appendChild(li);
    });
    var s = body.summary || {};
    var summary = document.getElementById('tests-summary');
    if (summary) {
      summary.innerHTML =
        '<span class="ok">' + (s.passed || 0) + ' passed</span>' +
        ' / <span class="fail">' + (s.failed || 0) + ' failed</span>' +
        ' / <span class="skip">' + (s.skipped || 0) + ' skipped</span>' +
        ' <span class="muted">(' + ((s.duration_s || 0).toFixed(2)) + 's)</span>' +
        (body.note ? ' <span class="muted" style="font-style:italic">— ' + escapeHtmlForTests(body.note) + '</span>' : '');
    }
  }

  // Task 4.1: re-fetch the study spec and re-render the Tests tab from it --
  // reused after a study-grade success AND after a Tests-tab-initiated
  // baseline run completes (see _gradeAfterRunId / _pollChainProgress above).
  // Reuses window.DataSource.loadStudy (the page's existing study-reload
  // path, also used by the launch plugin) rather than a bespoke fetch.
  function _reloadStudyAndTests() {
    var slug = studyName();
    var reload = (window.DataSource && window.DataSource.loadStudy)
      ? window.DataSource.loadStudy(slug)
      : fetch('/api/study/' + encodeURIComponent(slug)).then(function(r) { return r.json(); });
    return reload.then(function(spec) {
      window._study = spec;
      _loadTestsPanel(spec);   // _renderTestsGateSummary + report cards + loadTestsTab
    }).catch(function(err) {
      alert('Reload failed: ' + (err && err.message ? err.message : err));
    });
  }
  window._reloadStudyAndTests = _reloadStudyAndTests;

  function runStudyTests() {
    var btn = document.getElementById('run-tests-btn');
    if (!btn) return;
    btn.disabled = true;
    btn.textContent = 'Grading…';
    fetch('/api/study-grade', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({study: studyName()}),
    }).then(function(resp) {
      return resp.json().then(function(d) { return {status: resp.status, body: d}; });
    }).then(function(r) {
      if (r.status !== 200) {
        alert('Grade failed: ' + (r.body && r.body.error || r.status));
        return;
      }
      if (r.body.graded) { _reloadStudyAndTests(); return; }
      // graded:false carries one of SIX reasons: no_run, run_not_found,
      // no_tests, store_unresolved, evaluator_unavailable:…, runner_error:….
      // Only no_run means "nothing to grade yet -- simulate". Every other
      // reason means a run exists but can't be graded for some OTHER cause
      // that a new simulation can't fix (missing tests, unresolved store,
      // evaluator down, etc.) -- dispatching a costly baseline there would
      // silently paper over the real problem, so just surface it.
      if (r.body.reason !== 'no_run') {
        alert('Cannot grade: ' + (r.body.reason || 'unknown') + '. No usable run to grade.');
        return;
      }
      // No run yet -- run the study's CURRENT baseline spec (its flush
      // auto-evaluates), then reload once that specific run reaches a real
      // terminal state. Returned (not fire-and-forget) so the outer chain's
      // finally-handler below waits for the dispatch itself to settle --
      // confirm dialog included -- before re-enabling the button; otherwise
      // a second click during "Simulating…" could launch a duplicate run.
      btn.textContent = 'Simulating…';
      return _dispatchCurrentSpecBaseline().then(function(res) {
        if (res && res.body && res.body.cancelled) return;
        if (res && (res.status === 200 || res.status === 202)) {
          var runId = res.body && (res.body.run_id || res.body.simulation_id);
          if (runId) {
            if (typeof _loadStudySims === 'function') _loadStudySims(true);
            _gradeAfterRunId = runId;   // scope the reload to THIS run only
            _pollChainProgress(runId);
          }
        } else {
          alert('Run failed: ' + (res && res.body && res.body.error || (res && res.status)));
        }
      }).catch(function(err) {
        alert('Run failed: network error — ' + err);
      });
    }).catch(function(err) {
      alert('Grade error: ' + err);
    }).then(function() {
      // Reached only once grading -- and, when it happened, the dispatch
      // itself -- has settled (success, cancel, or error alike): safe to
      // hand control back to the user either way.
      btn.disabled = false;
      btn.textContent = 'Run tests';
    });
  }

  var runBtn = document.getElementById('run-tests-btn');
  if (runBtn) {
    // Snapshot/read-only bundle: no live backend to grade or dispatch a run
    // against -- hide it, mirroring how #study-reproduce / #study-run-current-spec
    // are hidden for the same reason (study-detail.html's snapshot-mode block).
    if (_isSnapshot()) {
      runBtn.style.display = 'none';
    } else {
      runBtn.addEventListener('click', runStudyTests);
    }
  }

  // ── Stage-3c: Tracked Feedback panel ─────────────────────────────────────
  // Renders open/addressed/dismissed items from window._study.feedback_tracked
  // into #feedback-tracked-panel (Overview tab).  Idempotent — skips if already
  // populated.  Escapes all user-supplied text.  Renders nothing when empty.
  // Pure render, no AI.
  function _esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }

  // ── Planned-design helpers (Design-phase studies) ───────────────────────
  // A study is authored at Design before any composite is built. Render its
  // declared bigraph-schema contract (typed-ports face + conservation
  // predicates), proposed mechanisms, and proposed models/methods so the
  // Model + Audit tabs show the PLANNED design instead of a blank "no
  // composite yet" panel. Pure render; all strings escaped.
  function _pdBounds(sch) {
    var lo = (sch && sch._min != null) ? sch._min : null;
    var hi = (sch && sch._max != null) ? sch._max : null;
    if (lo == null && hi == null) return '—';
    return (lo == null ? '−∞' : lo) + ' .. ' + (hi == null ? '∞' : hi);
  }
  function _pdPortRows(face, dir) {
    var ports = (face && face[dir]) || {};
    return Object.keys(ports).map(function (n) {
      var s = ports[n] || {};
      return '<tr><td><code>' + _esc(n) + '</code></td><td class="muted">' + _esc(dir) +
        '</td><td>' + _esc(s._type || '—') + '</td><td>' + _esc(s._units || '—') +
        '</td><td class="muted">' + _esc(_pdBounds(s)) + '</td></tr>';
    }).join('');
  }
  function _pdContractHtml(contract, title) {
    contract = contract || {};
    var face = contract.face || {};
    var rows = _pdPortRows(face, 'inputs') + _pdPortRows(face, 'outputs');
    var conds = contract.conditions || [];
    if (!rows && !conds.length) return '';
    var h = '<div class="overview-section planned-contract" style="margin-top:14px">' +
      '<h2 class="overview-label">' + _esc(title || '§ Contract — declared interface') + '</h2>';
    if (rows) {
      h += '<table class="planned-contract-table" style="width:100%;border-collapse:collapse;font-size:0.9em">' +
        '<thead><tr style="text-align:left;color:var(--text-muted, #475569);border-bottom:1px solid var(--border, #e2e8f0)">' +
        '<th style="padding:3px 6px">port</th><th style="padding:3px 6px">dir</th>' +
        '<th style="padding:3px 6px">type</th><th style="padding:3px 6px">units</th>' +
        '<th style="padding:3px 6px">bounds</th></tr></thead><tbody>' + rows + '</tbody></table>';
    }
    if (conds.length) {
      h += '<div style="margin-top:8px"><strong style="font-size:0.9em">Conservation predicates</strong>' +
        '<ul style="margin:4px 0 0 0">' + conds.map(function (c) {
          c = c || {};
          return '<li><code>' + _esc(c.name || c.kind || 'invariant') + '</code>' +
            (c.expr ? ' <span class="muted">— ' + _esc(c.expr) + '</span>' : '') + '</li>';
        }).join('') + '</ul></div>';
    }
    if (contract.note) h += '<p class="muted" style="font-size:0.82em;margin-top:6px">' + _esc(contract.note) + '</p>';
    return h + '</div>';
  }
  function _pdListHtml(title, arr) {
    arr = Array.isArray(arr) ? arr : [];
    if (!arr.length) return '';
    return '<div class="overview-section" style="margin-top:14px">' +
      '<h2 class="overview-label">' + _esc(title) + '</h2>' +
      '<ul style="margin:4px 0 0 0">' + arr.map(function (x) {
        return '<li>' + _esc(String(x)) + '</li>';
      }).join('') + '</ul></div>';
  }
  // Ensure a slot div with `id` exists in `parent` (prepended, or appended when
  // atEnd), so repeated renders reuse it rather than stacking.
  function _pdSlot(parent, id, atEnd) {
    if (!parent) return null;
    var el = document.getElementById(id);
    if (!el) {
      el = document.createElement('div');
      el.id = id;
      if (atEnd) parent.appendChild(el); else parent.insertBefore(el, parent.firstChild);
    }
    return el;
  }

  function _renderFeedbackTrackedPanel() {
    var container = document.getElementById('feedback-tracked-panel');
    if (!container) return;               // anchor missing — template version mismatch
    if (container.dataset.rendered) return; // idempotent
    container.dataset.rendered = '1';

    var spec = window._study || {};
    var ft = spec.feedback_tracked;
    if (!ft || !ft.items || ft.items.length === 0) return;  // nothing to show

    var summary = ft.summary || {};
    var openCt  = summary.open      || 0;
    var addrCt  = summary.addressed || 0;
    var disCt   = summary.dismissed || 0;
    var total   = summary.total     || ft.items.length;

    // Status badge colours
    var badgeCss = {
      open:      'background:var(--warn-bg, #fef3c7);color:var(--warn-fg, #92400e);',
      addressed: 'background:#d1fae5;color:#065f46;',
      dismissed: 'background:var(--chip, #f1f5f9);color:var(--text-muted, #64748b);text-decoration:line-through;',
    };

    var itemsHtml = '';
    (ft.items || []).forEach(function(item) {
      var status   = item.status || 'open';
      var badgeStyle = badgeCss[status] || badgeCss.open;
      var badgeHtml  =
        '<span style="' + badgeStyle +
        'padding:1px 8px;border-radius:9999px;font-size:0.78em;' +
        'font-family:ui-monospace,monospace;margin-right:6px">' +
        _esc(status) + '</span>';

      // G7: honest attribution — item.author is feedback_tracking's recorded
      // raiser (viva_superpowers.feedback_tracking.study_feedback_tracked);
      // item.ts is its timestamp. Never blank: attributionText renders the
      // literal "unattributed" token when author is absent, with a human/
      // agent glyph on whatever actor IS recorded (never guessed from the
      // bare name — see the actorKind comment above).
      var authorWhen = (item.ts || '').replace('T', ' ').replace('Z', ' UTC');
      var metaHtml =
        '<span class="muted" style="font-size:0.82em">' +
        '<span class="actor-glyph" title="actor kind: ' + _esc(actorKind(item.author)) + '">' +
        actorGlyph(item.author) + '</span> ' +
        _esc(attributionText(item.author, authorWhen)) +
        ' · <code style="font-size:0.9em">' + _esc(item.section || '') + '</code>' +
        '</span>';

      var textHtml = '<p style="margin:4px 0;font-size:0.92em">' + _esc(item.text || '') + '</p>';

      var responseHtml = '';
      if (status === 'addressed' && item.response) {
        // G7: honest attribution for the responder (item.responded_by /
        // .responded_at, same source). Always rendered — "unattributed" when
        // no responder is recorded, never silently omitted.
        responseHtml =
          '<div style="margin:6px 0 0 0;padding:8px 12px;background:var(--ok-bg, #f0fdf4);' +
          'border-left:3px solid #10b981;border-radius:4px;font-size:0.88em">' +
          '<strong style="font-size:0.85em;color:#065f46">Response — ' +
          '<span class="actor-glyph" title="actor kind: ' + _esc(actorKind(item.responded_by)) + '">' +
          actorGlyph(item.responded_by) + '</span> ' +
          _esc(attributionText(item.responded_by, item.responded_at)) +
          ':</strong>' +
          '<pre style="white-space:pre-wrap;margin:4px 0 0 0;font-family:inherit;' +
          'font-size:0.92em;color:#374151">' + _esc(item.response) + '</pre>' +
          '</div>';
      }

      itemsHtml +=
        '<div style="padding:10px 14px;border-bottom:1px solid var(--chip, #f1f5f9)">' +
        '<div style="display:flex;align-items:flex-start;gap:6px;flex-wrap:wrap;margin-bottom:4px">' +
        badgeHtml + metaHtml +
        '</div>' +
        textHtml +
        responseHtml +
        '</div>';
    });

    var summaryHtml =
      '<span style="font-size:0.9em">' +
      '<span style="color:var(--warn-fg, #92400e)">' + openCt + ' open</span>' +
      ' / <span style="color:#065f46">' + addrCt + ' addressed</span>' +
      ' / <span style="color:var(--text-muted, #64748b)">' + disCt + ' dismissed</span>' +
      ' <span class="muted">(' + total + ' total)</span>' +
      '</span>';

    // ── SP3b: proposed feedback → action surface (read-only render + Apply) ──
    // The dashboard NEVER computes the action — it renders the pbg-supplied
    // feedback_actions (kind + proposed_text + open/applied status) and applies
    // an open action by POSTing item_id to /api/feedback-apply-action.
    var actionsSectionHtml = _renderFeedbackActionsSection();

    container.innerHTML =
      '<div class="overview-section" style="margin-top:18px">' +
      '<h2 class="overview-label">Expert Feedback</h2>' +
      '<div style="margin-bottom:10px">' + summaryHtml + '</div>' +
      '<div style="border:1px solid var(--border, #e2e8f0);border-radius:6px;overflow:hidden">' +
      itemsHtml +
      '</div>' +
      actionsSectionHtml +
      '</div>';

    _wireFeedbackApplyButtons(container);
  }

  // Build the "Proposed Actions" sub-panel from window._study.feedback_actions.
  // Each item that carries an action shows its kind + proposed_text + an
  // open/applied badge; open actions get an Apply button. Returns '' when there
  // are no actions to show. Pure render — escapes all text.
  function _actionBadgeCss(status) {
    return ({
      open:      'background:var(--warn-bg, #fef3c7);color:var(--warn-fg, #92400e);',
      applied:   'background:#d1fae5;color:#065f46;',
      dismissed: 'background:var(--chip, #f1f5f9);color:var(--text-muted, #64748b);text-decoration:line-through;',
    })[status] || 'background:var(--warn-bg, #fef3c7);color:var(--warn-fg, #92400e);';
  }

  function _renderFeedbackActionsSection() {
    var spec = window._study || {};
    var fa = spec.feedback_actions;
    if (!fa || !fa.items || fa.items.length === 0) return '';
    var withActions = (fa.items || []).filter(function(it) { return it && it.action; });
    if (withActions.length === 0) return '';

    var rows = '';
    withActions.forEach(function(it) {
      var action = it.action || {};
      var status = it.status || 'open';
      var badge =
        '<span style="' + _actionBadgeCss(status) +
        'padding:1px 8px;border-radius:9999px;font-size:0.78em;' +
        'font-family:ui-monospace,monospace;margin-right:6px">' +
        _esc(status) + '</span>';
      var kindChip =
        '<code style="font-size:0.82em;background:#eef2ff;color:#3730a3;' +
        'padding:1px 6px;border-radius:4px">' + _esc(action.kind || '') + '</code>';
      var target = action.target_finding
        ? ' <span class="muted" style="font-size:0.82em">→ ' + _esc(action.target_finding) + '</span>'
        : '';
      var applyBtn = (status === 'open')
        ? '<button type="button" class="feedback-apply-btn" data-item-id="' +
          _esc(it.item_id) + '" style="margin-left:auto;padding:2px 10px;' +
          'font-size:0.82em;border:1px solid #6366f1;background:#eef2ff;' +
          'color:#3730a3;border-radius:4px;cursor:pointer">Apply</button>'
        : '';
      rows +=
        '<div style="padding:8px 14px;border-bottom:1px solid var(--chip, #f1f5f9)">' +
        '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">' +
        badge + kindChip + target + applyBtn +
        '</div>' +
        '<p style="margin:4px 0 0 0;font-size:0.9em;color:#374151">' +
        _esc(action.proposed_text || '') + '</p>' +
        '<p class="muted" style="margin:2px 0 0 0;font-size:0.78em">' +
        _esc((it.text || '').slice(0, 140)) + '</p>' +
        '</div>';
    });

    return (
      '<div style="margin-top:12px">' +
      '<h3 style="font-size:0.9em;color:var(--text-muted, #475569);margin:0 0 6px 0">Proposed Actions</h3>' +
      '<div style="border:1px solid var(--border, #e2e8f0);border-radius:6px;overflow:hidden">' +
      rows +
      '</div>' +
      '</div>'
    );
  }

  function _wireFeedbackApplyButtons(container) {
    var btns = container.querySelectorAll('.feedback-apply-btn');
    Array.prototype.forEach.call(btns, function(btn) {
      btn.addEventListener('click', function() {
        var itemId = btn.dataset.itemId;
        if (!itemId) return;
        btn.disabled = true;
        btn.textContent = 'Applying…';
        fetch('/api/feedback-apply-action', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({item_id: itemId}),
        }).then(function(r) { return r.json().then(function(j) { return {ok: r.ok, j: j}; }); })
          .then(function(res) {
            if (res.ok && (res.j.applied || res.j.already_applied)) {
              btn.textContent = 'Applied';
              btn.style.borderColor = '#10b981';
              btn.style.background = '#d1fae5';
              btn.style.color = '#065f46';
            } else {
              btn.disabled = false;
              btn.textContent = 'Apply';
              alert('Apply failed: ' + (res.j && res.j.error || 'unknown error'));
            }
          })
          .catch(function(e) {
            btn.disabled = false;
            btn.textContent = 'Apply';
            alert('Apply failed: ' + (e && e.message || e));
          });
      });
    });
  }

  // ── DataSource bootstrap (client-fetch seam, sub-project #1) ─────────────
  // Populate window._study via a fetch when the Jinja embed is absent.
  // The renderers (loadTestsTab, _renderFeedbackTrackedPanel,
  // etc.) are unchanged — they still read window._study.  Only acquisition changes.

  function _showStudyLoadError(e) {
    var el = document.getElementById('study-root') || document.body;
    el.innerHTML =
      '<div style="padding:2rem;color:var(--err-fg, #dc2626)">' +
      'Could not load study data: ' + String(e && e.message || e) +
      '</div>';
  }

  async function _bootstrapStudy() {
    if (!window._study && window.DataSource && window._studyName) {
      try {
        window._study = await window.DataSource.loadStudy(window._studyName);
      } catch (e) {
        _showStudyLoadError(e);
        return false;
      }
    }
    return !!window._study;
  }

  // Open questions / decisions (Overview) — surface the study's
  // expert_questions so the reviewer sees what this study needs decided.
  function _renderPlanningOverview() {
    var eq = Array.isArray((window._study || {}).expert_questions)
      ? window._study.expert_questions : [];
    var slot = _pdSlot(document.getElementById('panel-overview'), 'overview-expert-questions', true);
    if (!slot) return;
    slot.innerHTML = eq.length
      ? '<div class="overview-section" style="margin-top:18px">' +
          '<h2 class="overview-label">Open questions / decisions</h2>' +
          '<ul style="margin:4px 0 0 0">' + eq.map(function (x) {
            return '<li>' + _esc(String(x)) + '</li>';
          }).join('') + '</ul></div>'
      : '';
  }

  // 5-tab layout: a ?tab=<kind> deep-link (or a #hash) naming a tab that was
  // folded into another now resolves to its new home — and, for Results/
  // Analyses, to the right Simulations subtab. Returns {tab, sub?}.
  var _REMOVED_TAB_HOME = {
    readouts:   { tab: 'compose' },
    build:      { tab: 'compose' },
    tests:      { tab: 'audit' },
    results:    { tab: 'simulate', sub: 'results' },
    analyses:   { tab: 'simulate', sub: 'analysis' }
  };
  function _resolveStudyTab(kind) {
    if (!kind) return null;
    if (_REMOVED_TAB_HOME[kind]) return _REMOVED_TAB_HOME[kind];
    if (document.querySelector('.study-pillar[data-kind="' + kind + '"]')) return { tab: kind };
    return null;
  }

  function _runStudyInit() {
    // All renderers that need window._study to be populated.
    _renderPlanningOverview();
    _renderFeedbackTrackedPanel();
    _renderStudyAxisMarkers();
    _populateConclusionVerdictBadges();
    _populateBaselineCompositeSelects();
    _loadStudyAnalyses();
    // Open the Overview tab on load — unless a ?tab=<kind> deep-link asks
    // for a specific tab. Needs-attention items link here with
    // ?tab=conclusions so a click lands on the verdict that triggered the alert.
    // A deep-link to a now-folded tab (results/analyses/tests/build/readouts)
    // redirects to its new home (and subtab). `visualize` is a real tab again.
    var _resolved = { tab: 'overview' };
    try {
      var _q = new URLSearchParams(window.location.search).get('tab');
      var _r = _resolveStudyTab(_q);
      if (_r) _resolved = _r;
    } catch (_e) { /* no URLSearchParams — keep overview */ }
    _setStudyTab(_resolved.tab);
    if (_resolved.sub) _setSimSubtab(_resolved.sub);
    // ?ev=<ref> — a Narrative evidence ref deep-link: jump to that finding /
    // test / figure (overrides the default tab landing).
    try {
      var _ev = new URLSearchParams(window.location.search).get('ev');
      if (_ev) _gotoEvidence(_ev);
    } catch (_e2) { /* ignore */ }
    // Embedded in the Study tab? Reveal the inline "← Back" in the header and
    // wire it to the parent panel's studies list (same-origin iframe, so
    // window.parent.StudyPanel is reachable). Hidden on a standalone page.
    try {
      var _bk = document.getElementById('study-back-embed');
      if (_bk && window.parent && window.parent !== window &&
          window.parent.StudyPanel && typeof window.parent.StudyPanel.backToList === 'function') {
        _bk.style.display = 'inline-flex';
        _bk.addEventListener('click', function () {
          try { window.parent.StudyPanel.backToList(); } catch (e) { /* ignore */ }
        });
      }
    } catch (_e3) { /* cross-origin / no parent — leave Back hidden */ }
  }

  // ── item 69 — baseline composite select: populate from the live registry,
  //    preserving each row's currently-declared composite as the selected
  //    option (including a ref that doesn't resolve — never silently drop the
  //    user's declared value, same honest-degrade approach as the composite
  //    explorer's own "not found in registry" handling). ────────────────────
  function _populateBaselineCompositeSelects() {
    var selects = document.querySelectorAll('select.baseline-composite-input');
    if (!selects.length) return;
    if (!window.DataSource) return;
    window.DataSource.loadComposites().then(function (data) {
      var composites = (data && data.composites) || [];
      selects.forEach(function (sel) {
        var current = sel.getAttribute('data-current') || '';
        var known = composites.some(function (c) { return c.id === current; });
        var opts = '<option value="">— select a composite —</option>';
        if (current && !known) {
          opts += '<option value="' + _esc(current) + '" selected>' + _esc(current) + ' (not in registry)</option>';
        }
        opts += composites.map(function (c) {
          return '<option value="' + _esc(c.id) + '"' + (c.id === current ? ' selected' : '') + '>' + _esc(c.id) + '</option>';
        }).join('');
        sel.innerHTML = opts;
      });
    }).catch(function () { /* leave the pre-JS single-option selects as-is on network error */ });
  }

  // ── C2 — conclusion verdicts: read precomputed block from window._study.derived ─
  // Computed server-side by study_derivations.derived_block(). Rendering unchanged.
  function _populateConclusionVerdictBadges() {
    var badges = document.querySelectorAll('[data-verdict-track]');
    if (!badges.length) return;
    var cv = ((window._study || {}).derived || {}).conclusion_verdicts || {
      biological_validation: { result: 'PENDING' },
      regression_compatibility: { result: 'PENDING' },
      explanatory_gain: { result: 'GAP' }
    };
    var colors = {
      PASS: ['var(--ok-bg, #dcfce7)', 'var(--ok-fg, #166534)'], PARTIAL: ['var(--warn-bg, #fef3c7)', 'var(--warn-fg, #92400e)'],
      FAIL: ['var(--err-bg, #fee2e2)', 'var(--err-fg, #991b1b)'], GAP: ['var(--chip, #f1f5f9)', 'var(--text-muted, #475569)'], PENDING: ['var(--chip, #f1f5f9)', 'var(--text-muted, #475569)']
    };
    badges.forEach(function(el) {
      var track = el.getAttribute('data-verdict-track');
      var res = (cv[track] || {}).result || 'PENDING';
      var col = colors[res] || colors.PENDING;
      el.textContent = res;
      el.style.background = col[0];
      el.style.color = col[1];
    });
  }


  // Memoized GET /api/report-lint — consumed by the Audit tab's readiness panel
  // (_renderAuditReadiness); fetched once, cached for the page's lifetime.
  var _reportLintPromise = null;
  function _reportLint() {
    if (!_reportLintPromise) {
      _reportLintPromise = fetch('/api/report-lint')
        .then(function (r) { return r.ok ? r.json() : { findings: [] }; })
        .catch(function () { return { findings: [] }; });
    }
    return _reportLintPromise;
  }

  // ── Two-axis study markers (Progress × Verdict) ──────────────────────────
  // The study header shows the SAME two-axis ontology as the investigation-graph
  // study cards, for continuity. The ontology tables are duplicated here (small,
  // intentional) because walkthrough.js is NOT guaranteed loaded on the
  // standalone study page. Mirrors walkthrough.js _EXEC_META / _VERDICT_META /
  // _VERDICT_ALIASES and the client-side derivation. AI-free — reads only the
  // study's own fields. Unlike the graph cards, each marker is CLICKABLE and
  // opens a popover that interrogates the underlying signals.
  var _EXEC_META = {
    proposed:  { color: '#94a3b8', icon: '○', label: 'Proposed' },
    planned:   { color: '#2563eb', icon: '◔', label: 'Planned' },
    running:   { color: '#ca8a04', icon: '◑', label: 'Running' },
    completed: { color: '#475569', icon: '●', label: 'Completed' },
    failed:    { color: '#dc2626', icon: '⊘', label: 'Failed' },
  };
  var _VERDICT_META = {
    supported:    { color: '#16a34a', icon: '◆', label: 'Supported' },
    qualified:    { color: '#0d9488', icon: '◇', label: 'Qualified' },
    inconclusive: { color: '#64748b', icon: '◐', label: 'Inconclusive' },
    refuted:      { color: '#dc2626', icon: '✗', label: 'Refuted' },
  };
  var _VERDICT_PENDING = { color: '#94a3b8', icon: '·', label: 'Pending' };
  var _VERDICT_ALIASES = {
    supported: 'supported', qualified: 'qualified', inconclusive: 'inconclusive',
    refuted: 'refuted', 'honest-negative': 'refuted', 'honest_negative': 'refuted',
    mixed: 'inconclusive',
  };

  function _lc(v) { return String(v == null ? '' : v).trim().toLowerCase(); }

  // Derive the execution (Progress) state — same rules as walkthrough._execState.
  // An authored window._study.execution_status wins.
  function _studyExecState(s) {
    s = s || {};
    var ex = _lc(s.execution_status);
    if (_EXEC_META[ex]) return ex;
    var gate = _lc(s.gate_status), sim = _lc(s.simulation_status),
        ev = _lc(s.evaluation_status),
        life = _lc(s.effective_status || s.status);
    if (sim === 'failed' || life === 'invalid' || life === 'failed') return 'failed';
    if (['passed', 'failed', 'needs_calibration', 'stale'].indexOf(gate) >= 0) return 'completed';
    if (sim === 'ran' && (ev === 'evaluated' || ev === 'failed_evaluation')) return 'completed';
    if (['complete', 'completed', 'ran', 'decided', 'evaluated'].indexOf(life) >= 0) return 'completed';
    if (sim === 'running' || ['running', 'analyzing', 'in_progress'].indexOf(life) >= 0) return 'running';
    var conf = _lc(s.confidence);
    if (conf === 'accepted') return 'completed';
    if (conf === 'investigating') return 'running';
    if (life === 'planned' || conf === 'planned') return s.proposed === true ? 'proposed' : 'planned';
    if (s.proposed === true) return 'proposed';
    return 'planned';
  }

  // Derive the Verdict state — authored window._study.verdict wins (through the
  // legacy aliases: honest-negative→refuted, mixed→inconclusive); else fall back
  // to report.verdict text. Returns null → the Pending marker.
  function _studyVerdictState(s) {
    s = s || {};
    var raw = _lc(s.verdict);
    if (_VERDICT_ALIASES[raw]) return _VERDICT_ALIASES[raw];
    var rv = _lc(s.report && s.report.verdict);
    if (_VERDICT_ALIASES[rv]) return _VERDICT_ALIASES[rv];
    return null;
  }

  // One marker = a clickable pill (glyph + label) that toggles its own popover.
  // `rows` is [[label, value], …]; missing signals are omitted by the caller.
  // `rows` renders as the compact key/value signal list; `extraHtml` (optional) is
  // appended full-width below it — used to show the study's findings in FULL, which
  // do not fit the two-column row layout. The popover scrolls when the content is
  // tall so a long finding list stays readable instead of overflowing the viewport.
  function _axisMarkerHtml(id, meta, axisLabel, rows, extraHtml) {
    var e = _esc;
    var body = rows.length
      ? rows.map(function (r) {
          return '<div style="display:flex;gap:8px;justify-content:space-between;margin-top:4px">'
            + '<span class="muted">' + e(r[0]) + '</span>'
            + '<span style="font-family:ui-monospace,monospace">' + e(r[1]) + '</span></div>';
        }).join('')
      : (extraHtml ? '' : '<div class="muted" style="margin-top:4px">No further signals recorded.</div>');
    return '<span class="study-axis-wrap" style="position:relative;display:inline-flex">'
      + '<button type="button" id="' + id + '-btn" class="study-axis-marker" aria-haspopup="true" aria-expanded="false" '
      + 'style="display:inline-flex;align-items:center;gap:4px;font-size:0.82em;font-weight:700;cursor:pointer;'
      + 'white-space:nowrap;border-radius:9999px;padding:2px 10px;color:' + meta.color + ';'
      + 'background:' + meta.color + '14;border:1px solid ' + meta.color + '40" '
      + 'title="' + e(axisLabel) + ' — click to interrogate">'
      + '<span style="font-size:1.1em;line-height:1">' + meta.icon + '</span>' + e(meta.label) + '</button>'
      + '<div id="' + id + '-popover" role="dialog" style="display:none;position:absolute;left:0;top:100%;margin-top:6px;'
      + 'background:var(--card, #fff);border:1px solid var(--border, #e2e8f0);border-radius:8px;box-shadow:0 6px 20px rgba(0,0,0,0.14);'
      + 'z-index:70;min-width:230px;max-width:360px;max-height:min(62vh,460px);overflow:auto;padding:10px 12px;font-size:0.82em;color:var(--text-muted, #334155);'
      + 'white-space:normal;text-align:left;font-weight:400">'
      + '<div style="font-weight:700;color:' + meta.color + '">' + meta.icon + ' ' + e(axisLabel) + ': ' + e(meta.label) + '</div>'
      + body + (extraHtml || '') + '</div></span>';
  }

  function _wireAxisPopover(id) {
    var btn = document.getElementById(id + '-btn');
    var pop = document.getElementById(id + '-popover');
    if (!btn || !pop) return;
    btn.addEventListener('click', function (ev) {
      ev.stopPropagation();
      var open = pop.style.display !== 'none' && pop.style.display !== '';
      // Close any sibling popover first.
      document.querySelectorAll('.study-axis-wrap [role="dialog"]').forEach(function (p) { p.style.display = 'none'; });
      document.querySelectorAll('.study-axis-marker').forEach(function (b) { b.setAttribute('aria-expanded', 'false'); });
      pop.style.display = open ? 'none' : 'block';
      btn.setAttribute('aria-expanded', open ? 'false' : 'true');
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest || !e.target.closest('.study-axis-wrap')) {
        pop.style.display = 'none'; btn.setAttribute('aria-expanded', 'false');
      }
    }, true);
  }

  // Render the Progress + Verdict markers into #study-axis-markers from
  // window._study, each with an interactive popover.
  function _renderStudyAxisMarkers() {
    var container = document.getElementById('study-axis-markers');
    if (!container || container.dataset.rendered) return;
    var s = window._study || {};
    container.dataset.rendered = '1';

    // Progress popover: derived state + the underlying lifecycle signals.
    var exState = _studyExecState(s);
    var exMeta = _EXEC_META[exState] || _EXEC_META.planned;
    var exRows = [];
    [['status', s.status], ['simulation_status', s.simulation_status],
     ['evaluation_status', s.evaluation_status], ['gate_status', s.gate_status],
     ['confidence', s.confidence]].forEach(function (r) {
      if (r[1] != null && String(r[1]).trim() !== '') exRows.push([r[0], String(r[1])]);
    });

    // Verdict popover: derived state + what it rests on.
    var vState = _studyVerdictState(s);
    var vMeta = vState ? _VERDICT_META[vState] : _VERDICT_PENDING;
    var vRows = [];
    if (s.verdict) vRows.push(['verdict', String(s.verdict)]);
    if (s.report && s.report.verdict) vRows.push(['report.verdict', String(s.report.verdict)]);
    var cv = s.conclusion_verdicts || {};
    [['regression_compatibility', 'regression'], ['biological_validation', 'biology'],
     ['explanatory_gain', 'insight']].forEach(function (t) {
      var trk = cv[t[0]];
      if (trk && trk.result) vRows.push([t[1], String(trk.result)]);
    });
    if (s.confidence) vRows.push(['confidence', String(s.confidence)]);
    // Findings in FULL (no truncation) as a scrollable block below the verdict
    // signals — the popover is where the whole finding is meant to be readable
    // (the collapsed header/card only teases it). Accept the list / {entries} /
    // id-keyed-dict shapes the rest of the app normalizes.
    var findings = Array.isArray(s.findings)
      ? s.findings
      : (s.findings && typeof s.findings === 'object'
          ? (Array.isArray(s.findings.entries)
              ? s.findings.entries
              : Object.keys(s.findings).map(function (k) { return s.findings[k]; }))
          : []);
    var fBody = findings.map(function (f, i) {
      var txt = (f && (f.statement || f.summary || f.id)) || '';
      if (!txt) return '';
      var st = f && f.status ? String(f.status).trim() : '';
      return '<div style="margin-top:7px">'
        + '<span class="muted" style="font-weight:600">finding ' + (i + 1) + '</span>'
        + (st ? ' <span class="muted" style="font-size:0.9em">· ' + _esc(st) + '</span>' : '')
        + '<div style="margin-top:2px;line-height:1.45;color:var(--text, #1e293b)">'
        + _esc(String(txt).replace(/\s+/g, ' ').trim()) + '</div></div>';
    }).join('');
    var findingsHtml = fBody
      ? '<div style="margin-top:8px;border-top:1px solid var(--border, #eef2f7);padding-top:6px">'
          + '<div class="muted" style="font-weight:700">Finds</div>' + fBody + '</div>'
      : '';

    container.innerHTML =
      _axisMarkerHtml('study-progress-marker', exMeta, 'Progress', exRows)
      + ' '
      + _axisMarkerHtml('study-verdict-marker', vMeta, 'Verdict', vRows, findingsHtml);
    _wireAxisPopover('study-progress-marker');
    _wireAxisPopover('study-verdict-marker');
  }

  // Entry point: fetch the spec if needed, then run init.
  (async function () {
    if (await _bootstrapStudy()) { _runStudyInit(); }
  })();

  // Embed-viz cards (Fable §4.5, Task V3): unlike the native gallery / chart
  // sources (async, wired via _wireFigureRunLinks after their fetch lands),
  // embed cards are server-rendered directly into the template — present in
  // the DOM as soon as this script (loaded at the end of <body>) runs. Wire
  // their run-links once here with the same delegated listener rather than
  // duplicate the click handling.
  _wireFigureRunLinks(document.getElementById('visualize-section'));

  // --- URL hash → Runs tab + scroll to run row ---
  // Links from the Simulations DB (walkthrough.js) land at
  //   /studies/<slug>#run-<runId>
  // Switch to the Runs tab and scroll the target row into view.
  function _applyRunHash() {
    var h = (window.location.hash || '');
    if (h.indexOf('#run-') === 0 || h === '#runs') {
      _setStudyTab('simulate');
      _setSimSubtab('runs');   // run rows live in the Runs subpanel
      if (h.indexOf('#run-') === 0) {
        var el = document.getElementById(h.slice(1));  // id="run-<runId>"
        if (el && el.scrollIntoView) { try { el.scrollIntoView({block: 'center'}); el.style.outline = '2px solid #2b6cb0'; } catch (e) {} }
      }
    }
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', _applyRunHash);
  } else {
    _applyRunHash();
  }
  window.addEventListener('hashchange', _applyRunHash);

})();
