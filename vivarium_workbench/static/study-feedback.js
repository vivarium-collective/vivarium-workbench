/* study-feedback.js — inline expert-feedback capture engine.
 *
 * ONE config-driven engine shared by two surfaces:
 *   1. the study detail page (loaded as an external /study-feedback.js) — a
 *      default config decorates every region across the six study tabs;
 *   2. the investigation report (this same source inlined into the
 *      self-contained downloadable HTML) — which sets window.__VIVA_FB_CONFIG__
 *      before this runs, with its own region selectors.
 *
 * A reviewer hovers any region, clicks the corner 💬, leaves a disposition
 * (👍 / ✏️) and a note. Notes collect into ONE YAML. The floating export
 * button appears in the bottom-right ONLY once something is saved, showing the
 * count; it opens a tray with Export / Copy and (live only) Save to workspace.
 *
 * Works identically on the LIVE workbench and the READ-ONLY published bundle /
 * downloaded report: collection + export are pure client-side (localStorage);
 * only "Save to workspace" needs the backend and hides in snapshot mode.
 *
 * The exported YAML is the canonical ingest shape read by
 * viva_superpowers.feedback_import / feedback_tracking / feedback_actions and
 * the /viva-* responder skills:
 *
 *   meta: {investigation, study?, reviewer, generated_at, source}
 *   annotations:
 *     <section-id>:
 *       - {author, text, ts, disposition, region, group}
 *
 * Section ids prefixed `study-<slug>` attribute to that study
 * (study_feedback_actions matches `study-<slug>` and `study-<slug>-*`);
 * investigation-level sections use other prefixes and stay as report-level
 * notes.
 */

/* ──────────────────────────────────────────────────────────────────────────
 * VivaShellBridge — a tiny, reusable postMessage protocol between the workbench
 * SHELL (the top window, e.g. vivaworkbench.org/app) and an EMBEDDED workspace
 * (a study page shown in a cross-origin iframe). Feature-agnostic: a feature
 * publishes/subscribes typed messages; the bridge owns the envelope, the origin
 * handling, and the host↔embedded roles.
 *
 *   VivaShellBridge.role             "host" (top window) | "embedded" (in a frame)
 *   VivaShellBridge.on(type, fn)     subscribe; fn(payload, event); returns off()
 *   VivaShellBridge.toParent(t, p)   embedded → shell
 *   VivaShellBridge.toChildren(t, p) shell → every embedded frame that has spoken
 *
 * Envelope: {__vivaBridge: "<tag>", type, payload}. The shell targets each child
 * on the child's OWN origin (learned, browser-set, from that child's first
 * message); an embedded page targets the shell origin (from document.referrer).
 * Messages without the tag are ignored; a handler acting on sensitive data should
 * still check event.origin itself.
 *
 * It lives in study-feedback.js only because that file is already loaded on both
 * the shell and every study page (and is shell-hosted, so it updates fleet-wide
 * with no per-workspace republish). It depends on nothing in the feedback engine
 * and can be lifted into its own asset later.
 * ────────────────────────────────────────────────────────────────────────── */
(function () {
  "use strict";
  if (window.VivaShellBridge) return;
  var TAG = "viva-bridge-1";
  var handlers = {};     // type -> [fn]
  var children = [];     // host side: [{win, origin}] — origins that have spoken

  function shellOrigin() {   // embedded side: the shell origin, from the referrer
    try { return document.referrer ? new URL(document.referrer).origin : "*"; } catch (e) { return "*"; }
  }
  function post(win, origin, type, payload) {
    if (!win) return;
    try {
      win.postMessage({ __vivaBridge: TAG, type: String(type), payload: payload == null ? null : payload }, origin || "*");
    } catch (e) {}
  }
  function on(type, fn) {
    (handlers[type] = handlers[type] || []).push(fn);
    return function off() { var a = handlers[type] || []; var i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); };
  }
  function emit(type, payload, ev) {
    (handlers[type] || []).forEach(function (fn) { try { fn(payload, ev); } catch (e) {} });
  }
  window.addEventListener("message", function (ev) {
    var d = ev && ev.data;
    if (!d || d.__vivaBridge !== TAG || !d.type) return;
    // Host side: remember each child window + its (browser-set) origin the first
    // time it speaks, so toChildren can target it back on its own origin.
    if (window.self === window.top && ev.source && ev.source !== window &&
        !children.some(function (c) { return c.win === ev.source; })) {
      children.push({ win: ev.source, origin: ev.origin });
    }
    emit(d.type, d.payload, ev);
  });

  window.VivaShellBridge = {
    role: (window.self === window.top) ? "host" : "embedded",
    on: on,
    toParent: function (type, payload) {
      if (window.self !== window.top) post(window.parent, shellOrigin(), type, payload);
    },
    toChildren: function (type, payload) {
      children.forEach(function (c) { post(c.win, c.origin, type, payload); });
    },
  };
})();

