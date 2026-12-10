// hub-url.js — pretty, shareable URLs for the published hub (vivaworkbench.org).
//
// The hub serves ONE always-latest frontend at /app/ and points it at a published
// workspace bundle via `?ws=<slug>` (a subdomain redirects here, and the hub's
// 404.html maps the pretty paths `/<ws>`, `/<ws>/<section>`,
// `/<ws>/branches`, `/<ws>/investigations/<slug>` onto `/app/?ws=…`). That makes
// the raw address after boot — `/app/?ws=viva-genesis` or the even uglier
// `/app/?data=<url-encoded>` — awkward to copy and post. This module fixes the
// last hop two ways, and does nothing outside the published hub:
//
//   1. On boot it rewrites the address bar to the clean pretty path (`/viva-genesis`),
//      keeping the in-app `#section` hash so the SPA's own hash routing is untouched.
//   2. It mounts a "Share" button on the workspace header that copies the prettiest
//      permalink for the current view (e.g. `…/viva-genesis/branches` on the Branch
//      page) to the clipboard — the intuitive "post this" affordance.
//
// Both are gated to the published bundle (`__DASH_CONFIG__.mode === "snapshot"`) so
// the local `vwb serve` (which has no 404 router and addresses workspaces by
// `?workspace=`) is never touched. The pure core (prettyPath/shareHref) is exported
// for node and unit-tested in tests/test_hub_url_js.py.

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
  //   sectionInPath=false -> "/<ws>" (+ an open investigation/study, since those
  //                          are boot params that would be lost from the bar — only
  //                          the hash SECTION is left off, the hash carries it).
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

  // The absolute, shareable permalink for a location-like {origin, search, hash, href}.
  // Prettiest form (section in the path); falls back to the raw href when there is
  // no slug to prettify.
  function shareHref(loc) {
    loc = loc || {};
    var path = prettyPath(parseSearch(loc.search), loc.hash, true);
    if (!path) return clean(loc.href);
    return clean(loc.origin) + path;
  }

  // ---- browser wiring (no-op under node) ----------------------------------

  // The boot ?ws= slug, captured before _canonicalize rewrites the bar (which
  // strips the search). The Share button needs it after the bar is pretty.
  var _bootWs = "";

  function _isHub(root) {
    var cfg = (root && root.__DASH_CONFIG__) || {};
    return cfg.mode === "snapshot";
  }

  function _wsFromPath(pathname) {
    var seg = clean(pathname).replace(/^\/+/, "").split("/")[0] || "";
    return seg === "app" ? "" : decodeURIComponent(seg); // "app" is the frontend, not a slug
  }

  function _visible(el) { return !!(el && el.offsetParent !== null); }

  // The workspace / investigation / study currently on screen. In-app navigation
  // updates the SPA's open-item globals but NOT the URL, so the Share button reads
  // them here to emit a direct link. ws comes from the captured boot slug, else
  // the (pre-prettify) search, else the pretty path. A shown study/investigation
  // wins over boot params; investigation (the container) wins over study.
  function currentView(root) {
    var loc = root.location, doc = root.document;
    var params = parseSearch(loc.search);
    var view = { ws: _bootWs || clean(params.ws) || _wsFromPath(loc.pathname) };
    if (_visible(doc.getElementById("study-detail-panel")) && clean(root._studyDetailCurrent)) {
      view.study = root._studyDetailCurrent; return view;
    }
    if (_visible(doc.getElementById("investigation-detail-view")) && clean(root._currentIset)) {
      view.investigation = root._currentIset; return view;
    }
    if (clean(params.investigation)) view.investigation = params.investigation;
    else if (clean(params.study)) view.study = params.study;
    return view;
  }

  // Rewrite the address bar to the clean pretty path, preserving the hash so the
  // SPA's hash routing keeps working. Re-run on hashchange so the bar tracks the
  // current section.
  function _canonicalize(root) {
    if (!_isHub(root)) return;
    var loc = root.location, hist = root.history;
    if (!loc || !hist || typeof hist.replaceState !== "function") return;
    var path = prettyPath(parseSearch(loc.search), loc.hash, false);
    if (!path) return; // external bundle: leave /app/?data=… as-is
    var target = path + clean(loc.hash);
    if ((loc.pathname + loc.search + loc.hash) === target) return;
    try { hist.replaceState(null, "", target); } catch (e) { /* ignore */ }
  }

  function _flash(btn, root) {
    var t = btn.querySelector(".viv-share-txt");
    var o = t ? t.textContent : "";
    if (t) t.textContent = "Copied";
    btn.classList.add("is-copied");
    (root.setTimeout || setTimeout)(function () {
      if (t) t.textContent = o;
      btn.classList.remove("is-copied");
    }, 1400);
  }

  function _copy(root, btn) {
    // Build from the live SPA view (not the URL — in-app navigation doesn't
    // update it), so Share gives the direct link to the open study/investigation.
    var path = prettyPath(currentView(root), root.location.hash, true);
    var href = path ? (clean(root.location.origin) + path) : clean(root.location.href);
    var nav = root.navigator;
    try {
      if (nav && nav.clipboard && nav.clipboard.writeText) {
        nav.clipboard.writeText(href).then(function () { _flash(btn, root); },
                                           function () { _flash(btn, root); });
        return;
      }
    } catch (e) { /* fall through */ }
    _flash(btn, root);
  }

  // Mount a "Share" button next to the workspace-name header (.viv-wsp-trigger).
  function _mountShare(root) {
    if (!_isHub(root)) return;
    var doc = root.document;
    var anchor = doc.querySelector(".viv-wsp-trigger");
    if (!anchor || !anchor.parentNode || doc.getElementById("viv-share-link")) return;
    var btn = doc.createElement("button");
    btn.id = "viv-share-link";
    btn.type = "button";
    btn.className = "viv-share-link";
    btn.title = "Copy a shareable link to this view";
    btn.setAttribute("aria-label", "Copy a shareable link to this view");
    btn.innerHTML = '<span class="viv-share-ico" aria-hidden="true">\u{1F517}</span>' +
                    '<span class="viv-share-txt">Share</span>';
    btn.addEventListener("click", function () { _copy(root, btn); });
    anchor.parentNode.insertBefore(btn, anchor.nextSibling);
  }

  function _init(root) {
    var doc = root.document;
    try { _bootWs = clean(parseSearch(root.location.search).ws); } catch (e) { /* ignore */ }
    function onReady() {
      _canonicalize(root);
      _mountShare(root);
      try { root.addEventListener("hashchange", function () { _canonicalize(root); }); } catch (e) {}
    }
    if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", onReady);
    else onReady();
  }

  return { prettyPath: prettyPath, shareHref: shareHref, _init: _init };
});
