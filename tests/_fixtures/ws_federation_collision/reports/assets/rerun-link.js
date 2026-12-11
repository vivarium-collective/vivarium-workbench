// Re-run links on a published study page (docs/published-study.md, "Re-run links").
//
// snapshot.json lists the few runs a reader may re-run (`studies[].rerun[]`): a document in the bundle, its SHA-256, the
// environment and version, the run length and tags. This page does not send anything. It links each one to compose-api's
// own run page (compose-api docs/webapp.md, "Re-run links"), which fetches the document from this bundle, checks the
// SHA-256, fills in the settings and leaves the reader to look at them and press Submit, as themselves.
//
// The compose-api it links to is __DASH_CONFIG__.composeApiUrl, set when the bundle was published (the named backend).
// Without it, or outside a snapshot, nothing is shown. snapshot.json is read through DataSource, as the bundle's other
// files are (it backs off and retries when the static host rate-limits a cold load).

(function (global) {
  "use strict";

  /** The run page's address for one unit; null when there is nothing safe to link. */
  function href(composeApiUrl, documentUrl, unit) {
    var base = String(composeApiUrl || "").replace(/\/+$/, "");
    if (!/^https?:\/\/[^/]/.test(base)) return null;
    // compose-api's page refuses any other scheme; a link that cannot work is not offered
    if (!/^https:\/\/[^/]/.test(String(documentUrl || ""))) return null;
    if (!unit || !unit.sha256 || !unit.environment || typeof unit.interval_time !== "number") return null;

    var query = [
      ["document", documentUrl],
      ["sha256", unit.sha256],
      ["environment", unit.environment.name],
      ["environment_version", unit.environment.version],
      ["interval_time", unit.interval_time],
    ];
    (Array.isArray(unit.tags) ? unit.tags : []).forEach(function (tag) { query.push(["tags", tag]); });
    if (unit.label) query.push(["description", unit.label]);
    return base + "/ui/simulations/new?" + query.map(function (kv) {
      return kv[0] + "=" + encodeURIComponent(String(kv[1]));
    }).join("&");
  }

  /**
   * Where the bundle keeps a unit's document: its path in snapshot.json is relative to the bundle's root. Each segment
   * is encoded, so a study directory named `a#b` is not read as a fragment by the page that fetches it.
   */
  function documentUrl(origin, basePath, relative) {
    var path = String(relative).split("/").map(encodeURIComponent).join("/");
    return String(origin || "") + String(basePath || "").replace(/\/+$/, "") + "/" + path;
  }

  function el(tag, text, className) {
    var node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  /** One unit's row: its label and cost, and the link (or why there is none). */
  function row(unit, link) {
    var line = el("div", "", "viv-rerun-row");
    line.style.cssText = "display:flex;gap:10px;flex-wrap:wrap;align-items:baseline";
    line.appendChild(el("strong", unit.label));
    if (unit.cost) line.appendChild(el("span", unit.cost, "muted"));
    if (link) {
      var a = el("a", "Re-run on compose-api ↗", "action-btn primary");
      a.href = link;
      a.target = "_blank";
      a.rel = "noopener";
      a.style.cssText = "display:inline-block;padding:5px 12px;border:1px solid;border-radius:6px;text-decoration:none";
      line.appendChild(a);
    } else {
      line.appendChild(el("span", "Re-run needs this bundle to be hosted at an https address.", "muted"));
    }
    return line;
  }

  /** Fill `host` with the study's re-run units; leave it hidden when it has none. */
  function render(host, units, cfg, loc) {
    if (!host || !units.length || !cfg.composeApiUrl) return;
    var rows = units.map(function (unit) {
      return [unit, href(cfg.composeApiUrl, documentUrl(loc.origin, cfg.basePath, unit.document), unit)];
    });
    host.textContent = "";
    // the sign-in advice goes with a link; a row with none says why instead
    if (rows.some(function (r) { return r[1]; })) {
      var note = el("div", "Opens compose-api's run page with this document and its settings filled in. " +
        "Sign in there before sending: a run sent while signed out is public and belongs to no one.", "muted");
      note.style.margin = "0 0 8px 0";
      host.appendChild(note);
    }
    rows.forEach(function (r) { host.appendChild(row(r[0], r[1])); });
    host.style.display = "";
  }

  /** Read snapshot.json and show this study's units. A study without units shows nothing; a failed read or a snapshot
   *  that is not in the shape the workbench writes, a warning. */
  function mount(host, slug) {
    var cfg = global.__DASH_CONFIG__ || {};
    if (!host || cfg.mode !== "snapshot" || !cfg.composeApiUrl) return Promise.resolve();
    return Promise.resolve()
      .then(function () { return global.DataSource.loadPublishedSnapshot(); })
      .then(function (snapshot) {
        var studies = (snapshot && snapshot.studies) || [];
        var study = studies.filter(function (s) { return s && s.slug === slug; })[0];
        render(host, (study && study.rerun) || [], cfg, global.location);
      })
      .catch(function (error) { console.warn("re-run links: not shown", error); });
  }

  global.RerunLink = { href: href, documentUrl: documentUrl, mount: mount };
})(typeof window !== "undefined" ? window : this);
