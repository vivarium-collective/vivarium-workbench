// data-source.js — DataSource layer for the vivarium-dashboard client-fetch seam.
//
// Sub-project #1 (client-fetch seam): the frontend reads narrative data through
// this module instead of consuming Jinja-embedded window._study / window._iset
// objects.  Local mode (default) fetches from the same-origin /api/* endpoints.
// Later sub-projects plug in SnapshotSource / SmsApiResultsSource by setting
// window.__DASH_CONFIG__ before this script loads.
//
// Sub-project #2 (narrative export): adds snapshot mode — when __DASH_CONFIG__.mode
// is "snapshot", the URL helpers point at the static JSON files in the bundle
// (api/study/<slug>.json, api/investigation/<id>.json, api/workspace.json) instead of
// the live /api/* endpoints.
//
// Usage:
//   window.__DASH_CONFIG__ = { mode: "local-server" };   // (default)
//   window.__DASH_CONFIG__ = { mode: "snapshot" };        // static bundle
//   await window.DataSource.loadStudy("my-study");        // → study-detail spec
//   await window.DataSource.loadInvestigation("my-iset"); // → iset + studies
//   await window.DataSource.loadWorkspace();               // → workspace home data
//
// See docs/superpowers/specs/2026-06-10-read-only-online-dashboard-design.md §7.
(function (global) {
  "use strict";

  function cfg() {
    return global.__DASH_CONFIG__ || { mode: "local-server" };
  }

  // Return the configured base path (e.g. "/v2ecoli/dashboard") or "".
  // Used in snapshot mode to prefix /api/*.json URLs so the bundle works
  // when hosted at a URL subpath rather than the domain root.
  function _base() {
    return cfg().basePath || "";
  }

  // Prefix a root-absolute app path (e.g. "/api/composite-test-run") with the
  // configured base path in BOTH live and snapshot mode. Under the co-tenant ALB
  // the workbench is served at /workbench, so an un-prefixed "/api/…" misroutes to
  // the backend → 404. Composite-explore run/resolve calls route through this so they
  // reach the workbench. Composes safely with the global _base_path_shim (which
  // skips a URL already starting with the base path), so no double-prefix.
  function apiUrl(path) {
    var bp = _base();
    if (!bp || typeof path !== "string" || path.charAt(0) !== "/") return path;
    if (path.indexOf(bp + "/") === 0 || path === bp) return path;
    return bp + path;
  }

  // Simulations list. Snapshot mode has no query-filtered endpoint — publish.py
  // bakes the WHOLE workspace list to /api/simulations.json — so callers fetch
  // that and filter by study_slug client-side (simulationsFilter). Live keeps
  // the server-side ?study= filter. (The generic apiUrl() can't do this: it only
  // prefixes the base path, so `/api/simulations?study=X` 404s on a static host.)
  function simulationsUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/simulations.json"
      : "/api/simulations" + (slug ? "?study=" + encodeURIComponent(slug) : "");
  }
  function simulationsFilter(rows, slug) {
    if (!slug || cfg().mode !== "snapshot") return rows || [];
    return (rows || []).filter(function (r) { return r && r.study_slug === slug; });
  }

  // Study Results preview. Snapshot mode has no query-filtered endpoint —
  // publish.py bakes each study's preview to /api/study-results/<slug>.json —
  // so callers fetch the static file. Live keeps the server-side ?study= query.
  // (The generic apiUrl() can't do this: it only prefixes the base path, so
  // `/api/study-results?study=X` 404s on a static host.)
  function resultsUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/study-results/" + encodeURIComponent(slug) + ".json"
      : "/api/study-results?study=" + encodeURIComponent(slug);
  }

  // Study Readouts (design-time emit contract). Snapshot mode reads the baked
  // per-study file (publish.py); live keeps the ?study= query. Same split as
  // resultsUrl / simulationsUrl.
  function readoutsUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/study-readouts/" + encodeURIComponent(slug) + ".json"
      : "/api/study-readouts?study=" + encodeURIComponent(slug);
  }

  // Plugins catalog (Catalog → Plugins). Snapshot reads the baked static file
  // (publish.py writes api/plugins-catalog.json); live hits the server endpoint.
  // The generic apiUrl() can't do this — it only prefixes the base path, so
  // `/api/plugins-catalog` has no `.json` and 404s on a static host.
  function pluginsCatalogUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/plugins-catalog.json"
      : "/api/plugins-catalog";
  }

  // Rewrite a url onto the recorded subdomain fallback (set at boot for a
  // github.io/<repo>/workbench ?data= origin that a migrated hub repo 301s away from).
  // "" when there is no fallback or the url isn't under the current base.
  function _altUrl(url) {
    var c = cfg(), base = c.basePath || "", alt = c.altBasePath || "";
    return (alt && base && typeof url === "string" && url.indexOf(base) === 0)
      ? alt + url.slice(base.length) : "";
  }

  async function _get(url) {
    try {
      return await _getOnce(url);
    } catch (err) {
      var altUrl = _altUrl(url);
      if (!altUrl) throw err;
      var out = await _getOnce(altUrl);          // may throw → surfaces the real failure
      var c = cfg();                              // success → promote the subdomain for later fetches
      c.basePath = c.altBasePath;
      c.altBasePath = "";
      return out;
    }
  }

  async function _getOnce(url) {
    // GitHub Pages / Fastly returns 429 (occasionally 503) under per-IP rate
    // limiting when the hosted snapshot fires its burst of parallel /api/*.json
    // fetches on a cold load. These are transient, so back off and retry rather
    // than surfacing a hard "fetch … -> 429" error to read-only viewers.
    var maxRetries = 4;
    var _backoff = function (attempt, retryAfter) {
      var waitMs = retryAfter > 0
        ? retryAfter * 1000
        : Math.min(8000, 400 * Math.pow(2, attempt)) + Math.floor(Math.random() * 300);
      return new Promise(function (res) { setTimeout(res, waitMs); });
    };
    for (var attempt = 0; ; attempt++) {
      var r;
      try {
        r = await fetch(url, { headers: { "Accept": "application/json" } });
      } catch (netErr) {
        // Network-level failure — the fetch promise rejects (WebKit "TypeError:
        // Load failed", a reset connection, a CDN hiccup, or the local server
        // briefly down mid-restart). These are transient: back off and retry like
        // a 429 rather than surfacing a hard error that strands the view.
        if (attempt < maxRetries) { await _backoff(attempt, 0); continue; }
        throw netErr;
      }
      if (r.ok) return r.json();
      if ((r.status === 429 || r.status === 503) && attempt < maxRetries) {
        // Fastly often sends Retry-After: 0 (useless) — _backoff falls back to
        // capped exponential backoff with jitter so retries don't stampede.
        await _backoff(attempt, parseFloat(r.headers.get("retry-after")));
        continue;
      }
      throw new Error("fetch " + url + " -> " + r.status);
    }
  }

  // ---------------------------------------------------------------------------
  // URL helpers — snapshot mode appends .json and reads static files;
  // local-server mode uses the live /api/* endpoints.
  // ---------------------------------------------------------------------------

  function _studyUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/study/" + encodeURIComponent(slug) + ".json"
      : "/api/study/" + encodeURIComponent(slug);
  }

  function _studyChartsUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/study-charts/" + encodeURIComponent(slug) + ".json"
      : "/api/study-charts/" + encodeURIComponent(slug);
  }

  // Read-only study history (Project A). Live: the merged timeline route.
  // Snapshot: publish.py bakes api/study-history/<slug>.json carrying the
  // timeline PLUS versions/diffs maps, so version/diff reads work offline.
  function _studyHistoryUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/study-history/" + encodeURIComponent(slug) + ".json"
      : "/api/study/" + encodeURIComponent(slug) + "/history";
  }

  // publish.py bakes each study's native figure gallery to
  // /api/study-native-gallery/<slug>.json — so snapshot callers must read the
  // static file (and honour the base path). Live keeps the server-side route.
  // Without this, the raw fetch of the .json-less path 404s in a bundle and the
  // Visualizations tab shows "No figures yet." despite published panels.
  function _nativeGalleryUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/study-native-gallery/" + encodeURIComponent(slug) + ".json"
      : "/api/study-native-gallery/" + encodeURIComponent(slug);
  }

  function _isetUrl(id, includeArchived) {
    if (cfg().mode === "snapshot")
      return _base() + "/api/investigation/" + encodeURIComponent(id) + ".json";
    return "/api/investigation/" + encodeURIComponent(id)
      + (includeArchived ? "?include_archived=1" : "");
  }

  function _workspaceUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/workspace.json"
      : "/api/workspace";
  }

  function _isetListUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/investigation-summaries.json"
      : "/api/investigation-summaries";
  }

  function _investigationGraphUrl(slug, includeArchived) {
    if (cfg().mode === "snapshot")
      return _base() + "/api/investigation-graph/" + encodeURIComponent(slug) + ".json";
    return "/api/investigation-graph?investigation=" + encodeURIComponent(slug)
      + (includeArchived ? "&include_archived=1" : "");
  }

  function _argumentOverlayUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/argument-overlay/" + encodeURIComponent(slug) + ".json"
      : "/api/argument-overlay?investigation=" + encodeURIComponent(slug);
  }

  // publish.py bakes the deterministic needs-attention scan to
  // /api/needs-attention/<slug>.json. The live route is a query-param endpoint
  // (/api/needs-attention?investigation=<slug>), which has no .json in a bundle —
  // so the raw live fetch 404s offline and the Needs-attention tab hangs on
  // "Scanning…". Snapshot callers must read the baked static file instead.
  function _needsAttentionUrl(slug) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/needs-attention/" + encodeURIComponent(slug) + ".json"
      : "/api/needs-attention?investigation=" + encodeURIComponent(slug);
  }

  function _auditUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/audit.json"
      : "/api/audit";
  }

  function _inputsUrl(slug) {
    if (!slug) {
      // No investigation context → global/shared inputs.
      return cfg().mode === "snapshot"
        ? _base() + "/api/inputs/_global.json"
        : "/api/inputs";
    }
    return cfg().mode === "snapshot"
      ? _base() + "/api/inputs/" + encodeURIComponent(slug) + ".json"
      : "/api/inputs?investigation=" + encodeURIComponent(slug);
  }

  function _dataSourcesUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/data-sources.json"
      : "/api/data-sources";
  }

  function _investigationsUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/investigations.json"
      : "/api/investigations";
  }

  function _catalogUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/catalog.json"
      : "/api/catalog";
  }

  function _compositesUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/composites.json"
      : "/api/composites";
  }

  function _registryUrl(refresh) {
    if (cfg().mode === "snapshot") return _base() + "/api/registry.json";
    return "/api/registry" + (refresh ? "?refresh=1" : "");
  }

  function _compositeResolveUrl(id) {
    return cfg().mode === "snapshot"
      ? _base() + "/api/composite-state/" + encodeURIComponent(id) + ".json"
      : "/api/composite-resolve?id=" + encodeURIComponent(id);
  }

  function _simulationsUrl(opts) {
    if (cfg().mode === "snapshot") return _base() + "/api/simulations.json";
    var qs = [];
    // Local-first load: fetch the fast local index first (include_remote=false),
    // then a second call merges in the slow remote runs.
    if (opts && opts.includeRemote === false) qs.push("include_remote=false");
    if (opts && opts.refresh) qs.push("refresh=true");
    return "/api/simulations" + (qs.length ? "?" + qs.join("&") : "");
  }

  function _visualizationClassesUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/visualization-classes.json"
      : "/api/visualization-classes";
  }

  function _savedVisualizationsUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/saved-visualizations.json"
      : "/api/saved-visualizations";
  }

  function _analysisViewersUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/analysis-viewers.json"
      : "/api/analysis-viewers";
  }

  function _referencesBibUrl() {
    return cfg().mode === "snapshot"
      ? _base() + "/api/references-bib.json"
      : "/api/references-bib";
  }

  // Plugin endpoints (/api/plugins/*) and assets (/plugins/*). Snapshot mode serves the
  // baked JSON that publish.py writes (query stripped, ".json" appended); assets are just
  // base-prefixed. Live mode returns the path unchanged.
  function pluginApiUrl(path) {
    if (cfg().mode !== "snapshot") return path;
    var p = String(path).split("?")[0];
    if (p.indexOf("/api/") === 0 && !/\.json$/.test(p)) p += ".json";
    return _base() + p;
  }

  // ---------------------------------------------------------------------------
  // Recent runs (live, artifact-DB backed) — ADDITIVE + FAIL-SOFT.
  //
  // When the published bundle is hosted as a claude.ai artifact that declares a
  // `db` (the SAME db a `vwb publish-runner` page writes to), the read-only
  // dashboard can read the runner's `requests/` collection live and show a
  // "Recent runs" panel that updates as visitors queue runs through the runner
  // page. Purely additive: with no `db` global (ordinary local-server, or a plain
  // snapshot bundle published without --with-runner-db) every function here is a
  // no-op and the panel never appears — ZERO behaviour change. The dashboard is
  // READ-ONLY here: it never writes a request.
  //
  // Enabled only when publish injected __DASH_CONFIG__.recentRuns = {collection}.
  // The `db` itself is declared ON THE ARTIFACT at publish time
  // (declare_capabilities / the bundle's capabilities.json) — it cannot be turned
  // on from these static files. See docs/published-study.md ("Live recent-runs
  // panel"). This mirrors the runner page's own `claude.use("db")` detection.
  // ---------------------------------------------------------------------------

  function recentRunsConfig() {
    var rr = cfg().recentRuns;
    if (!rr || typeof rr !== "object") return null;
    return { collection: String(rr.collection || "requests") };
  }

  // PURE: map a requests/<id> doc (db-schema.md shape) → a render-ready row.
  // No browser, no db — unit-testable. The runner page's `requests/<id>` doc is
  // {composite, short, params, steps, requested_at, status, run_id, source,
  //  error?, summary:{observable:{max,t_at_max,min,last}}, result?}. We surface
  // exactly what the panel renders and bake in NO composite-specific observable
  // names (they come from whatever the composite emitted).
  function recentRunRow(id, doc) {
    doc = doc || {};
    var summary = (doc.summary && typeof doc.summary === "object") ? doc.summary : {};
    var observables = Object.keys(summary).map(function (name) {
      var s = summary[name] || {};
      var num = function (v) { return typeof v === "number" && isFinite(v) ? v : null; };
      return { name: name, max: num(s.max), t_at_max: num(s.t_at_max), min: num(s.min), last: num(s.last) };
    });
    return {
      run_id: doc.run_id || id || "",
      id: id || doc.run_id || "",
      composite: doc.composite || "",
      short: doc.short || doc.composite || "",
      status: doc.status || "",
      requested_at: typeof doc.requested_at === "number" && isFinite(doc.requested_at) ? doc.requested_at : null,
      params: (doc.params && typeof doc.params === "object") ? doc.params : {},
      steps: typeof doc.steps === "number" && isFinite(doc.steps) ? doc.steps : null,
      source: doc.source || "",
      error: doc.error || "",
      observables: observables,
    };
  }

  // Newest-first by requested_at (missing timestamps sink to the bottom).
  function _sortRecentRuns(rows) {
    return rows.slice().sort(function (a, b) { return (b.requested_at || 0) - (a.requested_at || 0); });
  }

  // snapshot's docs → mapped, sorted rows. Each doc is {id, data()} like the
  // runner page sees; tolerate a plain {id, data:{...}} too.
  function _rowsFromSnap(snap) {
    var docs = (snap && snap.docs) ? snap.docs : [];
    return _sortRecentRuns(docs.map(function (d) {
      return recentRunRow(d.id, typeof d.data === "function" ? d.data() : d.data);
    }));
  }

  // Resolve the artifact `db` handle the runner page uses, or null. Mirrors the
  // runner's detection exactly: `window.claude.use("db")` → the db namespace, or
  // null when this view can't run it (not served / not granted / failed).
  async function _artifactDb() {
    var c = global.claude;
    if (!c || typeof c.use !== "function") return null;
    try { return await c.use("db"); } catch (e) { return null; }
  }

  var DataSource = {
    /** Plugin API/asset URL: live path as-is; snapshot -> baked <base>/api/plugins/....json. */
    pluginApiUrl: pluginApiUrl,

    /** True when running against a published bundle (no live backend). */
    isOffline: function () { return cfg().mode === "snapshot"; },

    /** Return the current source config (default: local-server). */
    config: cfg,

    /** Return the configured base path ("" in local mode). */
    basePath: _base,

    /** Prefix a root-absolute "/api/…" path with the base path (live + snapshot). */
    apiUrl: apiUrl,

    /** Simulations-list URL (snapshot: full baked list; live: ?study= filtered). */
    simulationsUrl: simulationsUrl,
    /** Keep only a study's runs (snapshot returns the whole workspace). */
    simulationsFilter: simulationsFilter,

    /** Study Results preview URL (snapshot: baked per-study file; live: ?study=). */
    resultsUrl: resultsUrl,

    /** Study Readouts URL (snapshot: baked per-study file; live: ?study=). */
    readoutsUrl: readoutsUrl,

    /** Plugins-catalog URL (snapshot: baked api/plugins-catalog.json; live: route). */
    pluginsCatalogUrl: pluginsCatalogUrl,

    /** Native figure-gallery URL (snapshot: baked per-study .json; live: route). */
    nativeGalleryUrl: _nativeGalleryUrl,

    /**
     * Return the URL for the saved-visualizations payload (Analyses gallery).
     * Local mode:    /api/saved-visualizations
     * Snapshot mode: <base>/api/saved-visualizations.json from the static bundle
     */
    savedVisualizationsUrl: _savedVisualizationsUrl,

    /**
     * Return the URL for the analysis-viewers payload (Analyses page tools).
     * Local mode:    /api/analysis-viewers
     * Snapshot mode: <base>/api/analysis-viewers.json from the static bundle
     */
    analysisViewersUrl: _analysisViewersUrl,

    /**
     * Return the URL for the parsed papers.bib payload (References cards).
     * Local mode:    /api/references-bib
     * Snapshot mode: <base>/api/references-bib.json from the static bundle
     */
    referencesBibUrl: _referencesBibUrl,

    /**
     * Load the bundle's snapshot.json: which commit it is, and each study's re-run units (docs/published-study.md).
     * Snapshot mode only; a live workbench has no such file.
     */
    async loadPublishedSnapshot() {
      return _get(_base() + "/snapshot.json");
    },

    /**
     * Load the study-detail spec for the given slug.
     * Local mode:    fetches GET /api/study/<slug>
     * Snapshot mode: fetches /api/study/<slug>.json from the static bundle
     * @param {string} slug - the study slug (e.g. "my-study").
     */
    async loadStudy(slug) {
      return _get(_studyUrl(slug));
    },

    /**
     * Load the study's Visualizations-tab charts payload.
     * Local mode:    fetches GET /api/study-charts/<slug> (live + static)
     * Snapshot mode: fetches /api/study-charts/<slug>.json (static charts
     *                base64-embedded at publish time) from the static bundle.
     * @param {string} slug - the study slug.
     */
    async loadStudyCharts(slug) {
      return _get(_studyChartsUrl(slug));
    },

    /**
     * Load the read-only study history timeline (Project A).
     * Local mode:    GET /api/study/<slug>/history
     * Snapshot mode: /api/study-history/<slug>.json (also carries versions/diffs).
     * @param {string} slug - the study slug.
     */
    async loadStudyHistory(slug) {
      return _get(_studyHistoryUrl(slug));
    },

    /**
     * A tracked study file's text as of a commit. Live only — snapshot callers
     * read the `versions` map already present in loadStudyHistory's payload.
     * Returns null in snapshot mode.
     */
    async loadStudyVersion(slug, ref, path) {
      if (cfg().mode === "snapshot") return null;
      return _get("/api/study/" + encodeURIComponent(slug) + "/version"
        + "?ref=" + encodeURIComponent(ref) + "&path=" + encodeURIComponent(path));
    },

    /**
     * Unified diff of a tracked study file between two commits (b optional =
     * working tree). Live only — snapshot callers read the `diffs` map from
     * loadStudyHistory's payload. Returns null in snapshot mode.
     */
    async loadStudyDiff(slug, a, b, path) {
      if (cfg().mode === "snapshot") return null;
      var u = "/api/study/" + encodeURIComponent(slug) + "/diff"
        + "?a=" + encodeURIComponent(a) + "&path=" + encodeURIComponent(path);
      if (b) u += "&b=" + encodeURIComponent(b);
      return _get(u);
    },

    /**
     * Load the investigation (iset) detail for the given id.
     * Local mode:    fetches GET /api/investigation/<id>
     * Snapshot mode: fetches /api/investigation/<id>.json from the static bundle
     * @param {string} id - the investigation id / slug.
     */
    async loadInvestigation(id, includeArchived) {
      return _get(_isetUrl(id, includeArchived));
    },

    /**
     * Load the workspace home data.
     * Local mode:    fetches GET /api/workspace
     * Snapshot mode: fetches /api/workspace.json from the static bundle
     */
    async loadWorkspace() {
      return _get(_workspaceUrl());
    },

    /**
     * Load the Argument/Narrative overlay (RFC-0005) for an investigation:
     * {investigation, claims, edges, narrative, gaps, available}.
     * Local mode:    GET /api/argument-overlay?investigation=<slug>
     * Snapshot mode: /api/argument-overlay/<slug>.json
     * @param {string} slug - the investigation slug.
     */
    async loadArgumentOverlay(slug) {
      return _get(_argumentOverlayUrl(slug));
    },

    /**
     * Load the deterministic needs-attention scan for an investigation:
     * {investigation, items, summary}.
     * Local mode:    GET /api/needs-attention?investigation=<slug>
     * Snapshot mode: /api/needs-attention/<slug>.json from the static bundle.
     * @param {string} slug - the investigation slug.
     */
    async loadNeedsAttention(slug) {
      return _get(_needsAttentionUrl(slug));
    },

    /**
     * Load the baked study-completeness gate findings for an investigation:
     * {investigation, findings:[{study, check, level, message}, ...]}.
     * Snapshot-only: publish.py bakes /api/study-completeness/<slug>.json so the
     * published page can show a "this investigation has incomplete studies"
     * banner. In live mode there is no such endpoint (the needs-attention tab +
     * the live linter already surface it) — returns null so the banner is skipped.
     * @param {string} slug - the investigation slug.
     */
    async loadStudyCompleteness(slug) {
      if (cfg().mode !== "snapshot") return null;
      return _get(_base() + "/api/study-completeness/" + encodeURIComponent(slug) + ".json");
    },

    /**
     * Load the investigations summary list.
     * Local mode:    fetches GET /api/investigation-summaries
     * Snapshot mode: fetches /api/investigation-summaries.json from the static bundle
     */
    async loadIsetList() {
      return _get(_isetListUrl());
    },

    /**
     * Investigation graph (study nodes + typed evidence chains) for one
     * investigation. Local: GET /api/investigation-graph?investigation=<slug>.
     * Snapshot: /api/investigation-graph/<slug>.json from the static bundle.
     */
    async loadInvestigationGraph(slug, includeArchived) {
      return _get(_investigationGraphUrl(slug, includeArchived));
    },

    /**
     * Read-only L0-L5 study-reproducibility audit report.
     * Local mode:    fetches GET /api/audit
     * Snapshot mode: fetches /api/audit.json from the static bundle
     */
    async getAudit() {
      return _get(_auditUrl());
    },

    /**
     * Load the sources/inputs for a given investigation slug.
     * Local mode:    fetches GET /api/inputs?investigation=<slug>
     * Snapshot mode: fetches /api/inputs/<slug>.json from the static bundle
     * @param {string} slug - the investigation slug.
     */
    async loadInputs(slug) {
      return _get(_inputsUrl(slug || ""));
    },

    /**
     * Load the curated module catalog.
     * Local mode:    fetches GET /api/catalog
     * Snapshot mode: fetches /api/catalog.json from the static bundle
     */
    async loadCatalog() {
      return _get(_catalogUrl());
    },

    /**
     * Load the composite specs.
     * Local mode:    fetches GET /api/composites
     * Snapshot mode: fetches /api/composites.json from the static bundle
     */
    async loadComposites() {
      return _get(_compositesUrl());
    },

    /**
     * Load the discovered process/type registry.
     * Local mode:    fetches GET /api/registry (+ optional ?refresh=1)
     * Snapshot mode: fetches /api/registry.json from the static bundle
     * @param {boolean} [refresh] - when true, bypass server cache (local mode only).
     */
    async loadRegistry(refresh) {
      return _get(_registryUrl(refresh));
    },

    /**
     * Load the repo-wide data-source bundle (workspace.yaml provider hook).
     * Local mode:    fetches GET /api/data-sources
     * Snapshot mode: fetches /api/data-sources.json from the static bundle
     */
    async loadDataSources() {
      return _get(_dataSourcesUrl());
    },

    /**
     * Load the flat per-study investigations list with DAG edges.
     * Used by the studies left-rail and the Studies tab grid.
     * Local mode:    fetches GET /api/investigations
     * Snapshot mode: fetches /api/investigations.json from the static bundle
     */
    async loadInvestigationsFlat() {
      return _get(_investigationsUrl());
    },

    /**
     * Load the pre-resolved composite state for the given id.
     * Local mode:    fetches GET /api/composite-resolve?id=<id>  (no overrides)
     * Snapshot mode: fetches /api/composite-state/<id>.json from the static bundle
     * For overrides in live mode, use the raw fetch with overrides param directly.
     * @param {string} id - the composite spec id.
     */
    async loadCompositeResolve(id) {
      return _get(_compositeResolveUrl(id));
    },

    /**
     * Load the simulations index (all pre-run sims across the workspace).
     * Local mode:    fetches GET /api/simulations
     * Snapshot mode: fetches /api/simulations.json from the static bundle
     */
    async loadSimulations(opts) {
      return _get(_simulationsUrl(opts));
    },

    /**
     * Load the registered visualization/analysis classes.
     * Local mode:    fetches GET /api/visualization-classes
     * Snapshot mode: fetches /api/visualization-classes.json from the static bundle
     */
    async loadVisualizationClasses() {
      return _get(_visualizationClassesUrl());
    },

    /** Config for the live recent-runs panel ({collection}) or null (plain bundle). */
    recentRunsConfig: recentRunsConfig,

    /** PURE requests-doc → view-model row mapper (unit-testable, no browser/db). */
    recentRunRow: recentRunRow,

    /**
     * Subscribe to the runner's requests/ collection and call cb(rows) with the
     * newest-first view-model rows whenever it changes. FAIL-SOFT: returns a
     * no-op unsubscribe and NEVER fires when there is no recentRuns config or no
     * artifact `db` (ordinary local-server / plain snapshot bundle). READ-ONLY.
     * @param {function(Array):void} cb
     * @returns {function():void} unsubscribe
     */
    onRecentRuns: function (cb) {
      var conf = recentRunsConfig();
      if (!conf || typeof cb !== "function") return function () {};
      var cancelled = false;
      var unsub = function () {};
      _artifactDb().then(function (db) {
        if (cancelled || !db) return;
        try {
          unsub = db.collection(conf.collection).onSnapshot(
            function (snap) { cb(_rowsFromSnap(snap)); },
            function () { /* read error — stay silent, panel hidden */ }
          ) || function () {};
        } catch (e) { /* no-op */ }
      }, function () { /* use() rejected — no-op */ });
      return function () { cancelled = true; try { unsub(); } catch (e) {} };
    },

    /**
     * One-shot read of the runner's requests/ collection → newest-first rows.
     * FAIL-SOFT: resolves [] when there is no recentRuns config or no db.
     * @returns {Promise<Array>}
     */
    async loadRecentRuns() {
      var conf = recentRunsConfig();
      if (!conf) return [];
      var db = await _artifactDb();
      if (!db) return [];
      try {
        return _rowsFromSnap(await db.collection(conf.collection).get());
      } catch (e) { return []; }
    },
  };

  global.DataSource = DataSource;
})(window);