(function () {
  "use strict";

  if (window.__vivaStudyFeedbackLoaded) return;
  window.__vivaStudyFeedbackLoaded = true;

  // ── generic helpers ──────────────────────────────────────────────────────────
  function val(x) {
    return typeof x === "function" ? x() : x;
  }
  function isSnapshot() {
    try {
      if (document.body && document.body.classList.contains("snapshot")) return true;
      var c = window.__DASH_CONFIG__;
      if (c && c.mode === "snapshot") return true;
    } catch (e) {}
    return false;
  }
  function nowIso() {
    return new Date().toISOString().replace(/\.\d+Z$/, "Z");
  }
  function slugify(s) {
    return (
      String(s || "")
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+|-+$/g, "")
        .slice(0, 48) || "x"
    );
  }
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
  function cssEscape(s) {
    return String(s).replace(/"/g, '\\"');
  }
  // The study detail page renders inside a full-height iframe in the SPA (the
  // outer page scrolls, not the iframe), so position:fixed would pin the
  // floating button to the iframe's document — i.e. the bottom of the content,
  // not the screen. When embedded in a same-origin iframe, mount the viewport
  // chrome (FAB + tray + toast) into the TOP window so it's fixed to the screen.
  // Standalone pages (direct study page, report, published bundle) are not
  // framed, so topDoc() === document and behavior is unchanged.
  function topDoc() {
    try {
      if (window.self !== window.top && window.top && window.top.document) return window.top.document;
    } catch (e) {}
    return document;
  }
  // True when this copy runs inside a CROSS-ORIGIN iframe — e.g. the central
  // shell at vivaworkbench.org embedding a study page (studies/<slug>) served
  // from a workspace's OWN origin: its github.io bundle (opened via /app/?data=)
  // or its subdomain. The study page loads its own baked copy of this script;
  // topDoc() can't reach the top document across origins, so it returns OURS,
  // and the viewport chrome would be built HERE — a second "Give feedback"
  // button the host can't see, plus an isolated review mode the host can't sync
  // or clear (the stray-badges bug). Same-origin embeds are fine: topDoc() is
  // the top, so chrome is built once there. The host owns feedback; stay dormant.
  function isCrossOriginEmbed() {
    if (window.self === window.top) return false;
    try { return !(window.top && window.top.document); } catch (e) { return true; }
  }
  function headingText(el) {
    var h = el.querySelector(
      "h1,h2,h3,h4,.card-h,.card-title,.figure-title,.finding-statement,.expert-question-title,.di-card-title,.followup-title,.sec-h,summary"
    );
    var t = (h && h.textContent) || el.getAttribute("aria-label") || "";
    return t.replace(/\s+/g, " ").trim().slice(0, 80);
  }
  function textKey(el, fallback) {
    return slugify(headingText(el) || fallback || "");
  }

  function reviewerName() {
    try {
      return localStorage.getItem("viva.fb.reviewer") || "";
    } catch (e) {
      return "";
    }
  }
  function setReviewerName(v) {
    try {
      localStorage.setItem("viva.fb.reviewer", v || "");
    } catch (e) {}
  }

  // ── default (study-detail) config ────────────────────────────────────────────
  function studySlug() {
    return (
      (window._study && (window._study.name || window._study.slug)) ||
      window._studyName ||
      "study"
    );
  }
  function studyInvestigation() {
    var s = window._study || {};
    var remembered = "";
    try {
      remembered = localStorage.getItem("viva.fb.inv." + slugify(studySlug())) || "";
    } catch (e) {}
    var cand =
      window.__STUDY_INVESTIGATION__ ||
      remembered ||
      s.investigation ||
      (Array.isArray(s.investigations) && s.investigations[0]) ||
      (window.__DASH_CONFIG__ && window.__DASH_CONFIG__.investigation) ||
      "";
    if (cand && typeof cand === "object") cand = cand.slug || cand.name || "";
    return cand || "";
  }

  var STUDY_TABS = {
    overview: { panel: "#panel-overview", name: "Overview", regions: [
      { sel: ".finding-card", key: function (el) { var i = el.querySelector(".finding-id"); return "finding-" + slugify((i && i.textContent) || textKey(el, "finding")); }, label: function (el) { var i = el.querySelector(".finding-id"); return "Finding " + (((i && i.textContent) || "").trim() || headingText(el)); } },
      { sel: ".ctr-block", key: function (el) { return "block-" + textKey(el, "block"); }, label: function (el) { return headingText(el) || "Overview block"; } },
      { sel: ".ov-src", key: function (el) { return "source-" + slugify((el.id || "").replace(/^sref-/, "") || textKey(el, "source")); }, label: function (el) { return "Source " + ((el.id || "").replace(/^sref-/, "") || headingText(el)); } },
    ] },
    visualize: { panel: "#panel-visualize", name: "Visualizations", regions: [
      { sel: ".figure-card", key: function (el) { var t = el.querySelector(".figure-title"); var r = el.querySelector("[data-run-id]"); return "figure-" + slugify(((t && t.textContent) || "") + "-" + ((r && r.getAttribute("data-run-id")) || "")); }, label: function (el) { var t = el.querySelector(".figure-title"); return "Figure: " + (((t && t.textContent) || "").trim() || "untitled"); } },
    ] },
    compose: { panel: "#panel-compose", name: "Model", regions: [
      { sel: ".cond-block", key: function (el) { return "model-" + slugify(el.getAttribute("data-model-composite") || textKey(el, "model")); }, label: function (el) { return "Model: " + (el.getAttribute("data-model-composite") || headingText(el) || "composite"); } },
      { sel: "#model-composite-cards > *", key: function (el) { return "composite-" + textKey(el, "composite"); }, label: function (el) { return "Composite: " + (headingText(el) || "card"); } },
      { sel: "#model-readouts-section", key: function () { return "readouts"; }, label: function () { return "Model readouts"; } },
    ] },
    simulate: { panel: "#panel-simulate", name: "Simulations", regions: [
      { sel: "#study-sim-table", key: function () { return "runs"; }, label: function () { return "Simulation runs"; } },
      { sel: "#results-summary", key: function () { return "results-summary"; }, label: function () { return "Results summary"; } },
      { sel: "#gate-results", key: function () { return "gate-results"; }, label: function () { return "Gate results"; } },
      { sel: "#study-analyses-list", key: function () { return "analyses"; }, label: function () { return "Analyses"; } },
    ] },
    audit: { panel: "#panel-audit", name: "Audit", regions: [
      { sel: ".expected-behavior-item", key: function (el) { return "test-" + slugify((el.id || "").replace(/^bt-/, "") || el.getAttribute("data-pytest-node") || textKey(el, "test")); }, label: function (el) { return "Test: " + ((el.id || "").replace(/^bt-/, "") || el.getAttribute("data-pytest-node") || headingText(el)); } },
      { sel: ".report-card-block", key: function (el) { return "report-card-" + textKey(el, "card"); }, label: function (el) { return "Report card: " + (headingText(el) || "card"); } },
      { sel: ".audit-check-item", key: function (el) { var c = el.querySelector("code"); return "check-" + slugify((c && c.textContent) || textKey(el, "check")); }, label: function (el) { var c = el.querySelector("code"); return "Check: " + (((c && c.textContent) || "").trim() || headingText(el)); } },
    ] },
    conclusions: { panel: "#panel-conclusions", name: "Decisions", regions: [
      { sel: "[data-narrative-card='conclusion_verdicts']", key: function () { return "verdicts"; }, label: function () { return "Three-track verdict"; } },
      { sel: ".expert-question-card", key: function (el) { var i = el.querySelector(".expert-question-id"); return "debt-" + slugify((i && i.textContent) || textKey(el, "debt")); }, label: function (el) { var i = el.querySelector(".expert-question-id"); return "Open debt " + (((i && i.textContent) || "").trim() || headingText(el)); } },
      { sel: ".di-card", key: function (el) { return "implication-" + textKey(el, "implication"); }, label: function (el) { return "Implication: " + (headingText(el) || "card"); } },
      { sel: ".followup-card", key: function (el) { return "followup-" + textKey(el, "followup"); }, label: function (el) { return "Follow-up: " + (headingText(el) || "study"); } },
    ] },
  };

  function defaultStudyConfig() {
    var slug = studySlug();
    var groups = [];
    var regions = [];
    Object.keys(STUDY_TABS).forEach(function (tab) {
      var t = STUDY_TABS[tab];
      groups.push({ id: tab, name: t.name });
      t.regions.forEach(function (cfg) {
        regions.push({
          scope: t.panel,
          sel: cfg.sel,
          group: tab,
          sid: (function (c, tabId) {
            return function (el) {
              return "study-" + slugify(slug) + "-" + tabId + "-" + c.key(el);
            };
          })(cfg, tab),
          label: cfg.label,
        });
      });
    });
    return {
      context: "study",
      meta: { investigation: studyInvestigation, study: slug },
      storeId: "study." + slugify(slug),
      title: "Feedback on " + slug,
      allowInvestigationEdit: true,
      groups: groups,
      regions: regions,
      groupSwitch: function (gid) {
        if (typeof window._setStudyTab === "function") {
          try { window._setStudyTab(gid); } catch (e) {}
        }
      },
    };
  }

  var CONFIG = window.__VIVA_FB_CONFIG__ || defaultStudyConfig();

  function metaInvestigation() {
    return val(CONFIG.meta && CONFIG.meta.investigation) || "";
  }
  function metaStudy() {
    return val(CONFIG.meta && CONFIG.meta.study) || "";
  }
  function groupName(gid) {
    var g = (CONFIG.groups || []).filter(function (x) { return x.id === gid; })[0];
    return (g && g.name) || gid || "Other";
  }

  // ── store (localStorage) ──────────────────────────────────────────────────────
  // Each surface (a study, the report, the SPA investigation view) persists its
  // own store keyed `viva.fb.store.<ws>.<storeId>`, with meta under
  // `viva.fb.meta.<ws>.<storeId>`. localStorage is shared across same-origin
  // frames, so the single shared button AGGREGATES every store in the workspace
  // — one count, one export ("all at once"), even when a study detail iframe and
  // the SPA investigation view are on screen together.
  // FB (this surface) = { sectionId: {note, disposition, label, group, ts} }
  var FB = {};
  // Guarantee unique section ids by checking the LIVE DOM — removed/re-rendered
  // elements don't inflate the suffix, so ids stay stable across re-renders
  // (only genuine same-view duplicates, e.g. Question + Hypothesis, get a -2).
  function uniqueSid(sid) {
    var base = sid, n = 1;
    while (document.querySelector('[data-fb-sid="' + cssEscape(sid) + '"]')) {
      n++;
      sid = base + "-" + n;
    }
    return sid;
  }
  var STORE_PREFIX = "viva.fb.store.";
  var META_PREFIX = "viva.fb.meta.";
  function WS() {
    return slugify((window.__DASH_CONFIG__ && window.__DASH_CONFIG__.workspace) || "");
  }
  function storeId() {
    return val(CONFIG.storeId) || "x";
  }
  function storeKey() {
    return STORE_PREFIX + WS() + "." + storeId();
  }
  function metaKey() {
    return META_PREFIX + WS() + "." + storeId();
  }
  var _loadedKey = null;
  function loadStore() {
    _loadedKey = storeKey();
    try {
      FB = JSON.parse(localStorage.getItem(_loadedKey) || "{}") || {};
    } catch (e) {
      FB = {};
    }
  }
  // The SPA investigation instance is long-lived across investigation switches
  // (storeId is a function of the current slug) — reload FB when it changes.
  function ensureStore() {
    if (storeKey() !== _loadedKey) loadStore();
  }
  function currentMeta() {
    return {
      investigation: metaInvestigation(),
      study: metaStudy(),
      title: val(CONFIG.title) || "",
      context: CONFIG.context || "",
      noSave: !!CONFIG.noSave,
      storeId: storeId(),
    };
  }
  function persistMeta() {
    try {
      localStorage.setItem(metaKey(), JSON.stringify(currentMeta()));
    } catch (e) {}
  }
  // Cross-origin embed → shell: push THIS surface's store up so the shell's
  // aggregate report + export include it. localStorage is per-origin, so the hub
  // shell (vivaworkbench.org) can't see a study embed's items (served from
  // viva-<ws>.vivaworkbench.org) via allStores() — this relay is the only path.
  // Same-origin frames already share localStorage, so it is a no-op there.
  function relayStoreToShell() {
    if (!isCrossOriginEmbed() || !window.VivaShellBridge) return;
    try {
      window.VivaShellBridge.toParent("feedback:store", {
        storeId: storeId(),
        entries: FB,
        meta: currentMeta(),
      });
    } catch (e) {}
  }
  function saveStore() {
    try {
      localStorage.setItem(storeKey(), JSON.stringify(FB));
    } catch (e) {}
    persistMeta();
    relayStoreToShell();
    refreshChrome();
  }
  function setFB(key, patch) {
    FB[key] = Object.assign({}, FB[key] || {}, patch);
    if (!FB[key].note && !FB[key].disposition) delete FB[key];
    saveStore();
  }
  // Aggregate every store for this workspace (investigation first, then studies).
  function allStores() {
    var pfx = STORE_PREFIX + WS() + ".";
    var out = [];
    try {
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (!k || k.indexOf(pfx) !== 0) continue;
        var entries = {};
        try { entries = JSON.parse(localStorage.getItem(k) || "{}") || {}; } catch (e) { entries = {}; }
        if (!Object.keys(entries).length) continue;
        var storeId = k.slice(pfx.length);
        var meta = {};
        try { meta = JSON.parse(localStorage.getItem(META_PREFIX + WS() + "." + storeId) || "{}") || {}; } catch (e) {}
        out.push({ storeId: storeId, meta: meta, entries: entries });
      }
    } catch (e) {}
    out.sort(function (a, b) {
      var ai = a.meta.context === "investigation" ? 0 : 1;
      var bi = b.meta.context === "investigation" ? 0 : 1;
      if (ai !== bi) return ai - bi;
      return String(a.meta.title || a.storeId).localeCompare(String(b.meta.title || b.storeId));
    });
    return out;
  }
  function totalCount() {
    return allStores().reduce(function (n, s) { return n + Object.keys(s.entries).length; }, 0);
  }
  function pickInvestigation() {
    var stores = allStores();
    for (var i = 0; i < stores.length; i++) if (stores[i].meta.context === "investigation" && stores[i].meta.investigation) return stores[i].meta.investigation;
    for (var j = 0; j < stores.length; j++) if (stores[j].meta.investigation) return stores[j].meta.investigation;
    return metaInvestigation();
  }
  function anySaveable() {
    return allStores().some(function (s) { return !s.meta.noSave; });
  }

  // ── decoration: hover 💬 corners on every region ──────────────────────────────
  function decorateRegion(el, region) {
    if (!el || el.__fbDecorated) return;
    if (el.closest(".fb-corner") || el.closest(".fb-pop") || el.closest("#fb-tray")) return;
    el.__fbDecorated = true;
    var sid, label, group;
    try { sid = region.sid(el); } catch (e) { sid = "x"; }
    sid = uniqueSid(sid);
    try { label = region.label(el); } catch (e) { label = ""; }
    group = typeof region.group === "function" ? region.group(el) : region.group || "";
    el.classList.add("fb-region");
    el.setAttribute("data-fb-sid", sid);
    el.setAttribute("data-fb-label", label || sid);
    el.setAttribute("data-fb-group", group);
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "fb-corner";
    btn.setAttribute("data-fb-sid", sid);
    btn.setAttribute("title", "Leave feedback on: " + (label || sid));
    btn.setAttribute("aria-label", "Leave feedback on " + (label || sid));
    btn.textContent = "💬";
    el.appendChild(btn);
    markCorner(sid);
  }
  function decorateAll() {
    ensureStore();
    (CONFIG.regions || []).forEach(function (region) {
      var roots = region.scope ? document.querySelectorAll(region.scope) : [document];
      for (var r = 0; r < roots.length; r++) {
        var nodes = roots[r].querySelectorAll(region.sel);
        for (var i = 0; i < nodes.length; i++) decorateRegion(nodes[i], region);
      }
    });
  }
  function markCorner(sid) {
    var has = !!FB[sid];
    document.querySelectorAll('.fb-corner[data-fb-sid="' + cssEscape(sid) + '"]').forEach(function (b) {
      b.classList.toggle("has", has);
      b.textContent = has ? "📝" : "💬";
    });
    var reg = document.querySelector('.fb-region[data-fb-sid="' + cssEscape(sid) + '"]');
    if (reg) reg.classList.toggle("fb-has", has);
  }

  // ── inline editor popover ──────────────────────────────────────────────────────
  var curPop = null;
  function closePop() {
    if (curPop) { curPop.remove(); curPop = null; }
  }
  function openEditor(sid, label, group, anchorBtn, quote, ctx) {
    closePop();
    var f = FB[sid] || {};
    var q = quote || f.quote || "";
    ctx = ctx || {};
    var section = ctx.section || f.section || undefined;
    var figure = ctx.figure || f.figure || undefined;
    var spot = ctx.spot || f.spot || undefined;  // ctx wins so a new click updates it
    var pop = document.createElement("div");
    pop.className = "fb-pop";
    pop.innerHTML =
      '<div class="fb-pop-h">' + esc(label) + "</div>" +
      (spot ? '<div class="fb-spot">📍 ' + esc(spot) + "</div>" : "") +
      (q ? '<div class="fb-quote">“' + esc(q.length > 180 ? q.slice(0, 180) + "…" : q) + '”</div>' : "") +
      '<textarea class="fb-note" rows="6" placeholder="Type your feedback for the team / AI agent — as much as you like…">' + esc(f.note || "") + "</textarea>" +
      '<div class="fb-pop-foot">' +
      '<button type="button" class="fb-clear">Clear</button>' +
      '<span class="fb-spacer"></span>' +
      '<button type="button" class="fb-done">Done</button>' +
      "</div>";
    document.body.appendChild(pop);
    curPop = pop;
    pop._anchor = anchorBtn;
    positionPop(pop, anchorBtn);

    var ta = pop.querySelector(".fb-note");
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
    ta.addEventListener("input", function () {
      setFB(sid, { note: ta.value, label: label, group: group, quote: q || undefined, section: section, figure: figure, spot: spot, ts: f.ts || nowIso() });
      markCorner(sid);
    });
    pop.querySelector(".fb-clear").addEventListener("click", function () {
      delete FB[sid]; saveStore(); markCorner(sid); closePop();
    });
    pop.querySelector(".fb-done").addEventListener("click", closePop);
  }
  function positionPop(pop, anchor) {
    var r = anchor.getBoundingClientRect();
    var w = 320;
    var left = Math.max(12, Math.min(r.right - w, window.innerWidth - w - 12));
    var top = r.bottom + 8;
    var maxTop = window.innerHeight - pop.offsetHeight - 12;
    if (top > maxTop) top = Math.max(12, r.top - pop.offsetHeight - 8);
    pop.style.left = left + "px";
    pop.style.top = top + window.scrollY + "px";
  }

  // ── free-click annotation (review mode): comment on ANY element or selection ───
  // The blocks worth anchoring a note to, widest-first. We climb from the clicked
  // node to the nearest of these so a note attaches to a figure / card / section
  // rather than a stray <span>, then fall back to a sensible text block.
  var BLOCK_SEL = [
    ".figure-card", ".finding-card", ".ctr-block", ".cond-block",
    ".report-card-block", ".expected-behavior-item", ".di-card", ".followup-card",
    ".expert-question-card", "figure", "table", ".js-plotly-plot",
    "section", "article", "li", "blockquote", "pre", "h1", "h2", "h3", "h4", "p",
  ].join(",");
  function blockFor(el) {
    if (!el || el === document.body) return null;
    var hit = el.closest && el.closest(BLOCK_SEL);
    return hit || el;
  }
  function labelForEl(el, quote) {
    try {
      var fig = el.querySelector && el.querySelector(".figure-title, figcaption");
      if (fig && fig.textContent.trim()) return "Figure: " + fig.textContent.trim().slice(0, 60);
    } catch (e) {}
    var h = headingText(el);
    if (h) return h.slice(0, 70);
    if (quote) return quote.slice(0, 60);
    var t = (el.textContent || "").trim().replace(/\s+/g, " ");
    return t ? t.slice(0, 60) : (el.tagName || "element").toLowerCase();
  }
  function currentSelectionText() {
    try {
      var s = window.getSelection ? String(window.getSelection()) : "";
      return s && s.trim().length > 1 ? s.trim() : "";
    } catch (e) { return ""; }
  }
  // Context so a note is SELF-LOCATING — the agent shouldn't have to ask "which
  // tab / which figure?". We capture the study tab (panel) and, for a figure, its
  // title + key (the figure-svg-img/chart-img `alt` carries the figure filename),
  // and ship them in the payload.
  var PANEL_NAMES = {
    "panel-overview": "Overview", "panel-visualize": "Visualizations",
    "panel-compose": "Model", "panel-simulate": "Simulations",
    "panel-audit": "Audit", "panel-conclusions": "Decide",
  };
  function sectionForEl(el) {
    var p = el.closest && el.closest('[id^="panel-"]');
    if (!p) return "";
    return PANEL_NAMES[p.id] || p.id.replace(/^panel-/, "");
  }
  function figureForEl(el) {
    var card = el.closest && el.closest(".figure-card, figure");
    if (!card) return "";
    var t = card.querySelector(".figure-title, figcaption");
    var img = card.querySelector(".figure-svg-img,.chart-img,.figure-media,img");
    // img is null for iframe-embedded (native) figures — guard, or .trim() on
    // the null short-circuit throws and aborts the whole annotation.
    var key = img ? (img.getAttribute("alt") || "").trim() : "";
    var title = (t && t.textContent.trim()) || "";
    if (title && key && title !== key) return title + " (" + key + ")";
    return title || key || "";
  }
  function freeAnnotate(targetEl, spot) {
    var quote = currentSelectionText();
    var block = blockFor(targetEl);
    if (!block) return;
    var section = sectionForEl(block);
    var figure = figureForEl(block);
    var spotText = spot ? spotPhrase(spot.xp, spot.yp) : "";
    var ctx = { section: section || undefined, figure: figure || undefined, spot: spotText || undefined };
    // Reuse an existing region (predefined or a prior free note) if this block
    // already carries one, so re-clicking edits rather than duplicates.
    var sid = block.getAttribute && block.getAttribute("data-fb-sid");
    var label, group = "";
    if (sid) {
      label = block.getAttribute("data-fb-label") || sid;
      group = block.getAttribute("data-fb-group") || "";
    } else {
      // A human-readable, located label: "Visualizations › Figure: fig01a…".
      var base = figure ? ("Figure: " + figure) : labelForEl(block, quote);
      label = (section ? section + " › " : "") + base;
      sid = uniqueSid("note-" + slugify((figure || label || "x")).slice(0, 40) || "note");
      if (block.classList) block.classList.add("fb-region");
      if (block.setAttribute) {
        block.setAttribute("data-fb-sid", sid);
        block.setAttribute("data-fb-label", label);
        block.setAttribute("data-fb-group", group);
      }
    }
    // A corner marker anchors the popover; reuse this block's own if it has one
    // (re-clicking a commented block edits it instead of stacking markers).
    var anchor = block.querySelector
      ? block.querySelector('.fb-corner[data-fb-sid="' + cssEscape(sid) + '"]')
      : null;
    if (!anchor) {
      anchor = document.createElement("button");
      anchor.type = "button";
      anchor.className = "fb-corner";
      anchor.setAttribute("data-fb-sid", sid);
      anchor.textContent = "💬";
      if (block.appendChild) block.appendChild(anchor);
    }
    // For a figure-spot click, anchor the popover to the pin (in view) rather
    // than the card's far-away corner marker.
    var popAnchor = (spot && spot.anchorEl) || anchor;
    openEditor(sid, label, group, popAnchor, quote, ctx);
    markCorner(sid);
  }

  // ── review mode: a single activation toggle gates all annotation ──────────────
  // Rashmi's "more direct" ask: a button turns feedback ON for the page, and then
  // you click ANYTHING (a figure, a paragraph, a heading) — or select text — to
  // leave a note, instead of hunting for a hover corner. Off = the page is clean.
  var REVIEW = false;
  var REVIEW_KEY = "viva.fb.review";
  function reviewDocs() {
    var docs = [document];
    if (topDoc() !== document) docs.push(topDoc());
    return docs;
  }
  // Reflect REVIEW into the DOM (body class + toggle label). The study detail is
  // embedded in an iframe, so the engine runs in BOTH the iframe (regions +
  // free-click) and the top window (the toggle/FAB). We keep the flag in
  // localStorage and sync via the `storage` event so toggling in one window
  // enables clicking in the other.
  function applyReview() {
    reviewDocs().forEach(function (d) {
      if (d && d.body) d.body.classList.toggle("fb-review-on", REVIEW);
    });
    var tog = topDoc().getElementById("fb-review-toggle");
    if (tog) {
      tog.classList.toggle("on", REVIEW);
      tog.innerHTML = REVIEW
        ? '✓ Reviewing <span class="fb-rev-hint">— click anything to comment</span>'
        : '💬 Give feedback';
    }
    ensureFigureOverlays();
    ensureFigObserver();
  }

  // Figures on the Visualizations tab (and native plotly) render inside NESTED
  // IFRAMES — a click there is trapped in the inner document and never bubbles
  // out, so "click anything to comment" silently does nothing on them
  // (Overview/Model are inline DOM and work). We lay a thin click-catching
  // overlay over every embedded figure. The overlays are mounted ALWAYS (so the
  // fix never depends on review-state timing across the nested iframes) but are
  // INERT by default: CSS `pointer-events:none` lets clicks pass through to the
  // live figure, and only `body.fb-review-on` (the already-synced review class)
  // turns them clickable. So nothing is sprayed on the page until you review.
  var figObserver = null;
  var figTimer = null;
  function figureHosts() {
    var out = [];
    var frames = document.querySelectorAll(
      "iframe.figure-media-frame, .figure-card iframe, figure iframe, .figure-media-frame"
    );
    Array.prototype.forEach.call(frames, function (fr) {
      var host = (fr.closest && (fr.closest(".figure-card") || fr.closest("figure"))) || fr.parentElement;
      if (host && out.indexOf(host) < 0) out.push(host);
    });
    return out;
  }
  function ensureFigureOverlays() {
    figureHosts().forEach(function (host) {
      if (host.querySelector && host.querySelector(".fb-fig-overlay")) return;
      try {
        if (getComputedStyle(host).position === "static") host.style.position = "relative";
      } catch (e) {}
      var ov = document.createElement("div");
      ov.className = "fb-fig-overlay";
      ov.innerHTML = '<span class="fb-fig-hint">💬 click a spot to comment</span>';
      // No own click listener — the single document handler (init) owns overlay
      // clicks too, so there is no listener race that double-fires freeAnnotate.
      host.appendChild(ov);
    });
  }
  function dropPin(overlay, xp, yp) {
    if (xp == null || yp == null) return null;
    var pin = overlay.querySelector(".fb-fig-pin");
    if (!pin) {
      pin = document.createElement("div");
      pin.className = "fb-fig-pin";
      overlay.appendChild(pin);
    }
    pin.style.left = xp + "%";
    pin.style.top = yp + "%";
    return pin;
  }
  // Human phrase for a click position, so the briefing reads "upper-left (~22%
  // across, ~15% down)" rather than raw numbers.
  function spotPhrase(xp, yp) {
    if (xp == null || yp == null) return "";
    var col = xp < 33 ? "left" : xp > 66 ? "right" : "center";
    var row = yp < 33 ? "top" : yp > 66 ? "bottom" : "middle";
    var quad = (row === "middle" && col === "center") ? "center" : (row + "-" + col).replace("middle-", "").replace("-center", "");
    return quad + " (~" + xp + "% across, ~" + yp + "% down)";
  }
  function ensureFigObserver() {
    if (figObserver || !window.MutationObserver) return;
    // Figures mount async and on tab switches; a debounced observer re-covers
    // them. It ONLY adds (inert) figure overlays — never per-region corners.
    figObserver = new MutationObserver(function () {
      if (figTimer) return;
      figTimer = setTimeout(function () { figTimer = null; ensureFigureOverlays(); }, 120);
    });
    var root = document.querySelector("main.study-page") || document.body;
    if (root) figObserver.observe(root, { childList: true, subtree: true });
  }
  function setReview(on) {
    REVIEW = !!on;
    try { localStorage.setItem(REVIEW_KEY, REVIEW ? "1" : ""); } catch (e) {}
    applyReview();
    if (REVIEW) toast("Review on — click any figure, section or text to comment");
    else closePop();
  }
  function syncReviewFromStorage() {
    var on = false;
    try { on = !!localStorage.getItem(REVIEW_KEY); } catch (e) {}
    if (on === REVIEW) return;
    REVIEW = on;
    applyReview();
    if (!REVIEW) closePop();
  }
  function toggleReview() { setReview(!REVIEW); }

  // Show/hide the shell's own feedback chrome (toggle + count FAB + tray). The
  // cross-origin study embed shows its OWN pill while it is the visible surface,
  // so the shell hides its duplicate then — and MUST restore it when you return to
  // the investigation, else the pill is gone until a refresh. Reversible: the
  // host-chrome watcher (init) drives this off body.viv-study-open.
  // True while a cross-origin study embed owns feedback and the shell has hidden
  // its own duplicate chrome. refreshChrome() reads this so a later count change
  // (the embed relaying its store) can't re-show the shell's FAB over the embed's
  // own pill. Single source of truth: whatever setHostChrome was last told.
  var _hostChromeHidden = false;
  function setHostChrome(hidden) {
    _hostChromeHidden = !!hidden;
    var TD = topDoc();
    ["fb-review-toggle", "fb-fab", "fb-tray"].forEach(function (id) {
      var el = TD.getElementById(id);
      if (el) el.style.display = hidden ? "none" : "";
    });
    if (!hidden) refreshChrome();   // re-apply count-based rules (FAB hidden at 0)
  }
  // Shell side of the VivaShellBridge handshake: a cross-origin embedded study
  // owns feedback for its own content, so hide the shell's now-duplicate chrome
  // and leave the shell out of review mode. Idempotent.
  function hideHostFeedbackChrome() {
    setHostChrome(true);
    REVIEW = false;
    try { localStorage.setItem(REVIEW_KEY, ""); } catch (e) {}
    applyReview();
  }

  // ── floating button + tray (singleton in the TOP window; aggregates stores) ───
  function buildChrome() {
    var TD = topDoc();
    if (TD.getElementById("fb-fab")) { refreshChrome(); return; } // one shared button
    var toggle = TD.createElement("button");
    toggle.id = "fb-review-toggle";
    toggle.type = "button";
    toggle.title = "Turn feedback on, then click anything on the page to comment";
    toggle.innerHTML = "💬 Give feedback";
    toggle.addEventListener("click", toggleReview);
    TD.body.appendChild(toggle);
    var fab = TD.createElement("button");
    fab.id = "fb-fab";
    fab.type = "button";
    fab.title = "Review & export collected feedback";
    fab.innerHTML = '💬 Feedback <span id="fb-count">0</span>';
    fab.addEventListener("click", toggleTray);
    TD.body.appendChild(fab);
    var tray = TD.createElement("div");
    tray.id = "fb-tray";
    tray.hidden = true;
    TD.body.appendChild(tray);
    refreshChrome();
  }
  function refreshChrome() {
    var TD = topDoc();
    var n = totalCount();
    var fab = TD.getElementById("fb-fab");
    if (fab) {
      // Appears only when there IS feedback — and never while a cross-origin embed
      // owns the visible pill (else the shell FAB paints over the embed's own pill
      // and eats the export click: the hub "extra button on top" occlusion bug).
      fab.style.display = (n > 0 && !_hostChromeHidden) ? "flex" : "none";
      var c = fab.querySelector("#fb-count");
      if (c) c.textContent = n;
    }
    var tray = TD.getElementById("fb-tray");
    if (tray && !_hostChromeHidden) {
      if (n === 0) tray.hidden = true;
      if (!tray.hidden) renderTray();
    }
  }
  function toggleTray() {
    var tray = topDoc().getElementById("fb-tray");
    if (!tray) return;
    tray.hidden = !tray.hidden;
    if (!tray.hidden) renderTray();
  }
  function renderTray() {
    var tray = topDoc().getElementById("fb-tray");
    if (!tray) return;
    var stores = allStores();

    var html = '<div class="fb-tray-h"><b>Feedback</b>' +
      '<button type="button" class="fb-tray-x" title="Close">✕</button></div>';
    html += '<div class="fb-tray-meta"><label>Reviewer <input id="fb-reviewer" type="text" value="' +
      esc(reviewerName()) + '" placeholder="your name"></label></div>';

    if (!stores.length) {
      html += '<div class="fb-tray-empty">No notes yet. Click <b>💬 Give feedback</b> (bottom-right), then click any figure, section or selected text to comment.</div>';
    } else {
      html += '<div class="fb-tray-list">';
      stores.forEach(function (s) {
        var gtitle = s.meta.title || (s.meta.study ? "Study: " + s.meta.study : s.meta.investigation || s.storeId);
        html += '<div class="fb-tray-group">' + esc(gtitle) + "</div>";
        Object.keys(s.entries).sort().forEach(function (sid) {
          var e = s.entries[sid];
          var disp = e.disposition === "ok" ? "👍" : e.disposition === "revise" ? "✏️" : "•";
          html += '<div class="fb-item" data-store="' + esc(s.storeId) + '" data-sid="' + esc(sid) + '">' +
            '<span class="fb-item-disp">' + disp + "</span>" +
            '<span class="fb-item-body"><span class="fb-item-label">' + esc(e.region || e.label || sid) + "</span>" +
            '<span class="fb-item-note">' + esc(e.note != null ? e.note : e.text || "(no note)") + "</span></span>" +
            '<button type="button" class="fb-item-del" title="Remove">✕</button></div>';
        });
      });
      html += "</div>";
    }

    html += '<div class="fb-tray-actions">' +
      '<button type="button" id="fb-export">⬇ Export .yaml</button>' +
      '<button type="button" id="fb-copy">⧉ Copy</button>' +
      (!isSnapshot() ? '<button type="button" id="fb-agent">→ Send to agent</button>' : "") +
      // "Post issue" works in both modes: live goes through the backend (which can
      // resolve the repo + auth); a read-only bundle builds a client-side GitHub
      // "new issue" compose URL from the published repo slug (no backend).
      '<button type="button" id="fb-issue">⊕ Post issue</button>' +
      (!isSnapshot() && anySaveable() ? '<button type="button" id="fb-save">⤴ Save to workspace</button>' : "") +
      "</div>";
    tray.innerHTML = html;

    tray.querySelector(".fb-tray-x").addEventListener("click", toggleTray);
    var rev = tray.querySelector("#fb-reviewer");
    if (rev) rev.addEventListener("input", function () { setReviewerName(rev.value); });
    tray.querySelectorAll(".fb-item").forEach(function (row) {
      var sid = row.getAttribute("data-sid");
      var store = row.getAttribute("data-store");
      row.querySelector(".fb-item-body").addEventListener("click", function () { jumpTo(store, sid); });
      row.querySelector(".fb-item-del").addEventListener("click", function (ev) {
        ev.stopPropagation(); deleteItem(store, sid);
      });
    });
    tray.querySelector("#fb-export").addEventListener("click", exportYaml);
    tray.querySelector("#fb-copy").addEventListener("click", copyYaml);
    var saveBtn = tray.querySelector("#fb-save");
    if (saveBtn) saveBtn.addEventListener("click", saveToWorkspace);
    var agentBtn = tray.querySelector("#fb-agent");
    if (agentBtn) agentBtn.addEventListener("click", sendToAgent);
    var issueBtn = tray.querySelector("#fb-issue");
    if (issueBtn) issueBtn.addEventListener("click", postIssue);
  }
  function deleteItem(store, sid) {
    var key = STORE_PREFIX + WS() + "." + store;
    try {
      var o = JSON.parse(localStorage.getItem(key) || "{}") || {};
      delete o[sid];
      if (Object.keys(o).length) localStorage.setItem(key, JSON.stringify(o));
      else localStorage.removeItem(key);
    } catch (e) {}
    if (store === (CONFIG.storeId || "x")) delete FB[sid];
    markCorner(sid);
    refreshChrome();
    renderTray();
  }
  // Remove EVERY feedback item for this workspace (all stores) — used after the
  // notes have been handed off (sent to the agent / posted as an issue) so the
  // same comments aren't re-sent next time. Clears storage, the in-memory map,
  // and the on-page corner/region markers, then refreshes the chrome + tray.
  function clearAllFeedback() {
    var pfx = STORE_PREFIX + WS() + ".";
    try {
      var keys = [];
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (k && k.indexOf(pfx) === 0) keys.push(k);
      }
      keys.forEach(function (k) { localStorage.removeItem(k); });
    } catch (e) {}
    Object.keys(FB).forEach(function (sid) { delete FB[sid]; });
    document.querySelectorAll(".fb-corner.has").forEach(function (b) {
      b.classList.remove("has"); b.textContent = "💬";
    });
    document.querySelectorAll(".fb-region.fb-has").forEach(function (r) {
      r.classList.remove("fb-has");
    });
    refreshChrome();
    renderTray();
  }
  function jumpTo(store, sid) {
    // Only this surface's regions are reachable from its own engine instance;
    // items from another frame/surface simply don't scroll (cross-frame).
    var reg = document.querySelector('.fb-region[data-fb-sid="' + cssEscape(sid) + '"]');
    if (!reg) return;
    var e = FB[sid];
    if (e && e.group && typeof CONFIG.groupSwitch === "function") CONFIG.groupSwitch(e.group);
    setTimeout(function () {
      reg.scrollIntoView({ behavior: "smooth", block: "center" });
      reg.classList.add("fb-flash");
      setTimeout(function () { reg.classList.remove("fb-flash"); }, 1400);
    }, 120);
  }

  // ── YAML emit (canonical meta + annotations) ──────────────────────────────────
  function yq(s) {
    return '"' + String(s == null ? "" : s).replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\n/g, " ") + '"';
  }
  function payloadObj() {
    // Aggregate every store in the workspace into ONE canonical payload. Section
    // ids are globally unique (study-<slug>-… / investigation-…), so study notes
    // attribute to their study and investigation notes stay report-level.
    var author = reviewerName() || "reviewer";
    var annotations = {};
    var stores = allStores();
    stores.forEach(function (s) {
      Object.keys(s.entries).sort().forEach(function (sid) {
        var e = s.entries[sid];
        var entry = { author: author, text: e.note != null ? e.note : e.text || "", ts: e.ts || nowIso() };
        if (e.disposition) entry.disposition = e.disposition;
        if (e.region || e.label) entry.region = e.region || e.label;
        if (e.section) entry.section = e.section;
        if (e.figure) entry.figure = e.figure;
        if (e.spot) entry.spot = e.spot;
        if (e.quote) entry.quote = e.quote;
        if (e.group) entry.group = e.group;
        annotations[sid] = [entry];
      });
    });
    var meta = {
      investigation: pickInvestigation(),
      reviewer: author,
      generated_at: nowIso(),
      source: "workbench-inline-feedback",
    };
    // Single study in scope (no investigation store) → keep the study hint.
    if (stores.length === 1 && stores[0].meta.study) meta.study = stores[0].meta.study;
    return { meta: meta, annotations: annotations };
  }
  function genYaml() {
    var p = payloadObj();
    var L = ["meta:"];
    L.push("  investigation: " + yq(p.meta.investigation));
    if (p.meta.study) L.push("  study: " + yq(p.meta.study));
    L.push("  reviewer: " + yq(p.meta.reviewer));
    L.push("  generated_at: " + yq(p.meta.generated_at));
    L.push("  source: " + yq(p.meta.source));
    L.push("annotations:");
    var keys = Object.keys(p.annotations);
    if (!keys.length) {
      L.push("  {}  # no notes — hover a region and click 💬");
    } else {
      keys.forEach(function (sid) {
        var e = p.annotations[sid][0];
        L.push("  " + sid + ":");
        L.push("    - author: " + yq(e.author));
        L.push("      text: " + yq(e.text));
        L.push("      ts: " + yq(e.ts));
        if (e.disposition) L.push("      disposition: " + yq(e.disposition));
        if (e.region) L.push("      region: " + yq(e.region));
        if (e.group) L.push("      group: " + yq(e.group));
      });
    }
    return L.join("\n") + "\n";
  }
  function exportName() {
    return "feedback-" + slugify(pickInvestigation() || "report") + ".yaml";
  }
  function download(name, text) {
    var TD = topDoc();
    var blob = new Blob([text], { type: "application/x-yaml" });
    var url = URL.createObjectURL(blob);
    var a = TD.createElement("a");
    a.href = url;
    a.download = name;
    TD.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }
  function toast(msg, ok) {
    if (window.Toast && typeof window.Toast.show === "function") {
      window.Toast.show(msg, ok === false ? "error" : "success");
      return;
    }
    var TD = topDoc();
    var t = TD.createElement("div");
    t.className = "fb-toast" + (ok === false ? " err" : "");
    t.textContent = msg;
    TD.body.appendChild(t);
    setTimeout(function () { t.classList.add("in"); }, 10);
    setTimeout(function () { t.classList.remove("in"); setTimeout(function () { t.remove(); }, 300); }, 2600);
  }
  function exportYaml() {
    download(exportName(), genYaml());
    toast("Feedback YAML downloaded");
  }
  function copyYaml() {
    var y = genYaml();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(y).then(
        function () { toast("YAML copied to clipboard"); },
        function () { download(exportName(), y); }
      );
    } else {
      download(exportName(), y);
    }
  }
  // >>> FB_LIVE_SAVE — the only network code. The self-contained investigation
  // report must make no network calls, so render_html STRIPS this block (down to
  // a no-op) when it inlines this engine. Never show the Save button where this
  // is stripped (the report sets noSave). Do not add fetch()/"/api/" elsewhere.
  function saveToWorkspace() {
    var inv = pickInvestigation();
    if (!inv) { toast("No investigation resolved — export instead", false); return; }
    if (!totalCount()) { toast("No notes to save", false); return; }
    var payload = payloadObj();
    payload.meta.investigation = inv;
    var url = "/api/feedback-save";
    try {
      // apiUrl only prefixes the base path for an absolute "/api/..." path; a
      // bare name is returned unchanged and would POST relative to the page.
      if (window.DataSource && typeof window.DataSource.apiUrl === "function") url = window.DataSource.apiUrl("/api/feedback-save");
    } catch (e) {}
    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (res.ok && res.j && res.j.saved) toast("Saved to " + (res.j.path || "workspace"));
        else toast((res.j && res.j.error) || "Save failed", false);
      })
      .catch(function (err) { toast("Save failed: " + err, false); });
  }
  function sendToAgent() {
    if (!totalCount()) { toast("No notes to send", false); return; }
    var payload = payloadObj();
    var url = "/api/feedback-to-agent";
    try {
      if (window.DataSource && typeof window.DataSource.apiUrl === "function") url = window.DataSource.apiUrl("/api/feedback-to-agent");
    } catch (e) {}
    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (res.ok && res.j && res.j.sent) {
          toast("Sent to agent (" + (res.j.count || "?") + " note" + (res.j.count === 1 ? "" : "s") + ") — cleared");
          clearAllFeedback();  // dispatched → clear so they aren't re-sent
        } else {
          toast((res.j && res.j.error) || "Send failed", false);
        }
      })
      .catch(function (err) { toast("Send failed: " + err, false); });
  }
  // The published repo slug ("owner/repo"), for the client-side GitHub issue
  // compose URL in a read-only bundle (no backend). Resolved once, up front.
  var REPO_SLUG = "";
  function parseRepoSlug(s) {
    if (!s || typeof s !== "string") return "";
    s = s.trim();
    if (/^[\w.-]+\/[\w.-]+$/.test(s)) return s.replace(/\.git$/, "");
    var m = s.match(/github\.com[/:]([\w.-]+\/[\w.-]+?)(?:\.git)?\/?$/i);
    return m ? m[1] : "";
  }
  function prefetchRepoSlug() {
    if (REPO_SLUG) return;
    var bp = "";
    try {
      var c = window.__DASH_CONFIG__;
      if (c && c.repo) REPO_SLUG = parseRepoSlug(c.repo);
      bp = (c && c.basePath) || "";
    } catch (e) {}
    if (REPO_SLUG) return;
    // config.json is ALWAYS written by publish ({repo, commit}); snapshot.json's
    // source.repo_slug only when a publish.yaml provides it. Try both; first wins.
    try {
      fetch(bp + "/config.json").then(function (r) { return r.ok ? r.json() : null; }).then(function (j) {
        if (!REPO_SLUG && j && j.repo) REPO_SLUG = parseRepoSlug(j.repo);
      }).catch(function () {});
    } catch (e) {}
    try {
      if (window.DataSource && typeof window.DataSource.snapshot === "function") {
        window.DataSource.snapshot().then(function (s) {
          if (REPO_SLUG) return;
          var src = (s && s.source) || {};
          REPO_SLUG = parseRepoSlug(src.repo_slug || src.repo_url || "");
        }).catch(function () {});
      }
    } catch (e) {}
  }
  // Read-only bundle: open a prefilled GitHub "new issue" page (no backend). The
  // reviewer approves + submits it on GitHub. GitHub caps the compose URL (~8 KB);
  // when the body is too large we download the YAML and prefill a short note that
  // asks them to attach/paste it.
  function postIssueCompose() {
    if (!REPO_SLUG) prefetchRepoSlug();
    if (!REPO_SLUG) { toast("No repo in this bundle — export .yaml and attach it instead", false); exportYaml(); return; }
    var title = "Feedback: " + (pickInvestigation() || studySlug() || "study");
    var body = genYaml();
    var base = "https://github.com/" + REPO_SLUG + "/issues/new";
    var url = base + "?title=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(body);
    if (url.length > 7500) {
      download(exportName(), body);
      var note = "Feedback was downloaded as `" + exportName() + "` (too large to prefill) — paste its contents below.\n\n```yaml\n\n```";
      url = base + "?title=" + encodeURIComponent(title) + "&body=" + encodeURIComponent(note);
      toast("Feedback downloaded — paste it into the issue draft");
    } else {
      toast("Opening a GitHub issue draft — review and submit it there");
    }
    try { window.open(url, "_blank", "noopener"); } catch (e) {}
  }
  function postIssue() {
    if (!totalCount()) { toast("No notes to post", false); return; }
    // Read-only bundle (hub / published): no backend, so build the compose URL
    // client-side from the published repo slug.
    if (isSnapshot()) { postIssueCompose(); return; }
    var payload = payloadObj();
    var url = "/api/feedback-to-issue";
    try {
      if (window.DataSource && typeof window.DataSource.apiUrl === "function") url = window.DataSource.apiUrl("/api/feedback-to-issue");
    } catch (e) {}
    // Open a blank tab synchronously (inside the click gesture) so the popup
    // isn't blocked; point it at the compose URL once the server returns it.
    // (No "noopener" here: that makes window.open return null, so we couldn't
    // set the tab's location afterwards. Open about:blank, then sever opener.)
    var win = null;
    try { win = window.open("about:blank", "_blank"); if (win) win.opener = null; } catch (e) {}
    toast("Opening a GitHub issue draft…");
    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (res.ok && res.j && res.j.url) {
          // A prefilled compose page — the reviewer approves and submits it on
          // GitHub. Do NOT clear: nothing is filed until they hit submit there.
          if (win) { win.location = res.j.url; } else { try { window.open(res.j.url, "_blank", "noopener"); } catch (e) {} }
          toast("Opened a GitHub issue draft — review and submit it there");
        } else {
          if (win) { try { win.close(); } catch (e) {} }
          toast((res.j && res.j.error) || "Could not open issue draft", false);
        }
      })
      .catch(function (err) { if (win) { try { win.close(); } catch (e) {} } toast("Could not open issue draft: " + err, false); });
  }
  // <<< FB_LIVE_SAVE

  // ── styles ─────────────────────────────────────────────────────────────────────
  function injectStyle() {
    if (document.getElementById("fb-style")) return;
    var css = [
      ".fb-region{position:relative;}",
      ".fb-corner{position:absolute;top:4px;right:4px;z-index:6;width:26px;height:26px;padding:0;border:none;border-radius:7px;",
      "  background:var(--card,#fff);box-shadow:0 1px 4px rgba(0,0,0,.18);cursor:pointer;font-size:14px;line-height:26px;text-align:center;",
      "  opacity:0;pointer-events:none;transform:translateY(-2px);transition:opacity .12s,transform .12s;}",
      // Per-region corner markers belong to the review flow ONLY: they are hidden
      // and inert during normal browsing (so a block you once commented on doesn't
      // keep a lingering hover-💬), and appear only once the bottom-right "Give
      // feedback" toggle turns review on. The bottom-right tray/FAB stays the one
      // feedback entry point outside review.
      "body.fb-review-on .fb-corner{pointer-events:auto;}",
      "body.fb-review-on .fb-region:hover>.fb-corner,body.fb-review-on .fb-corner:focus{opacity:.92;transform:none;}",
      "body.fb-review-on .fb-corner:hover{opacity:1;box-shadow:0 2px 8px rgba(0,0,0,.28);}",
      "body.fb-review-on .fb-corner.has{opacity:1;background:#2d6cdf;}",
      "body.fb-review-on .fb-region.fb-has{box-shadow:inset 0 0 0 1.5px rgba(45,108,223,.45);border-radius:8px;}",
      ".fb-region.fb-flash{outline:2px solid #2d6cdf;outline-offset:2px;transition:outline .2s;}",
      ".fb-pop{position:absolute;z-index:99999;width:320px;max-width:calc(100vw - 24px);background:var(--card,#fff);color:var(--ink,#111);",
      "  border:1px solid var(--line,#ddd);border-radius:12px;box-shadow:0 10px 34px rgba(0,0,0,.28);padding:12px;font-size:13px;}",
      ".fb-pop-h{font-weight:600;margin-bottom:8px;font-size:13px;line-height:1.3;}",
      ".fb-note{width:100%;box-sizing:border-box;border:1px solid var(--line,#ddd);border-radius:8px;padding:7px 9px;font:inherit;resize:vertical;background:var(--bg,#fff);color:var(--ink,#111);}",
      ".fb-pop-foot{display:flex;align-items:center;gap:8px;margin-top:9px;}",
      ".fb-pop-foot .fb-spacer{flex:1;}",
      ".fb-pop-foot button{padding:6px 12px;border:1px solid var(--line,#ddd);border-radius:7px;background:var(--bg,#f2f2f4);cursor:pointer;font-size:12px;color:var(--ink,#111);}",
      ".fb-pop-foot .fb-done{background:#2d6cdf;border-color:#2d6cdf;color:#fff;}",
      // FAB stacks just above the always-on review toggle (both bottom-right).
      "#fb-fab{position:fixed;right:18px;bottom:66px;z-index:99998;padding:10px 15px;border:none;border-radius:22px;",
      "  background:#2d6cdf;color:#fff;font-size:13px;font-weight:600;cursor:pointer;box-shadow:0 4px 16px rgba(45,108,223,.4);display:none;gap:7px;align-items:center;}",
      "#fb-fab #fb-count{background:rgba(255,255,255,.26);border-radius:10px;padding:0 7px;min-width:14px;text-align:center;font-size:12px;}",
      "#fb-tray{position:fixed;right:18px;bottom:114px;z-index:99998;width:360px;max-width:calc(100vw - 24px);max-height:72vh;overflow:auto;",
      "  background:var(--card,#fff);color:var(--ink,#111);border:1px solid var(--line,#ddd);border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.3);}",
      ".fb-tray-h{display:flex;align-items:center;justify-content:space-between;padding:12px 14px;border-bottom:1px solid var(--line,#eee);position:sticky;top:0;background:var(--card,#fff);}",
      ".fb-tray-x{border:none;background:none;cursor:pointer;font-size:15px;color:var(--ink-2,#666);}",
      ".fb-tray-meta{display:flex;gap:10px;padding:10px 14px;border-bottom:1px solid var(--line,#eee);}",
      ".fb-tray-meta label{flex:1;font-size:11px;color:var(--ink-2,#666);display:flex;flex-direction:column;gap:3px;}",
      ".fb-tray-meta input{border:1px solid var(--line,#ddd);border-radius:6px;padding:5px 7px;font:inherit;font-size:12px;background:var(--bg,#fff);color:var(--ink,#111);}",
      ".fb-tray-list{padding:6px 8px;}",
      ".fb-tray-group{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--ink-2,#888);padding:9px 8px 3px;}",
      ".fb-item{display:flex;gap:8px;align-items:flex-start;padding:7px 8px;border-radius:8px;cursor:pointer;}",
      ".fb-item:hover{background:var(--bg,#f5f6f8);}",
      ".fb-item-disp{font-size:13px;line-height:1.3;}",
      ".fb-item-body{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;}",
      ".fb-item-label{font-size:12px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}",
      ".fb-item-note{font-size:12px;color:var(--ink-2,#666);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;}",
      ".fb-item-del{border:none;background:none;cursor:pointer;color:var(--ink-2,#999);font-size:12px;}",
      ".fb-tray-actions{display:flex;gap:7px;padding:11px 14px;border-top:1px solid var(--line,#eee);position:sticky;bottom:0;background:var(--card,#fff);flex-wrap:wrap;}",
      ".fb-tray-actions button{flex:1;min-width:92px;padding:8px 6px;border:1px solid var(--line,#ddd);border-radius:8px;background:var(--bg,#f2f2f4);cursor:pointer;font-size:12px;color:var(--ink,#111);}",
      ".fb-tray-actions button.primary{background:#2d6cdf;border-color:#2d6cdf;color:#fff;}",
      ".fb-toast{position:fixed;left:50%;bottom:28px;transform:translateX(-50%) translateY(12px);z-index:100000;background:#1f9d55;color:#fff;",
      "  padding:9px 16px;border-radius:9px;font-size:13px;box-shadow:0 6px 20px rgba(0,0,0,.3);opacity:0;transition:opacity .25s,transform .25s;}",
      ".fb-toast.in{opacity:1;transform:translateX(-50%) translateY(0);}",
      ".fb-toast.err{background:#d23f3f;}",
      // review-mode activation toggle: bottom-right corner, integrated as the
      // base of the feedback stack (the FAB sits directly above it).
      "#fb-review-toggle{position:fixed;right:18px;bottom:18px;z-index:99998;padding:10px 15px;border:1px solid var(--line,#d6d9e0);",
      "  border-radius:22px;background:var(--card,#fff);color:var(--ink,#1a1a1a);font-size:13px;font-weight:600;cursor:pointer;",
      "  box-shadow:0 4px 16px rgba(0,0,0,.18);display:flex;gap:7px;align-items:center;}",
      "#fb-review-toggle.on{background:#2d6cdf;border-color:#2d6cdf;color:#fff;box-shadow:0 4px 18px rgba(45,108,223,.45);}",
      "#fb-review-toggle .fb-rev-hint{font-weight:400;opacity:.9;font-size:12px;}",
      // review ON: show the clickable affordance across the page
      "body.fb-review-on{cursor:crosshair;}",
      "body.fb-review-on .fb-region{cursor:pointer;}",
      "body.fb-review-on .figure-card:hover,body.fb-review-on .finding-card:hover,body.fb-review-on .cond-block:hover,",
      "body.fb-review-on figure:hover,body.fb-review-on .js-plotly-plot:hover,body.fb-review-on section:hover,",
      "body.fb-review-on p:hover,body.fb-review-on li:hover,body.fb-review-on table:hover{outline:2px dashed rgba(45,108,223,.5);outline-offset:3px;border-radius:4px;}",
      // click-catching overlay over embedded (iframe) figures. Mounted always,
      // but INERT (pointer-events:none → clicks pass through to the live figure)
      // until review mode turns it clickable via the synced body class.
      ".fb-fig-overlay{position:absolute;inset:0;z-index:6;cursor:crosshair;background:transparent;transition:background .12s;border-radius:4px;pointer-events:none;}",
      "body.fb-review-on .fb-fig-overlay{pointer-events:auto;}",
      "body.fb-review-on .fb-fig-overlay:hover{background:rgba(45,108,223,.09);outline:2px dashed rgba(45,108,223,.55);outline-offset:-2px;}",
      ".fb-fig-hint{position:absolute;top:8px;right:8px;background:#2d6cdf;color:#fff;font-size:11px;font-weight:600;",
      "  padding:3px 9px;border-radius:12px;box-shadow:0 2px 8px rgba(0,0,0,.2);opacity:0;transition:opacity .12s;pointer-events:none;}",
      "body.fb-review-on .fb-fig-overlay:hover .fb-fig-hint{opacity:1;}",
      // pin marking exactly where the reviewer clicked inside a figure
      ".fb-fig-pin{position:absolute;width:14px;height:14px;margin:-7px 0 0 -7px;border-radius:50%;background:#2d6cdf;",
      "  border:2px solid #fff;box-shadow:0 1px 5px rgba(0,0,0,.4);z-index:7;pointer-events:none;}",
      ".fb-spot{font-size:12px;font-weight:600;color:#2d6cdf;margin:0 0 8px;}",
      ".fb-quote{font-size:12px;font-style:italic;color:var(--ink-2,#555);background:var(--bg,#f5f6f8);border-left:3px solid #2d6cdf;",
      "  padding:5px 9px;margin:0 0 8px;border-radius:0 6px 6px 0;max-height:72px;overflow:auto;}",
      "@media print{.fb-corner,#fb-fab,#fb-tray,.fb-pop,#fb-review-toggle,.fb-fig-overlay{display:none !important;}}",
    ].join("\n");
    // Inject into this document (regions/corners/popover live here) AND the top
    // document (where the FAB/tray/toast are mounted when embedded in an iframe).
    [document, topDoc()].forEach(function (doc) {
      if (!doc || doc.getElementById("fb-style")) return;
      var st = doc.createElement("style");
      st.id = "fb-style";
      st.textContent = css;
      (doc.head || doc.documentElement).appendChild(st);
    });
  }

  // ── wiring ───────────────────────────────────────────────────────────────────
  function init() {
    if (!CONFIG || !CONFIG.regions || !CONFIG.regions.length) return;
    // study page gate: only run on an actual study page for the default config
    if (CONFIG.context === "study" && !document.querySelector("#panel-overview")) return;
    // Cross-origin embed (the hub shell showing a workspace's study page in its
    // iframe): the shell can't reach INTO us (different origin), and review state
    // lives in per-origin localStorage, so the shell's toggle could never drive
    // our content (that was the "Reviewing does nothing on the hub" bug). Instead
    // we run feedback SELF-CONTAINED here — our own chrome, local save + a
    // client-side "Post issue" — and tell the shell, over VivaShellBridge, to drop
    // its own now-duplicate toggle so exactly one owner remains.
    var xOriginEmbed = isCrossOriginEmbed();
    injectStyle();
    loadStore();
    buildChrome();
    // No always-on per-region corners: review mode (the "Give feedback" toggle)
    // lets you click ANY element to comment, so nothing is sprayed across the page.
    // Embedded figures get inert click-catchers up front (CSS-gated by review).
    ensureFigureOverlays();
    ensureFigObserver();
    [300, 1200].forEach(function (ms) { setTimeout(ensureFigureOverlays, ms); });
    // Default to NOT in feedback mode on workbench entry. Review is opt-in per
    // session: the TOP window (the workbench SPA, or a standalone report / study
    // page) and a CROSS-ORIGIN embed (its own origin, unsynced from the shell)
    // both clear any stale flag on load, so re-entering never lands you in
    // Reviewing mode with clicks hijacked. A SAME-ORIGIN study iframe instead
    // INHERITS the live top-window state, so the shared toggle still drives it.
    if (window.self === window.top || xOriginEmbed) {
      try { localStorage.setItem(REVIEW_KEY, ""); } catch (e) {}
    }
    // Share review state across the study iframe and the top window.
    syncReviewFromStorage();
    window.addEventListener("storage", function (ev) {
      if (!ev || ev.key === REVIEW_KEY) syncReviewFromStorage();
    });
    // In a read-only bundle, "Post issue" opens a client-side GitHub compose URL
    // (no backend) — resolve the repo slug up front so the click handler can open
    // the tab synchronously (popup-blocker safe).
    if (isSnapshot()) prefetchRepoSlug();
    // VivaShellBridge handshake: a cross-origin embed announces it OWNS feedback
    // for its content; the shell, hearing that, drops its duplicate toggle so the
    // self-contained one inside the study iframe is the only owner.
    if (window.VivaShellBridge) {
      if (xOriginEmbed) {
        window.VivaShellBridge.toParent("feedback:owned", {});
        // Push any feedback already saved in this embed up to the shell's
        // aggregate (localStorage is per-origin), and keep it in sync on save.
        relayStoreToShell();
      } else if (window.self === window.top) {
        // Track whether a CROSS-ORIGIN embed has claimed feedback ownership. Only
        // then may the host-chrome watcher hide the shell pill on viv-study-open —
        // a SAME-ORIGIN study shares the top chrome (no separate embed pill), so
        // hiding there would wrongly leave no pill at all.
        var embedOwnsFeedback = false;
        window.VivaShellBridge.on("feedback:owned", function () {
          embedOwnsFeedback = true;
          hideHostFeedbackChrome();
        });
        // Merge a cross-origin embed's feedback store into THIS window's
        // localStorage so allStores() aggregates it into the one report + export.
        window.VivaShellBridge.on("feedback:store", function (p) {
          if (!p || !p.storeId) return;
          try {
            var sk = STORE_PREFIX + WS() + "." + p.storeId;
            var mk = META_PREFIX + WS() + "." + p.storeId;
            if (p.entries && Object.keys(p.entries).length) localStorage.setItem(sk, JSON.stringify(p.entries));
            else localStorage.removeItem(sk);
            if (p.meta) localStorage.setItem(mk, JSON.stringify(p.meta));
          } catch (e) {}
          refreshChrome();
        });
        // The embed hid the shell's duplicate chrome while the study was the
        // visible surface; restore it the moment the study surface is no longer
        // open (body.viv-study-open cleared by the dock), so the feedback pill
        // returns on the investigation instead of staying gone until a refresh.
        try {
          var reHost = function () {
            setHostChrome(embedOwnsFeedback && document.body.classList.contains("viv-study-open"));
          };
          new MutationObserver(reHost).observe(document.body, { attributes: true, attributeFilter: ["class"] });
        } catch (e) {}
      }
    }

    document.addEventListener("click", function (ev) {
      var btn = ev.target.closest(".fb-corner");
      if (btn) {
        ev.preventDefault();
        ev.stopPropagation();
        var sid = btn.getAttribute("data-fb-sid");
        var reg = btn.closest(".fb-region");
        var label = (reg && reg.getAttribute("data-fb-label")) || sid;
        var group = (reg && reg.getAttribute("data-fb-group")) || "";
        openEditor(sid, label, group, btn);
        return;
      }
      // Clicks on the feedback chrome itself never annotate.
      if (ev.target.closest(".fb-pop,#fb-tray,#fb-fab,#fb-review-toggle")) return;
      // A click on an embedded figure's overlay (review mode): capture WHERE in
      // the figure, drop a pin, and anchor the editor to that pin (in view).
      var ov = REVIEW && ev.target.closest(".fb-fig-overlay");
      if (ov) {
        ev.preventDefault();
        ev.stopPropagation();
        var host = ov.closest(".figure-card") || ov.closest("figure") || ov.parentElement;
        var orr = ov.getBoundingClientRect();
        var oxp = orr.width ? Math.max(0, Math.min(100, Math.round(((ev.clientX - orr.left) / orr.width) * 100))) : null;
        var oyp = orr.height ? Math.max(0, Math.min(100, Math.round(((ev.clientY - orr.top) / orr.height) * 100))) : null;
        var pin = dropPin(ov, oxp, oyp);
        freeAnnotate(host, { xp: oxp, yp: oyp, anchorEl: pin });
        return;
      }
      // Review mode: a click on page CONTENT drops a comment there. Real controls
      // (links, buttons, inputs, tabs, the Plotly modebar) still work normally so
      // you can keep navigating the study while reviewing.
      if (REVIEW && !ev.target.closest('a[href],button,input,select,textarea,[contenteditable],[role="tab"],[role="button"],.modebar,.modebar-btn')) {
        ev.preventDefault();
        ev.stopPropagation();
        freeAnnotate(ev.target);
        return;
      }
      if (curPop && !ev.target.closest(".fb-pop,.fb-corner")) closePop();
    });
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") closePop(); });
    // On resize, REPOSITION the open popover — never close it. The study page
    // renders in an auto-growing iframe, and focusing the note textarea opens
    // the mobile keyboard; both fire resize, and closing here made the popover
    // vanish right after it opened (worse on mobile). Reposition to the anchor
    // if it's still in the DOM; otherwise leave the popover where it is.
    var _rzTimer = null;
    window.addEventListener("resize", function () {
      if (!curPop || _rzTimer) return;
      _rzTimer = setTimeout(function () {
        _rzTimer = null;
        if (curPop && curPop._anchor && curPop._anchor.isConnected) positionPop(curPop, curPop._anchor);
      }, 80);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
