// hub-url.js — pretty, shareable URLs for the published hub (vivaworkbench.org).
//
// The hub serves ONE always-latest frontend at /app/ and points it at a published
// workspace bundle via `?ws=<slug>` (a subdomain redirects here, and the hub's
// 404.html maps the pretty paths `/<ws>`, `/<ws>/<section>`, `/<ws>/branches`,
// `/<ws>/investigations/<slug>` and `/<ws>/studies/<slug>` onto `/app/?ws=…`). That
// makes the raw address after boot — `/app/?ws=viva-genesis` or the even uglier
// `/app/?data=<url-encoded>` — awkward to copy and post.
//
// This module keeps the address bar in step with what's on screen, so copying the
// URL is all it takes to share the exact view: on boot, and then whenever the open
// item changes, it rewrites the bar to the clean pretty path for the current view —
// `/viva-genesis`, `/viva-genesis/branches` on the Branch page,
// `/viva-genesis/investigations/<slug>` with an investigation open, or
// `/viva-genesis/studies/<slug>` with a study open. In-app navigation updates the
// SPA's open-item state (the dockable StudyPanel, the investigation globals) but not
// the URL, so the sync reads that state rather than the URL.
//
// The current workspace is identified by its data origin (`__DASH_CONFIG__.basePath`),
// set once at boot — so it survives this module's own bar rewrite and covers both entry
// forms (`?ws=<slug>` and the `?data=<subdomain>` the in-app switcher produces).
//
// It is gated to the published bundle (`__DASH_CONFIG__.mode === "snapshot"`) so the
// local `vwb serve` (which has no 404 router and addresses workspaces by
// `?workspace=`) is never touched. The pure core (prettyPath, hubSlugFromBase) is
// exported for node and unit-tested in tests/test_hub_url_js.py.

