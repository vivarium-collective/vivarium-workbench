// ecosystem-map.js — the Catalog tab's "Map" facet.
//
// A cytoscape graph over the live viva-catalog ecosystem ledger
// (GET /api/ecosystem-index, served server-side so there is no cross-origin
// fetch). Nodes = catalog repos (simulators / workspaces), sized by how much
// they contain; edges = each entry's `reuses` (solid) and `simulator_refs`
// (dashed study pins). Unlike the viva-docs version this is WORKBENCH-aimed:
// clicking a node opens a panel with live Install / Uninstall (reusing the
// catalog install machinery) plus open-repo and jump-to-list actions.
//
// Ported from viva-docs docs/javascripts/catalog-map.js; cytoscape is loaded
// on demand from the CDN only when the Map facet is first opened.
(function () {
  "use strict";

  var CYTOSCAPE_SRC = "https://cdnjs.cloudflare.com/ajax/libs/cytoscape/3.30.2/cytoscape.min.js";
  // The canonical, nightly-rebuilt ecosystem ledger (kind + reuses/simulator_refs
  // + methods). viva-catalog publishes it with CORS open, so the live workbench
  // reads it directly; the server-side /api/ecosystem-index (a bundled snapshot
  // that can lag) is the offline fallback.
  var PUBLISHED_LEDGER = "https://vivarium-collective.github.io/viva-catalog/ecosystem-index.json";

  // Fallback reuse/study edges — only used if the ledger hasn't been rebuilt
  // with reuses/simulator_refs yet (per-session, not permanent).
  var SEED_EDGES = [
    { s: "viva-genesis-sim", t: "viva-cpm", kind: "reuse" },
    { s: "viva-genesis-sim", t: "viva-tellurium", kind: "reuse" },
    { s: "viva-multicell-blueprint-sim", t: "viva-cpm", kind: "reuse" },
    { s: "viva-multicell-blueprint-sim", t: "viva-munk", kind: "reuse" },
    { s: "viva-genesis", t: "viva-genesis-sim", kind: "study", ref: "0.1.5" },
    { s: "viva-multicell-blueprint", t: "viva-multicell-blueprint-sim", kind: "study", ref: "0.1.0" },
  ];

  var cy = null, DATA = null, STATUS = {}, themeObserver = null, built = false;

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function norm(s) { return String(s || "").toLowerCase().replace(/[-_\s]/g, ""); }
  function apiUrl(p) {
    return (window.DataSource && window.DataSource.apiUrl) ? window.DataSource.apiUrl(p) : p;
  }

  // ---- data -----------------------------------------------------------------
  function adaptLedger(d) {
    var repos = (d.repos || d.modules || d || []).filter(function (r) { return r.kind !== "other"; });
    var nodes = repos.map(function (r) {
      return {
        id: r.name, kind: r.kind || "other", pkg: r.package || "",
        homepage: r.homepage || r.source || "",
        p: (r.processes || []).length + (r.steps || []).length,
        c: (r.composites || []).length, s: (r.studies || []).length,
        i: (r.investigations || []).length,
        desc: (r.description || "").slice(0, 240),
      };
    });
    var ids = {}; nodes.forEach(function (n) { ids[n.id] = 1; });
    var byPkg = {}; repos.forEach(function (r) { if (r.package) byPkg[r.package] = r.name; });
    var edges = [];
    repos.forEach(function (r) {
      (r.reuses || []).forEach(function (t) {
        var tid = ids[t] ? t : byPkg[t];
        if (tid && ids[tid] && tid !== r.name) edges.push({ s: r.name, t: tid, kind: "reuse" });
      });
      (r.simulator_refs || []).forEach(function (sr) {
        var tid = ids[sr.repo] ? sr.repo : byPkg[sr.repo];
        if (tid && ids[tid] && tid !== r.name) edges.push({ s: r.name, t: tid, kind: "study", ref: sr.ref });
      });
    });
    if (!edges.length) edges = SEED_EDGES.filter(function (e) { return ids[e.s] && ids[e.t]; });
    return { nodes: nodes, edges: edges };
  }

  // Index marketplace modules by normalized name/package so a map node can be
  // matched to its install state + its install id (the name install/uninstall
  // resolve against, which may be a pbg_* package for a few back-compat repos).
  function indexStatus(payload) {
    var out = {};
    var mods = (payload && (payload.modules || payload.catalog || payload)) || [];
    if (!Array.isArray(mods)) return out;
    mods.forEach(function (m) {
      var rec = {
        name: m.name, installed: !!m.installed, kind: m.kind,
        install_source: m.install_source, installed_via: m.installed_via || [],
      };
      [m.name, m.package, m.display_name].forEach(function (k) { if (k) out[norm(k)] = rec; });
    });
    return out;
  }
  function statusFor(id) { return STATUS[norm(id)] || null; }

  function _fetchPublished() {
    return fetch(PUBLISHED_LEDGER, { cache: "no-cache" })
      .then(function (r) { return r.ok ? r.json() : { repos: [] }; })
      .catch(function () { return { repos: [] }; });
  }
  // Prefer the server endpoint (CORS-free; it now fetches + TTL-caches the
  // published ledger server-side, falling back to the bundled snapshot). Only if
  // that comes back empty do we try the published ledger directly from the
  // browser as a last resort.
  function fetchLedger() {
    return fetch(apiUrl("/api/ecosystem-index"), { cache: "no-cache" })
      .then(function (r) { return r.ok ? r.json() : { repos: [] }; })
      .then(function (d) { return (d && (d.repos || []).length) ? d : _fetchPublished(); })
      .catch(_fetchPublished);
  }

  // ---- theme ----------------------------------------------------------------
  var tok = function (v) {
    var el = $("ecomap"); if (!el) return "";
    return getComputedStyle(el).getPropertyValue(v).trim();
  };
  function total(n) { return n.p + n.c + n.s + n.i; }

  function styleArray() {
    var C = {
      sim: tok("--em-sim"), work: tok("--em-work"), other: tok("--em-other"),
      engine: tok("--em-engine"), fg: tok("--em-fg"),
      reuse: tok("--em-edge-reuse"), study: tok("--em-edge-study"),
    };
    return [
      { selector: "node", style: {
        "background-color": C.other, "label": "data(id)", "font-size": "9px",
        "color": C.fg, "text-valign": "bottom", "text-margin-y": 3, "text-max-width": "90px",
        "text-wrap": "ellipsis", "width": "mapData(sz,6,34,16,64)", "height": "mapData(sz,6,34,16,64)",
        "border-width": 0, "overlay-opacity": 0,
        "transition-property": "opacity,border-width", "transition-duration": "0.15s" } },
      { selector: 'node[kind="simulator"]', style: { "background-color": C.sim } },
      { selector: 'node[kind="workspace"]', style: { "background-color": C.work } },
      { selector: "node.installed", style: { "border-width": 3, "border-color": C.engine } },
      { selector: "edge", style: {
        "width": 1.6, "curve-style": "bezier", "target-arrow-shape": "triangle", "arrow-scale": 0.8,
        "line-color": C.reuse, "target-arrow-color": C.reuse, "opacity": 0.65 } },
      { selector: 'edge[kind="study"]', style: {
        "line-color": C.study, "target-arrow-color": C.study, "line-style": "dashed", "width": 1.8 } },
      { selector: "node:selected", style: { "border-width": 4, "border-color": C.fg } },
      { selector: ".faded", style: { "opacity": 0.12 } },
      { selector: ".hi", style: { "opacity": 1 } },
      { selector: "edge.hi", style: { "width": 2.6, "opacity": 1 } },
    ];
  }

  var LAYOUT = { name: "cose", animate: true, animationDuration: 600, idealEdgeLength: 90,
    nodeRepulsion: 9000, nodeOverlap: 14, gravity: 0.3, padding: 40, randomize: false };

  function build(d) {
    DATA = d;
    var els = d.nodes.map(function (n) {
      var st = statusFor(n.id);
      return { data: { id: n.id, kind: n.kind, sz: Math.sqrt(total(n)) },
        classes: (st && st.installed) ? "installed" : "" };
    }).concat(d.edges.map(function (e, i) {
      return { data: { id: "e" + i, source: e.s, target: e.t, kind: e.kind, ref: e.ref || "" } };
    }));
    if (cy) { try { cy.destroy(); } catch (e) {} }
    cy = window.cytoscape({
      container: $("cy"), elements: els, style: styleArray(),
      minZoom: 0.25, maxZoom: 2.5, wheelSensitivity: 0.25, layout: LAYOUT,
    });
    cy.on("tap", "node", function (e) { select(e.target); });
    cy.on("tap", function (e) { if (e.target === cy) clearSel(); });
    var nInstalled = d.nodes.filter(function (n) { var s = statusFor(n.id); return s && s.installed; }).length;
    $("ecomap-counts").textContent =
      d.nodes.length + " repos · " +
      d.nodes.filter(function (n) { return n.kind === "simulator"; }).length + " sims · " +
      nInstalled + " installed · " + d.edges.length + " links";
    var lg = $("ecomap-legend"); if (lg) lg.hidden = false;
  }

  function select(node) {
    var id = node.id();
    cy.elements().addClass("faded").removeClass("hi");
    node.closedNeighborhood().removeClass("faded").addClass("hi");
    node.removeClass("faded");
    cy.$(":selected").unselect(); node.select();
    openPanel(DATA.nodes.find(function (n) { return n.id === id; }));
  }
  function clearSel() {
    if (cy) { cy.elements().removeClass("faded hi"); cy.$(":selected").unselect(); }
    var p = $("ecomap-panel"); if (p) p.classList.remove("open");
  }

  function relList(title, items) {
    if (!items.length) return "";
    return '<div class="ecomap-relgrp"><h3>' + esc(title) + "</h3><ul>" + items.map(function (x) {
      return '<li data-go="' + esc(x.id) + '">' + esc(x.id) +
        (x.ref ? ' <span class="ecomap-ref">' + esc(x.ref) + "</span>" : "") + "</li>";
    }).join("") + "</ul></div>";
  }

  // Mirror _moduleActionFor: workspace first-party (badge), installed
  // (Uninstall, unless a transitive venv dep), available (Install), or
  // not-in-catalog (open repo only).
  function actionRow(n) {
    var st = statusFor(n.id);
    var open = '<a class="ecomap-act ecomap-act-open" target="_blank" rel="noopener" href="'
      + esc(n.homepage || ("https://github.com/vivarium-collective/" + n.id)) + '">Open repository ↗</a>';
    var view = '<button class="ecomap-act ecomap-act-view" data-view="' + esc(n.id) + '">View in list</button>';
    var primary = "";
    if (!st) {
      primary = '<span class="ecomap-badge">not in catalog</span>';
    } else if (st.kind === "workspace") {
      primary = '<span class="ecomap-badge ecomap-badge-ok">this workspace</span>';
    } else if (st.installed) {
      var transitive = (st.install_source === "venv" && (st.installed_via || []).length > 0);
      primary = '<span class="ecomap-badge ecomap-badge-ok">installed</span>'
        + (transitive ? "" : '<button class="ecomap-act ecomap-act-uninstall" data-uninstall="'
            + esc(st.name) + '">Uninstall</button>');
    } else {
      primary = '<button class="ecomap-act ecomap-act-install" data-install="' + esc(st.name)
        + '">Install into workspace</button>';
    }
    return '<div class="ecomap-actions">' + primary + view + open + "</div>";
  }

  function openPanel(n) {
    var pk = $("ecomap-pk"); pk.textContent = n.kind;
    pk.style.background = n.kind === "simulator" ? tok("--em-sim") : n.kind === "workspace" ? tok("--em-work") : tok("--em-other");
    $("ecomap-pn").textContent = n.id;
    $("ecomap-pp").textContent = n.pkg ? "import " + n.pkg : "";
    $("ecomap-pd").textContent = n.desc || "";
    $("ecomap-ps").innerHTML = [["p", "processes"], ["c", "composites"], ["s", "studies"], ["i", "investig."]]
      .map(function (kl) { return '<div class="ecomap-stat"><b>' + n[kl[0]] + "</b><span>" + kl[1] + "</span></div>"; }).join("");
    var E = DATA.edges;
    var reuses = E.filter(function (e) { return e.s === n.id && e.kind === "reuse"; }).map(function (e) { return { id: e.t }; });
    var reusedBy = E.filter(function (e) { return e.t === n.id && e.kind === "reuse"; }).map(function (e) { return { id: e.s }; });
    var pins = E.filter(function (e) { return e.s === n.id && e.kind === "study"; }).map(function (e) { return { id: e.t, ref: e.ref }; });
    var pinnedBy = E.filter(function (e) { return e.t === n.id && e.kind === "study"; }).map(function (e) { return { id: e.s, ref: e.ref }; });
    var rel = relList("Reuses engines →", reuses) + relList("Reused by ←", reusedBy) +
      relList("Pins simulator →", pins) + relList("Studied by ←", pinnedBy);
    $("ecomap-pr").innerHTML = rel || '<p class="ecomap-empty">No mapped links yet.</p>';
    $("ecomap-pr").querySelectorAll("li[data-go]").forEach(function (li) {
      li.onclick = function () {
        var t = cy.$id(li.getAttribute("data-go"));
        if (t.length) { cy.animate({ center: { eles: t }, duration: 300 }); select(t); }
      };
    });
    var act = $("ecomap-pa");
    act.innerHTML = actionRow(n);
    var ib = act.querySelector("[data-install]");
    if (ib) ib.onclick = function () {
      if (window._installFromMarketplace) window._installFromMarketplace(ib.getAttribute("data-install"));
    };
    var ub = act.querySelector("[data-uninstall]");
    if (ub) ub.onclick = function () {
      if (window._uninstallFromCatalog) window._uninstallFromCatalog(ub.getAttribute("data-uninstall"));
    };
    var vb = act.querySelector("[data-view]");
    if (vb) vb.onclick = function () {
      // Jump to the repo list, searched to this node.
      if (window._setMarketFacet) window._setMarketFacet("repo");
      var q = document.getElementById("market-search");
      if (q) { q.value = vb.getAttribute("data-view"); if (window._renderMarket) window._renderMarket(); }
    };
    $("ecomap-panel").classList.add("open");
  }

  function wireControls() {
    $("ecomap-px").onclick = clearSel;
    $("ecomap-q").addEventListener("input", function (e) {
      var v = e.target.value.trim().toLowerCase();
      if (!cy) return;
      if (!v) { cy.elements().removeClass("faded hi"); return; }
      cy.nodes().forEach(function (n) {
        var m = n.id().toLowerCase().indexOf(v) !== -1;
        n.toggleClass("faded", !m); n.toggleClass("hi", m);
      });
      cy.edges().addClass("faded");
    });
    $("ecomap-chips").addEventListener("click", function (e) {
      var b = e.target.closest(".ecomap-chip"); if (!b || !cy) return;
      var on = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", on);
      cy.nodes('[kind="' + b.getAttribute("data-kind") + '"]').style("display", on ? "element" : "none");
    });
    $("ecomap-reflow").onclick = function () { if (cy) cy.layout(LAYOUT).run(); };
  }

  function watchTheme() {
    if (themeObserver) themeObserver.disconnect();
    themeObserver = new MutationObserver(function () { if (cy) cy.style(styleArray()); });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  function loadCytoscape() {
    return new Promise(function (resolve, reject) {
      if (window.cytoscape) return resolve();
      var s = document.createElement("script");
      s.src = CYTOSCAPE_SRC; s.onload = resolve; s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  var SKELETON =
    '<div class="ecomap" id="ecomap">' +
    '  <div class="ecomap-bar">' +
    '    <span class="ecomap-counts" id="ecomap-counts">Loading the ecosystem…</span>' +
    '    <input class="ecomap-search" id="ecomap-q" type="search" placeholder="Search repos…" autocomplete="off" aria-label="Search repositories">' +
    '    <div class="ecomap-chips" id="ecomap-chips">' +
    '      <button class="ecomap-chip" data-kind="simulator" aria-pressed="true"><span class="ecomap-dot" data-k="simulator"></span>Simulators</button>' +
    '      <button class="ecomap-chip" data-kind="workspace" aria-pressed="true"><span class="ecomap-dot" data-k="workspace"></span>Workspaces</button>' +
    '    </div>' +
    '    <button class="ecomap-btn" id="ecomap-reflow" type="button">Reflow</button>' +
    '  </div>' +
    '  <div class="ecomap-stage">' +
    '    <div id="cy"></div>' +
    '    <aside class="ecomap-legend" id="ecomap-legend" hidden>' +
    '      <div class="ecomap-row"><span class="ecomap-sw" data-k="simulator"></span>Simulator / engine</div>' +
    '      <div class="ecomap-row"><span class="ecomap-sw" data-k="workspace"></span>Workspace (studies)</div>' +
    '      <div class="ecomap-row"><span class="ecomap-sw ecomap-sw-installed"></span>Installed here</div>' +
    '      <div class="ecomap-row"><span class="ecomap-ln ecomap-ln-reuse"></span>reuses →</div>' +
    '      <div class="ecomap-row"><span class="ecomap-ln ecomap-ln-study"></span>studies pin →</div>' +
    '    </aside>' +
    '    <aside class="ecomap-panel" id="ecomap-panel" aria-live="polite">' +
    '      <button class="ecomap-x" id="ecomap-px" type="button" aria-label="Close">&times;</button>' +
    '      <span class="ecomap-pkind" id="ecomap-pk"></span>' +
    '      <h2 id="ecomap-pn"></h2>' +
    '      <div class="ecomap-pkg" id="ecomap-pp"></div>' +
    '      <div class="ecomap-desc" id="ecomap-pd"></div>' +
    '      <div class="ecomap-stats" id="ecomap-ps"></div>' +
    '      <div class="ecomap-act-row" id="ecomap-pa"></div>' +
    '      <div class="ecomap-rel" id="ecomap-pr"></div>' +
    '    </aside>' +
    '  </div>' +
    '</div>';

  function init(host) {
    if (!host) host = document.getElementById("market-results");
    if (!host) return;
    // Idempotent: _renderMarket() can fire repeatedly while the Map facet is
    // open (e.g. a stray re-render). If the graph is already mounted in this
    // host, just refit it instead of tearing down + refetching the ledger.
    if (cy && host.querySelector("#cy")) { try { cy.resize(); cy.fit(undefined, 40); } catch (e) {} return; }
    // (Re)mount the skeleton into the host each time the facet opens.
    host.innerHTML = SKELETON;
    built = true;
    wireControls();
    watchTheme();
    Promise.all([
      fetchLedger(),
      fetch(apiUrl("/api/marketplace"), { cache: "no-cache" }).then(function (r) { return r.ok ? r.json() : {}; }).catch(function () { return {}; }),
    ]).then(function (res) {
      STATUS = indexStatus(res[1]);
      return loadCytoscape().then(function () {
        var adapted = adaptLedger(res[0]);
        if (!adapted.nodes.length) {
          $("ecomap-counts").textContent = "The ecosystem ledger is empty (viva_catalog not installed?).";
          return;
        }
        build(adapted);
      });
    }).catch(function () {
      var c = $("ecomap-counts"); if (c) c.textContent = "Could not load the ecosystem ledger.";
    });
  }

  function destroy() {
    if (cy) { try { cy.destroy(); } catch (e) {} cy = null; }
    if (themeObserver) { themeObserver.disconnect(); themeObserver = null; }
    built = false;
  }

  window.EcoMap = { init: init, destroy: destroy, isBuilt: function () { return built; } };

  // ===========================================================================
  // Methods facet — simulators grouped by simulation method (formalism).
  // Same ledger + install wiring; a grouped, scannable list rather than a graph.
  // ===========================================================================
  // Coverage-matrix state: formalism (rows) × a switchable column axis. The axis
  // vocabularies + labels come from the ledger's method_axes.
  var _mState = { repos: [], axes: null };
  var _methodsAxis = "space";   // space | scale | stoch
  var AXIS_LABEL = { space: "spatial rep.", scale: "biological scale", stoch: "stochasticity" };
  function shadeCell(n, max) {
    var t = max > 0 ? n / max : 0;
    var a = (0.14 + 0.74 * t).toFixed(3);
    return "background:rgba(37,99,235," + a + ");color:" + (t > 0.55 ? "#fff" : "#1e3a8a") + ";";
  }

  // Install / uninstall / open actions for one repo, mirroring _moduleActionFor.
  function methodsActions(name, homepage) {
    var st = statusFor(name);
    var open = '<a class="ecomap-act ecomap-act-open" target="_blank" rel="noopener" href="'
      + esc(homepage || ("https://github.com/vivarium-collective/" + name)) + '">Open ↗</a>';
    if (!st) return '<span class="ecomap-badge">not in catalog</span>' + open;
    if (st.kind === "workspace") return '<span class="ecomap-badge ecomap-badge-ok">this workspace</span>' + open;
    if (st.installed) {
      var transitive = (st.install_source === "venv" && (st.installed_via || []).length > 0);
      return '<span class="ecomap-badge ecomap-badge-ok">installed</span>'
        + (transitive ? "" : '<button class="ecomap-act ecomap-act-uninstall" data-uninstall="' + esc(st.name) + '">Uninstall</button>')
        + open;
    }
    return '<button class="ecomap-act ecomap-act-install" data-install="' + esc(st.name) + '">Install</button>' + open;
  }

  function renderMethodsTiles(repos, axes) {
    var fc = {};
    repos.forEach(function (r) { (r.methods.formalism || []).forEach(function (f) { fc[f] = (fc[f] || 0) + 1; }); });
    var missing = axes.formalism.order.filter(function (f) { return !fc[f]; }).length;
    var prim = repos.filter(function (r) { return r.kind === "workspace"; }).length;
    return [[repos.length, "method engines"], [axes.formalism.order.length, "formalism classes"],
      [prim, "primitives in a workspace"], [missing, "uncovered formalism classes"]]
      .map(function (t) { return '<div class="methods-tile"><b>' + t[0] + "</b><span>" + esc(t[1]) + "</span></div>"; }).join("");
  }
  function renderAxisToggle() {
    return '<span class="methods-axis-fixed">formalism ×</span>' + ["space", "scale", "stoch"].map(function (a) {
      return '<button class="methods-axis-btn' + (a === _methodsAxis ? " active" : "") + '" data-axis="' + a + '">' + esc(AXIS_LABEL[a]) + "</button>";
    }).join("");
  }
  function _closeMethodsPop() {
    var p = $("methods-pop"); if (p && p.parentNode) p.parentNode.removeChild(p);
    document.removeEventListener("mousedown", _methodsPopOutside, true);
    document.removeEventListener("keydown", _methodsPopEsc, true);
  }
  function _methodsPopOutside(e) {
    var p = $("methods-pop");
    if (p && !p.contains(e.target) && !(e.target.closest && e.target.closest(".mm-cell"))) _closeMethodsPop();
  }
  function _methodsPopEsc(e) { if (e.key === "Escape") _closeMethodsPop(); }
  // A popover anchored at the clicked cell listing the engines in that
  // (formalism × axis-value) combo, each with live Install / Uninstall / Open.
  function openCellPopover(td, engines, rowLabel, colLabel) {
    _closeMethodsPop();
    if (!engines || !engines.length) return;
    var pop = document.createElement("div");
    pop.id = "methods-pop"; pop.className = "methods-pop";
    pop.innerHTML = '<div class="methods-pop-head">' + esc(rowLabel) + " · " + esc(colLabel)
      + ' <span class="methods-count">' + engines.length + "</span>"
      + '<button class="methods-pop-x" type="button" aria-label="Close">&times;</button></div>'
      + '<div class="methods-pop-rows">' + engines.slice().sort(function (a, b) { return a.name.localeCompare(b.name); }).map(function (r) {
        return '<div class="methods-row"><div class="methods-row-main"><div class="methods-row-title"><b>' + esc(r.name)
          + "</b></div><div class=\"methods-row-desc\">" + esc((r.description || "").slice(0, 140)) + "</div></div>"
          + '<div class="methods-row-actions">' + methodsActions(r.name, r.homepage || r.source) + "</div></div>";
      }).join("") + "</div>";
    document.body.appendChild(pop);
    var rect = td.getBoundingClientRect();
    var pw = pop.offsetWidth, ph = pop.offsetHeight;
    var left = Math.max(8, Math.min(rect.left, window.innerWidth - pw - 12));
    var top = rect.bottom + 6;
    if (top + ph > window.innerHeight - 8) top = Math.max(8, rect.top - ph - 6);
    pop.style.left = left + "px"; pop.style.top = top + "px";
    pop.querySelector(".methods-pop-x").onclick = _closeMethodsPop;
    wireMethodsActions(pop);
    setTimeout(function () {
      document.addEventListener("mousedown", _methodsPopOutside, true);
      document.addEventListener("keydown", _methodsPopEsc, true);
    }, 0);
  }
  function drawMatrix() {
    var repos = _mState.repos, axes = _mState.axes;
    var axKey = _methodsAxis, rowAx = axes.formalism, colAx = axes[axKey] || { order: [], labels: {} };
    var cells = {}, maxc = 0;
    repos.forEach(function (r) {
      var m = r.methods;
      (m.formalism || []).forEach(function (f) {
        (m[axKey] || []).forEach(function (c) {
          var k = f + "|" + c; (cells[k] = cells[k] || []).push(r);
          if (cells[k].length > maxc) maxc = cells[k].length;
        });
      });
    });
    var html = '<table class="methods-matrix"><thead><tr><th class="mm-corner"></th>'
      + colAx.order.map(function (c) { return "<th>" + esc(colAx.labels[c] || c) + "</th>"; }).join("") + "</tr></thead><tbody>";
    rowAx.order.forEach(function (f) {
      html += '<tr><th class="mm-row">' + esc(rowAx.labels[f] || f) + "</th>" + colAx.order.map(function (c) {
        var arr = cells[f + "|" + c] || [];
        if (!arr.length) return '<td class="mm-cell mm-empty"></td>';
        return '<td class="mm-cell" data-f="' + esc(f) + '" data-c="' + esc(c) + '" style="' + shadeCell(arr.length, maxc)
          + '" title="' + esc(arr.map(function (r) { return r.name; }).join(", ")) + '">' + arr.length + "</td>";
      }).join("") + "</tr>";
    });
    html += "</tbody></table>";
    var wrap = $("methods-matrix"); if (!wrap) return;
    wrap.innerHTML = html;
    wrap.querySelectorAll(".mm-cell[data-f]").forEach(function (td) {
      td.onclick = function () {
        var f = td.getAttribute("data-f"), c = td.getAttribute("data-c");
        openCellPopover(td, cells[f + "|" + c], rowAx.labels[f] || f, colAx.labels[c] || c);
      };
    });
  }

  function wireMethodsActions(root) {
    if (!root) return;
    root.querySelectorAll("[data-install]").forEach(function (b) {
      b.onclick = function () { if (window._installFromMarketplace) window._installFromMarketplace(b.getAttribute("data-install")); };
    });
    root.querySelectorAll("[data-uninstall]").forEach(function (b) {
      b.onclick = function () { if (window._uninstallFromCatalog) window._uninstallFromCatalog(b.getAttribute("data-uninstall")); };
    });
  }

  function renderMethods(host) {
    if (!host) host = document.getElementById("market-results");
    if (!host) return;
    host.innerHTML = '<div class="methods-view">'
      + '<div class="methods-tiles" id="methods-tiles"></div>'
      + '<div class="methods-matrix-head"><h3 class="methods-h">Coverage matrix</h3><div class="methods-axis-toggle" id="methods-axis"></div></div>'
      + '<div class="methods-matrix-wrap" id="methods-matrix"><p class="empty-state">Loading…</p></div>'
      + '<div class="methods-detail" id="methods-detail"><p class="methods-hint">Click any cell to see its simulators — view or install them.</p></div></div>';
    Promise.all([
      fetchLedger(),
      fetch(apiUrl("/api/marketplace"), { cache: "no-cache" }).then(function (r) { return r.ok ? r.json() : {}; }).catch(function () { return {}; }),
    ]).then(function (res) {
      STATUS = indexStatus(res[1]);
      var led = res[0] || {}, axes = led.method_axes;
      if (!axes || !axes.formalism) {
        var mm = $("methods-matrix"); if (mm) mm.innerHTML = '<p class="empty-state">The ledger has no method axes (viva_catalog too old?).</p>';
        return;
      }
      var noneng = {}; (led.method_non_engines || []).forEach(function (n) { noneng[n] = 1; });
      var repos = (led.repos || []).filter(function (r) { return ((r.methods && r.methods.formalism) || []).length && !noneng[r.name]; });
      _mState.repos = repos; _mState.axes = axes;
      var tiles = $("methods-tiles"); if (tiles) tiles.innerHTML = renderMethodsTiles(repos, axes);
      var at = $("methods-axis");
      var paint = function () {
        at.innerHTML = renderAxisToggle();
        at.querySelectorAll("[data-axis]").forEach(function (b) {
          b.onclick = function () { _methodsAxis = b.getAttribute("data-axis"); paint(); drawMatrix(); _closeMethodsPop(); };
        });
      };
      paint();
      drawMatrix();
    }).catch(function () {
      var m = $("methods-matrix"); if (m) m.innerHTML = '<p class="empty-state">Could not load simulation methods.</p>';
    });
  }

  window.EcoMethods = { render: renderMethods };
})();