(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root) {
    root.VivHubUrl = api;
    if (root.document) api._init(root);
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  // Hash route (the SPA's internal #page) -> its clean, canonical path segment.
  // Mirrors the hub 404.html SECTION map (kept in step with it); the Branch panel
  // is the #github route, whose pretty name is "branches".
  var HASH_TO_SECTION = {
    investigations: "investigations",
    studies: "studies",
    simulations: "simulations",
    visualizations: "visualizations",
    resources: "resources",
    modules: "modules",
    market: "market",
    audit: "audit",
    about: "about",
    github: "branches"
  };

  function clean(s) { return (s == null ? "" : String(s)).trim(); }
  function enc(s) { return encodeURIComponent(clean(s)); }
  function bareHash(hash) { return clean(hash).replace(/^#/, ""); }

  function parseSearch(search) {
    var out = {};
    try {
      new URLSearchParams(clean(search)).forEach(function (v, k) { out[k] = v; });
    } catch (e) { /* no URLSearchParams / bad input */ }
    return out;
  }

  // The canonical pretty path for a hub view, or null when it can't be prettified
  // (no `ws` slug — an external ?data= bundle, or the local server).
  //   params: { ws, investigation, study, ... }   hash: "#github" etc.
  //   sectionInPath=false -> "/<ws>" (+ an open investigation/study — those are not
  //                          hash sections, so they go in the path; only the hash
  //                          SECTION is left off, since the hash carries it).
  //   sectionInPath=true  -> also folds the hash section into the path ("/<ws>/<section>").
  // A specific open investigation or study always wins over a mere section; an
  // investigation (the broader container) wins over a study.
  function prettyPath(params, hash, sectionInPath) {
    params = params || {};
    var ws = clean(params.ws);
    if (!ws) return null;
    var p = "/" + enc(ws);
    var inv = clean(params.investigation);
    if (inv) return p + "/investigations/" + enc(inv);
    var study = clean(params.study);
    if (study) return p + "/studies/" + enc(study);
    if (sectionInPath) {
      var section = HASH_TO_SECTION[bareHash(hash)];
      if (section) p += "/" + section;
    }
    return p;
  }

  // The hub slug for a data origin, or "" when it isn't a hub subdomain. On the hub
  // __DASH_CONFIG__.basePath is the workspace's own origin — `https://<slug>.vivaworkbench.org`
  // for both the `?ws=<slug>` and the `?data=<subdomain>` entry forms — so its subdomain
  // label is the slug. An external `?data=<url>` (a CORS bundle, or the github.io data
  // mirror) is not a hub subdomain and returns "" (left un-prettified).
  function hubSlugFromBase(base) {
    var m = /^https?:\/\/([^.\/]+)\.vivaworkbench\.org(?:[\/:?#]|$)/i.exec(clean(base));
    return m ? m[1] : "";
  }

  // ---- browser wiring (no-op under node) ----------------------------------

  // The boot ?ws= slug, captured before the first _canonicalize rewrites the bar
  // (which strips the search). Every later sync needs the slug after the bar is pretty.
  var _bootWs = "";

  function _baseOf(root) {
    return (root && root.__DASH_CONFIG__ && root.__DASH_CONFIG__.basePath) || "";
  }

  function _isHub(root) {
    var cfg = (root && root.__DASH_CONFIG__) || {};
    return cfg.mode === "snapshot";
  }

  function _wsFromPath(pathname) {
    var seg = clean(pathname).replace(/^\/+/, "").split("/")[0] || "";
    return seg === "app" ? "" : decodeURIComponent(seg); // "app" is the frontend, not a slug
  }

  function _visible(el) { return !!(el && el.offsetParent !== null); }

  // The workspace / investigation / study currently on screen, read from SPA state
  // (which in-app navigation updates but the URL does not). ws comes from the data
  // origin's subdomain (__DASH_CONFIG__.basePath — set once at boot, so it survives the
  // bar rewrite AND covers the `?data=<subdomain>` entry the switcher uses), else the
  // captured boot slug / search, else the pretty path. The most specific OPEN thing
  // wins: an open study (the dockable StudyPanel, or the classic in-page study-detail
  // panel) over an open investigation over nothing.
  function currentView(root) {
    var loc = root.location, doc = root.document;
    var params = parseSearch(loc.search);
    var ws = hubSlugFromBase(_baseOf(root)) || _bootWs || clean(params.ws) || _wsFromPath(loc.pathname);
    var view = { ws: ws };

    // Open study — the dockable StudyPanel (VivPanelDock) is authoritative here.
    var sp = root.StudyPanel;
    if (sp && typeof sp.isOpen === "function" && sp.isOpen() && clean(sp.current())) {
      view.study = sp.current(); return view;
    }
    // Classic in-page study-detail panel (non-dock path).
    if (_visible(doc.getElementById("study-detail-panel")) && clean(root._studyDetailCurrent)) {
      view.study = root._studyDetailCurrent; return view;
    }
    // Open / active investigation (set when an investigation is shown, cleared on leave).
    var inv = clean(root._currentIset) || clean(root._wsInvestigation);
    if (inv) { view.investigation = inv; return view; }

    // Boot params as a last resort (e.g. before SPA state is wired up).
    if (clean(params.investigation)) view.investigation = params.investigation;
    else if (clean(params.study)) view.study = params.study;
    return view;
  }

  // Rewrite the address bar to the pretty path for the current view. A study or
  // investigation in the path replaces the section hash; otherwise the hash carries
  // the section and is preserved, so the SPA's own hash routing is untouched.
  function _canonicalize(root) {
    if (!_isHub(root)) return;
    var loc = root.location, hist = root.history;
    if (!loc || !hist || typeof hist.replaceState !== "function") return;
    var view = currentView(root);
    var path = prettyPath(view, loc.hash, false);
    if (!path) return; // external ?data= bundle: leave /app/?data=… as-is
    var hash = (view.study || view.investigation) ? "" : clean(loc.hash);
    var target = path + hash;
    if ((loc.pathname + loc.search + loc.hash) === target) return;
    try { hist.replaceState(null, "", target); } catch (e) { /* ignore */ }
  }

  // In a published/hub bundle, reveal the rail's Vivarium-mark home button (hidden in the
  // template) so it links back to the vivaworkbench.org workspace directory. A no-op in a
  // live local workbench, where pointing at the public hub would be wrong.
  function _revealHubHome(root) {
    if (!_isHub(root)) return;
    try {
      var el = root.document.getElementById("viv-hub-home");
      if (el) el.hidden = false;
    } catch (e) { /* ignore */ }
  }

  function _init(root) {
    var doc = root.document;
    try { _bootWs = clean(parseSearch(root.location.search).ws); } catch (e) { /* ignore */ }
    function onReady() {
      _revealHubHome(root);
      _canonicalize(root);
      // The hash section changes fire hashchange; the open study/investigation lives
      // in SPA state and changes WITHOUT one (dockable StudyPanel open/close, an
      // investigation switch). Poll so the bar keeps tracking it. _canonicalize is a
      // no-op (no replaceState) whenever the pretty path is already current, so the
      // interval is cheap.
      try { root.addEventListener("hashchange", function () { _canonicalize(root); }); } catch (e) {}
      try { (root.setInterval || setInterval)(function () { _canonicalize(root); }, 700); } catch (e) {}
    }
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", onReady);
    else onReady();
  }

  return { prettyPath: prettyPath, hubSlugFromBase: hubSlugFromBase, _init: _init };
});
