// sim-table.js — the single Simulations-DB table renderer.
//
// One source of truth for a run row (status chip, emitter/origin pills, location,
// time, ⬇Data/⬇Analysis actions) so the global "Simulations DB" page and the
// per-study Simulations tab render IDENTICAL rows. The study tab drops the
// Investigation + Study columns (redundant when scoped to one study) via
// `opts.scope === 'study'`. walkthrough.js delegates its row/cell helpers here.
(function () {
  "use strict";

  // Close any open row-action "⋯" menu when clicking elsewhere (native
  // <details> otherwise stays open). Wired once at module load.
  if (typeof document !== "undefined" && !document._simActionMenuWired) {
    document._simActionMenuWired = true;
    document.addEventListener("click", function (e) {
      var openMenus = document.querySelectorAll("details.sim-action-menu[open]");
      for (var i = 0; i < openMenus.length; i++) {
        if (!openMenus[i].contains(e.target)) openMenus[i].removeAttribute("open");
      }
    });
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // One status vocabulary for a run. Producers spell the same state differently (compose-api: completed; the loom bar:
  // complete; a cloud phase: dispatching; a cancelled run: canceled, stopped), and a chip that knew only four words
  // drew every other spelling in grey. normalizeStatus maps a spelling to its canonical status; STATUS_META gives that
  // status its label and colours, so the same state reads the same everywhere a chip is drawn.
  var STATUS_META = {
    completed: { label: "completed", bg: "#dcfce7", fg: "#166534" },
    running:   { label: "running",   bg: "#dbeafe", fg: "#1e40af" },
    queued:    { label: "queued",    bg: "#e0e7ff", fg: "#3730a3" },
    failed:    { label: "failed",    bg: "#fee2e2", fg: "#991b1b" },
    cancelled: { label: "cancelled", bg: "#fef3c7", fg: "#92400e" },
    orphaned:  { label: "orphaned",  bg: "#e5e7eb", fg: "#374151" },
  };
  var STATUS_ALIASES = {
    complete: "completed", done: "completed", succeeded: "completed", success: "completed", finished: "completed",
    canceled: "cancelled", stopped: "cancelled", cancelling: "cancelled",
    error: "failed", timeout: "failed", out_of_memory: "failed", oom: "failed", "dispatch-failed": "failed",
    pending: "queued", submitted: "queued", created: "queued", dispatching: "queued",
    started: "running", in_progress: "running",
  };
  function normalizeStatus(status) {
    var k = String(status == null ? "" : status).trim().toLowerCase().replace(/[\s]+/g, "_");
    return STATUS_ALIASES[k] || k;
  }
  function statusMeta(status) {
    var k = normalizeStatus(status);
    // An unknown status is shown as its producer wrote it, in grey, never as a known state.
    return STATUS_META[k] || { label: String(status == null ? "" : status).trim() || "?", bg: "#e5e7eb", fg: "#374151" };
  }
  function statusChip(status) {
    var m = statusMeta(status);
    return '<span style="background:' + m.bg + ";color:" + m.fg +
      ';padding:2px 8px;border-radius:10px;font-size:12px;">' + esc(m.label) + "</span>";
  }

  function emitterPill(t) {
    t = t || "SQLite";
    if (t === "—" || t === "none" || t === "") {
      return '<span class="emitter-pill emitter-none" title="no emitter (summary-only run)">—</span>';
    }
    return '<span class="emitter-pill emitter-' + t.toLowerCase() +
      '" title="emitter / persistence format">' + esc(t) + "</span>";
  }

  // Where the run RAN: its remote deployment while its data is remote, and the backend it ran on once landed
  // (row.ran_on — a landed run's data is local, so it has no remote_origin, but it did not run here).
  function originLabel(row) {
    var o = row && row.remote_origin;
    if (o) return String(o.deployment || "remote");
    return (row && row.ran_on) ? String(row.ran_on) : "local";
  }

  function originPill(row) {
    var o = row && row.remote_origin;
    if (!o && row && row.ran_on) {
      return '<span class="origin-pill origin-remote" title="' +
        esc("Ran on " + row.ran_on + "; results landed into this workspace") + '">' + esc(row.ran_on) + "</span>";
    }
    if (!o) return '<span class="origin-pill origin-local" title="local run">local</span>';
    var dep = originLabel(row);
    var tip = "Remote run on " + dep +
      (o.simulation_id != null ? " — sim " + o.simulation_id : "") +
      (o.experiment_id ? "\nexperiment: " + o.experiment_id : "") +
      (o.s3_uri ? "\nS3: " + o.s3_uri : "");
    return '<span class="origin-pill origin-remote" title="' + esc(tip) + '">' + esc(dep) + "</span>";
  }

  function fmtTime(sec) { return sec ? new Date(sec * 1000).toLocaleString() : "—"; }

  function investigation(row) { return row.investigation_slug || ""; }
  function study(row) {
    return row.study_slug || (row.studies && row.studies.length ? row.studies[0] : "");
  }

  function location(row) {
    var loc = row.store_path || row.db_path || "";
    if (!loc) return '<span style="color:#9ca3af;">—</span>';
    var norm = String(loc).replace(/\\/g, "/");
    var parts = norm.split("/");
    var tail = parts.length > 2 ? "…/" + parts.slice(-2).join("/") : norm;
    // Clickable: reveals the full path (wraps) and copies it to the clipboard —
    // wired in renderTable(). Truncated by default to keep the row compact.
    return '<code class="sim-loc" data-loc="' + esc(loc) + '" role="button" tabindex="0" ' +
      'style="font-size:11px;color:#6b7280;display:block;overflow:hidden;text-overflow:ellipsis;' +
      'white-space:nowrap;cursor:pointer;" title="Click to show the full path &amp; copy">' + esc(tail) + "</code>";
  }

  // Composite cell — enforcement: every simulation must map to exactly one
  // REGISTERED composite. Registered → a link that opens it in the Composite
  // Explorer; missing/unregistered → a red flag (title explains the rule).
  function composite(row) {
    var cid = row && row.spec_id ? String(row.spec_id) : "";
    if (!cid) {
      // A remote run arrives from its backend as a config/experiment with no
      // registered-composite ref — expected, not an anomaly — so render it neutral.
      // The red ⚠ stays only for a LOCAL run that genuinely should map to a
      // registered composite but doesn't (the real case the warning was for).
      if (row && row.remote_origin && row.remote_origin.simulation_id != null) {
        return '<span title="Remote run — dispatched by config on the deployment; no local composite mapping." ' +
          'style="color:#9ca3af;font-size:12px;white-space:nowrap;">remote</span>';
      }
      return '<span title="No composite associated — every simulation must map to one registered composite." ' +
        'style="color:#b91c1c;font-size:12px;white-space:nowrap;">⚠ none</span>';
    }
    var short = cid.split(".").pop();
    if (row.composite_registered) {
      // In-app link (keeps the left nav) that opens THIS run in the Composite
      // Explorer with its saved config pre-filled — wired in renderTable().
      return '<span class="sim-composite-link" data-run-id="' + esc(row.run_id || "") + '" ' +
        'title="' + esc(cid) + ' — open this run in the Composite Explorer (its saved config pre-filled)" ' +
        'style="text-decoration:underline;text-underline-offset:2px;cursor:pointer;white-space:nowrap;color:#2563eb;">' +
        '<code style="font-size:11px;color:inherit;">' + esc(short) + "</code> ↗</span>";
    }
    return '<span title="' + esc(cid) + ' — not a registered composite. Every simulation must map to one registered composite." ' +
      'style="color:#b91c1c;font-size:12px;white-space:nowrap;">⚠ <code style="font-size:11px;color:inherit;">' + esc(short) + "</code></span>";
  }

  // Ran-by cell — the GitHub login of whoever launched the run (row.ran_by,
  // from the runs_meta github_user column). Carries an html() accessor in
  // STUDY_COLS so a workspace where no run recorded a user drops the column
  // rather than showing a column of dashes.
  function ranByCell(row) {
    var u = row && row.ran_by;
    if (!u) return '<span style="color:#9ca3af;">—</span>';
    return '<span title="' + esc("Ran by " + u) +
      '" style="font-size:12px;color:#374151;">' + esc(u) + "</span>";
  }

  // Source cell — the repo + commit the run launched from (source provenance,
  // attached server-side by lib/simulations_index.py as `row.source_ref` from
  // the run manifest's code_version, or the inferred workspace HEAD). Shows
  // `repo@shortsha`; the sha links to the commit on GitHub when resolvable.
  // An inferred/backfilled value (the workspace's current HEAD, not the run's
  // exact commit) is dimmed and prefixed with ~ so it reads as approximate.
  function sourceCell(row) {
    var s = row && row.source_ref;
    if (!s || (!s.repo && !s.commit_short && !s.commit)) {
      return '<span style="color:#9ca3af;">—</span>';
    }
    var inferred = !!s.inferred;
    var dirty = s.dirty === true;
    var color = inferred ? "#9ca3af" : "#374151";
    var short = s.commit_short || (s.commit ? String(s.commit).slice(0, 7) : "");
    var tip = (s.remote_url ? s.remote_url + "\n" : "") +
      (s.commit ? "commit " + s.commit : "") +
      (s.package ? "\npackage " + s.package : "") +
      (inferred ? "\n(inferred from workspace HEAD — approximate, not the run's exact commit)" : "") +
      (dirty ? "\n(uncommitted changes present at run time — this commit does not fully capture what ran)" : "");
    var commitHtml = "";
    if (short) {
      if (s.commit_url) {
        commitHtml = '<a href="' + esc(s.commit_url) + '" target="_blank" rel="noopener" ' +
          'title="Open commit on GitHub" style="color:' + (inferred ? "#9ca3af" : "#2563eb") +
          ';text-decoration:underline;text-underline-offset:2px;font-size:11px;">' + esc(short) + "</a>";
      } else {
        commitHtml = '<code style="font-size:11px;color:' + color + ';">' + esc(short) + "</code>";
      }
    }
    var prefix = inferred
      ? '<span style="color:#9ca3af;" title="approximate — inferred from workspace HEAD">~</span>' : "";
    var repoHtml = s.repo
      ? '<span style="font-size:11px;color:' + color + ';">' + esc(s.repo) + "</span>" : "";
    var sep = (repoHtml && commitHtml) ? '<span style="color:#d1d5db;">@</span>' : "";
    // A dirty-at-run-time marker: the recorded commit doesn't fully capture what
    // ran (e.g. the study was never committed — #1618 bug 10).
    var dirtyHtml = dirty
      ? ' <span style="font-size:10px;color:#b45309;font-weight:600;" ' +
        'title="uncommitted changes present at run time">+uncommitted</span>' : "";
    return '<span title="' + esc(tip) + '" style="white-space:nowrap;overflow:hidden;' +
      'text-overflow:ellipsis;display:block;">' + prefix + repoHtml + sep + commitHtml + dirtyHtml + "</span>";
  }

  // Config cell — the exact generator params that reproduce this run. Shows the
  // first few key=value chips (repro-relevant keys first); full config in the
  // hover title. Empty config → grey em-dash.
  function config(row) {
    var c = row && row.config;
    if (!c || typeof c !== "object" || !Object.keys(c).length) {
      return '<span style="color:#9ca3af;">—</span>';
    }
    var order = ["condition", "media", "seed", "n_steps", "config_overrides"];
    var keys = Object.keys(c).sort(function (a, b) {
      var ia = order.indexOf(a), ib = order.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    var parts = keys.map(function (k) {
      var v = c[k];
      if (v && typeof v === "object") {
        v = Object.keys(v).length ? JSON.stringify(v) : "{}";
      }
      return esc(k) + "=" + esc(String(v));
    });
    var shown = parts.slice(0, 4).join(" · ");
    var more = parts.length > 4 ? " +" + (parts.length - 4) : "";
    var full = JSON.stringify(c, null, 2);
    // Clickable: opens a popover with the full config + "Copy JSON" — wired in
    // renderTable() and the #simulations delegated handler.
    return '<code class="sim-config" data-config="' + esc(full) + '" role="button" tabindex="0" ' +
      'style="font-size:11px;color:#6b7280;display:block;overflow:hidden;text-overflow:ellipsis;' +
      'white-space:nowrap;cursor:pointer;" title="Click to show the full config &amp; copy JSON">' +
      shown + esc(more) + "</code>";
  }

  // Compatible-analysis-tools cell — a compact launch chip per entry in
  // `row.matched_tools` (attached server-side by lib/simulations_index.py's
  // `_attach_matched_tools`, capability-matched against the workspace's
  // installed tools/viewers). Empty when nothing matches — no clutter.
  //   - "launcher" tools: the launch_url is the resolve endpoint
  //     (GET /api/analysis-viewer/{uid}/launch) — fetch, then open the
  //     returned {"url": ...} in a new tab (mirrors static/walkthrough.js's
  //     `_launchViewer`).
  //   - everything else (embed-explorer, embed-3d, deep-links): launch_url
  //     is already the concrete page to open — a plain new-tab link.
  // A launcher tool's chip for one run (the study's Tools column and the Runs page's Actions menu): it carries the
  // tool's id and name, so _onToolLaunchClick can open it in the tool's own panel as well as in a new tab.
  function _toolLaunchButton(t) {
    var label = esc(t.label || t.id || "Tool");
    return '<button type="button" class="action-btn js-authoring tool-launch-btn" ' +
      'data-launch-url="' + esc(t.launch_url || "") + '" data-tool-id="' + esc(t.id || "") + '" data-tool-label="' + label + '" ' +
      'title="Open ' + label + ' for this run: in a panel here, or in a new tab">' + label + " &#8599;</button>";
  }
  function toolsCell(row) {
    var tools = (row && row.matched_tools) || [];
    if (!tools.length) return "";
    var BP = window.__BASE_PATH__ || "";
    return tools.map(function (t) {
      var label = esc(t.label || t.id || "Tool");
      var url = t.launch_url || "";
      if (t.kind === "launcher") {
        return _toolLaunchButton(t);
      }
      // Direct deep-link (embed-explorer, embed-3d, static viewer page). It's
      // plain markup the base-path shim never sees, so prefix the workspace-root
      // absolute URL with __BASE_PATH__ so it resolves under a hosting prefix.
      var href = /^https?:|^\/\//.test(url) ? url : (BP + url);
      return '<a class="action-btn js-authoring" title="Open ' + label + '" target="_blank" ' +
        'rel="noopener" href="' + esc(href) + '" style="text-decoration:none;">' + label + " &#8599;</a>";
    }).join(" ");
  }

  // Launch a "launcher"-kind tool chip: fetch the resolve endpoint, then open
  // the returned URL. Delegated at the document level (capture phase) so it
  // works for both the global Sim-DB tbody and the per-study renderTable()
  // mount, and so it can stopPropagation before the row's own click-to-open
  // handler fires — same pattern as `_onRerunButtonClick` below.
  //
  // Where the workbench can dock a panel (VivViewerPanel, from plugin-loader.js), the chip first asks where to open
  // it: "Open in panel" (the viewer's own dock panel, the one its rail entry opens) or "Open in new tab", as the
  // rail's viewer picker does; the run is the row's, so there is no run list. Elsewhere it opens a new tab.
  var _toolMenu = null;
  // The workbench's viewer panels: this page's, or, for a study page the workbench shows in a frame (same origin),
  // the workbench's around it, where the panel then opens. Null on a page with neither (a study opened on its own).
  function _viewerPanels() {
    var here = window.VivViewerPanel;
    if (here && here.available && here.available()) return here;
    try {
      var up = window.parent !== window && window.parent.VivViewerPanel;
      if (up && up.available && up.available()) return up;
    } catch (e) { /* a cross-origin parent: none */ }
    return null;
  }
  function _closeToolMenu() {
    if (!_toolMenu) return;
    if (_toolMenu.el.parentNode) _toolMenu.el.parentNode.removeChild(_toolMenu.el);
    document.removeEventListener("mousedown", _toolMenu.onDoc, true);
    document.removeEventListener("keydown", _toolMenu.onKey, true);
    _toolMenu = null;
  }
  function _onToolLaunchClick(e) {
    var btn = e.target.closest(".tool-launch-btn");
    if (!btn) return;
    e.stopPropagation();
    var url = btn.getAttribute("data-launch-url");
    if (!url) return;
    if (!(_viewerPanels() && btn.getAttribute("data-tool-id"))) { _launchInTab(btn, url); return; }
    var again = _toolMenu && _toolMenu.btn === btn;
    _closeToolMenu();
    if (again) return;                                  // a second click on the same chip closes its menu
    var menu = document.createElement("div");
    menu.className = "tool-open-menu";
    menu.setAttribute("role", "menu");
    menu.style.cssText = "position:fixed;z-index:10000;background:var(--panel-bg,#fff);border:1px solid #d1d5db;" +
      "border-radius:8px;box-shadow:0 6px 20px rgba(0,0,0,.14);padding:4px;display:flex;flex-direction:column;min-width:150px";
    [["panel", "Open in panel"], ["tab", "Open in new tab"]].forEach(function (m) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "tool-open-menu-item";
      b.setAttribute("role", "menuitem");
      b.dataset.mode = m[0];
      b.textContent = m[1];
      b.style.cssText = "text-align:left;background:none;border:0;border-radius:6px;padding:6px 10px;font:inherit;font-size:12.5px;cursor:pointer";
      b.addEventListener("mouseenter", function () { b.style.background = "rgba(0,0,0,.06)"; });
      b.addEventListener("mouseleave", function () { b.style.background = "none"; });
      b.addEventListener("click", function (ev) {
        ev.stopPropagation();
        _closeToolMenu();
        if (m[0] === "tab") _launchInTab(btn, url);
        else _launchInPanel(btn, url);
      });
      menu.appendChild(b);
    });
    document.body.appendChild(menu);
    var r = btn.getBoundingClientRect(), mr = menu.getBoundingClientRect();
    var vw = window.innerWidth || 1024, vh = window.innerHeight || 768;
    menu.style.left = Math.round(Math.max(8, Math.min(r.left, vw - mr.width - 8))) + "px";
    menu.style.top = Math.round(r.bottom + 4 + mr.height > vh - 8 ? Math.max(8, r.top - 4 - mr.height) : r.bottom + 4) + "px";
    var onDoc = function (ev) { if (!menu.contains(ev.target) && ev.target !== btn && !btn.contains(ev.target)) _closeToolMenu(); };
    var onKey = function (ev) { if (ev.key === "Escape") _closeToolMenu(); };
    document.addEventListener("mousedown", onDoc, true);
    document.addEventListener("keydown", onKey, true);
    _toolMenu = { el: menu, btn: btn, onDoc: onDoc, onKey: onKey };
  }

  // Resolve the chip's launch url (which can start the viewer's server), then open it in the viewer's dock panel.
  function _launchInPanel(btn, url) {
    var origLabel = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Opening…";
    function _fail(msg) {
      btn.disabled = false;
      btn.textContent = origLabel;
      if (typeof _showToast === "function") _showToast(msg, { danger: true }); else alert(msg);
    }
    fetch(url).then(function (r) {
      return r.text().then(function (t) {
        var d = {};
        try { d = t ? JSON.parse(t) : {}; } catch (e2) { d = { error: "server returned " + r.status }; }
        return { status: r.status, body: d };
      });
    }).then(function (res) {
      var b = res.body || {};
      if (!(res.status === 200 && b.url)) { _fail("Launch failed: " + (b.error || res.status)); return; }
      btn.disabled = false;
      btn.textContent = origLabel;
      var viewer = { id: btn.getAttribute("data-tool-id"), title: btn.getAttribute("data-tool-label") || origLabel };
      var u = b.url;
      try { u = new URL(b.url, window.location.href).href; } catch (e3) { /* keep as given */ }
      var VP = _viewerPanels();
      if (!(VP && VP.open(viewer, u))) window.open(u, "_blank", "noopener");   // no dock after all: a tab
    }).catch(function (err) { _fail("Launch failed: " + err); });
  }

  // Resolve the chip's launch url and open it in a new tab.
  function _launchInTab(btn, url) {
    var origLabel = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Opening…";   // the launch can start the viewer's server: say so
    // Open the tab now, while the click allows it: the launch can take seconds (starting the
    // viewer's server), and a window.open after that is dropped by the pop-up blocker, so the
    // first click did nothing and only a second one opened. It is pointed at the viewer once
    // the url is known, and closed if the launch fails.
    var tab = null;
    try { tab = window.open("", "_blank"); } catch (e1) { tab = null; }
    if (tab && tab.document) {
      try {
        tab.document.title = "Opening " + origLabel + "…";
        if (tab.document.body) {
          tab.document.body.style.cssText = "font:14px -apple-system,system-ui,sans-serif;padding:28px;color:#555";
          tab.document.body.textContent = "Opening " + origLabel + "…";
        }
      } catch (e1) { /* a placeholder only */ }
    }
    function _openResolved(u) {
      if (tab && !tab.closed) {
        try { tab.opener = null; } catch (e1) { /* ignore */ }
        try { tab.location.href = new URL(u, window.location.href).href; } catch (e1) { tab.location.href = u; }
      } else {
        window.open(u, "_blank", "noopener");
      }
    }
    function _closeTab() { if (tab && !tab.closed) { try { tab.close(); } catch (e1) { /* ignore */ } } }
    fetch(url).then(function (r) {
      return r.text().then(function (t) {
        var d = {};
        try { d = t ? JSON.parse(t) : {}; }
        catch (e2) { d = { error: "server returned " + r.status }; }
        return { status: r.status, body: d };
      });
    }).then(function (res) {
      btn.disabled = false;
      btn.textContent = origLabel;
      var b = res.body || {};
      if (res.status === 200 && b.url) _openResolved(b.url);
      else {
        _closeTab();
        var msg = "Launch failed: " + (b.error || res.status);
        if (typeof _showToast === "function") _showToast(msg, { danger: true }); else alert(msg);
      }
    }).catch(function (err) {
      btn.disabled = false;
      btn.textContent = origLabel;
      _closeTab();
      var msg = "Launch failed: " + err;
      if (typeof _showToast === "function") _showToast(msg, { danger: true }); else alert(msg);
    });
  }
  document.addEventListener("click", _onToolLaunchClick, true);

  function _actionList(row) {
    var runIdEnc = encodeURIComponent(row.run_id || "");
    var studySlug = study(row);
    // Per-run output retrieval — Visualizations / Report card / Analyses /
    // Results — for ANY completed run, including the ad-hoc composite-test-runs
    // (ecoli_colony, ecoli_baseline) that have no study. Every run writes these
    // under .pbg/runs/<run_id>/ (viz.json / report.html / analyses.json / the
    // emitter store); the artifact endpoint serves them by name.
    var completed = String(row.status || "").toLowerCase() === "completed";
    var hasRun = !!row.run_id;
    // href/download attributes are plain markup, not fetch/XHR/EventSource, so
    // the base-path shim (report.py's _base_path_shim) never sees them — prefix
    // explicitly with window.__BASE_PATH__ (same idiom as branch-source.js).
    var BP = window.__BASE_PATH__ || "";
    var _snapshot = (window.__DASH_CONFIG__ || {}).mode === "snapshot";
    function _art(name, label, title, download) {
      // Snapshot mode has no live artifact route; publish.py bakes the viz page
      // to a static `.html` file at the requested path (static hosts serve
      // `.html` as HTML — an extensionless file would download instead).
      var suffix = (_snapshot && name === "viz") ? ".html" : "";
      return '<a class="action-btn js-authoring" title="' + title + '" ' +
        (download ? 'download ' : 'target="_blank" rel="noopener" ') +
        'href="' + BP + '/api/composite-run/' + runIdEnc + '/artifact/' + name + suffix +
        '" style="text-decoration:none;">' + label + '</a>';
    }
    var isSnapshot = _snapshot;
    // Remote vs local FIRST: only a remote row (one with a remote_origin run id) has features. The server gives
    // each its run's own, remote_origin.features (step P3 F0: "artifacts" / "analyses" when the run's backend
    // offers them; [] with providers off). A remote row without the key (an old payload) declares nothing, so its
    // optional controls stay hidden. Features only hide optional controls; the server still decides, and refuses,
    // every action (docs/backend-adapters.md §2.2).
    var remoteSimId = row && row.remote_origin && row.remote_origin.simulation_id;
    var isRemote = remoteSimId != null;
    var runFeatures = (isRemote && Array.isArray(row.remote_origin.features)) ? row.remote_origin.features : [];
    function runHas(name) { return runFeatures.indexOf(name) !== -1; }
    // A remote run's viz is never landed locally (landing folds only analyses.json + ptools/*.tsv), so the local
    // artifact link 404s. A remote row whose backend offers `artifacts` opens the backend's figure gallery instead
    // (fast by-id endpoints, not the slow /simulations list); one whose backend does not has no figures to show.
    // The published snapshot is unchanged: its rows keep the button they had. Local runs keep the artifact link.
    var viz = completed
      ? (isRemote
          ? ((isSnapshot || runHas("artifacts"))
              ? '<button type="button" class="action-btn js-authoring viz-remote-btn" title="Open this remote run\'s visualizations (from its backend)">📊 Viz</button>'
              : "")
          : (hasRun ? _art("viz", "📊 Viz", "Open this run's visualizations (GIF + plots)", false) : ""))
      : "";

    // Actions are grouped VIEW / DOWNLOAD / RE-RUN with a short inline description
    // so the overflow menu reads without hovering. Each entry: {group, html, desc}.
    var out = [];
    function add(group, html, desc, cls) { if (html) out.push({ group: group, html: html, desc: desc, cls: cls }); }

    // --- VIEW ---
    add("VIEW", viz, "Open the run's figures");
    // ⏱ Trace — the run's trace timeline in Perfetto (perfetto-open.js). Any
    // status: a failed or stuck run's trace is the one you most want to see.
    // `viva-trace-action` keeps it hidden until the deployment advertises
    // viva-v1-trace; the delegated handler reads the id from the <tr>.
    add("VIEW", (remoteSimId != null && !isSnapshot)
      ? '<button type="button" class="action-btn js-authoring trace-remote-btn viva-trace-action" ' +
        'title="Open this run\'s trace timeline in Perfetto">⏱ Trace</button>' : "",
      "Trace timeline in Perfetto", "viva-trace-action");
    add("VIEW", (completed && hasRun) ? _art("report", "📋 Report", "Open this run's report card", false) : "",
      "Open the report card");

    // --- DOWNLOAD ---
    // ⬇ Analysis files (analyses.json). For a REMOTE run whose backend offers `artifacts`, one click lands the
    // artifacts (POST /api/remote-run-land-artifacts folds analyses.json + ptools/*.tsv into .pbg/runs/<run_id>/)
    // and then downloads — the delegated handler below reads run_id + sim id from the <tr>. A remote run whose
    // backend does not offer them has ⬇ Land results instead. Local runs download directly (nothing to land).
    var analysisFiles;
    if (completed && isRemote && hasRun && !isSnapshot) {
      analysisFiles = runHas("artifacts")
        ? '<button type="button" class="action-btn js-authoring analysis-files-remote-btn" ' +
          'title="Pull this remote run\'s analysis files here (analyses.json + PTools exports), then download">' +
          '⬇ Analysis files</button>'
        : "";
    } else {
      analysisFiles = (completed && hasRun)
        ? _art("analyses", "⬇ Analysis files", "Download this run's analyses (analyses.json)", true) : "";
    }
    add("DOWNLOAD", analysisFiles,
      remoteSimId != null ? "analyses.json — lands from the deployment, then downloads" : "analyses.json");
    // ⬇ Land results — a remote run whose backend does not offer `artifacts` (the run lifecycle's land, a core
    // operation) has its results brought into this study's run store on request (POST /api/remote-run-land).
    // Decided by the run's features, not its id's form: an all-digit id on a backend without `artifacts` lands
    // too. Shown at any status: the server answers an unfinished run with a plain "not finished yet" rather than
    // downloading anything, and refuses one it cannot land.
    add("DOWNLOAD", (isRemote && /[1-9]|[^0-9\s]/.test(String(remoteSimId).trim()) && !runHas("artifacts") && !isSnapshot && study(row))
      ? '<button type="button" class="action-btn js-authoring land-viva-btn" ' +
        'title="Bring this run\'s results from the backend into this study">⬇ Land results</button>' : "",
      "Bring the run's results into this study");
    add("DOWNLOAD", (row.run_id && (row.store_path || row.db_path))
      ? '<a class="action-btn js-authoring" title="Download this run\'s raw emitter data (.zip)" ' +
        'href="' + BP + '/api/simulation-run-download?run_id=' + runIdEnc + '" download style="text-decoration:none;">⬇ Raw data</a>' : "",
      "Raw emitter data (.zip)");

    // --- RE-RUN ---
    // 🧪 Re-run analysis — recompute the analysis phase on an existing, completed REMOTE run whose backend offers
    // `analyses` (POST /api/remote-run-analysis). The delegated handler reads the id from the enclosing
    // <tr data-remote-sim-id>.
    add("RERUN", (isRemote && runHas("analyses") && completed && !isSnapshot)
      ? '<button type="button" class="action-btn js-authoring run-analysis-btn" ' +
        'title="Re-run this simulation\'s analysis phase (cd1_*/ptools_*) on the remote deployment">' +
        '🧪 Re-run analysis</button>' : "",
      "Recompute the run's analyses on its backend");
    // ↻ Re-run simulation — REPRODUCES this run (replays its recorded manifest
    // verbatim via POST /api/study-reproduce). No run_id in markup: the delegated
    // listener resolves it from <tr data-run-id data-study> (see _onRerunButtonClick).
    add("RERUN", (row.run_id && !isSnapshot)
      ? '<button type="button" class="action-btn js-authoring rerun-btn" ' +
        'title="Reproduce this run — replays its recorded manifest exactly, as a brand-new run">↻ Re-run simulation</button>' : "",
      "Replay this run's exact manifest");

    // --- SHARE ---
    // 🔓 Make public — a remote run whose backend lets its owner change who may read it (`visibility`: compose-api,
    // where a signed-in person's runs are private to them by default). POST /api/remote-run-visibility; the
    // delegated handler (_onMakePublicClick) reads the id from the <tr> and confirms first. Making it private again
    // is the CLI's (`compose-api simulations visibility <id> private`); the route takes both.
    add("SHARE", (isRemote && runHas("visibility") && !isSnapshot)
      ? '<button type="button" class="action-btn js-authoring make-public-btn" ' +
        'title="Let anyone read this run and its results on its backend">🔓 Make public</button>' : "",
      "Let anyone read this run on its backend");

    return out;
  }

  // Legacy inline actions (study-detail Simulations tab): every button in a row.
  function _actions(row) {
    return _actionList(row).map(function (a) { return a.html; }).join(" ");
  }

  // Global Runs page: one primary action (the first available — Viz for a
  // completed run) plus a "⋯" overflow menu holding the rest, so the Actions
  // column stops wrapping into a crowded 7-button block. The menu is a native
  // <details> (no toggle JS); its <summary>/items are .action-btn, which the
  // row's click-to-open handler already ignores.
  // The run's matched launcher tools (row.matched_tools, e.g. a package's Explorer)
  // as VIEW entries of the global Runs page's Actions menu: that page folds the Tools
  // column away, so this is where its rows reach them. Same button and delegated
  // handler as toolsCell (_onToolLaunchClick). Kept out of _actionList so the
  // per-study Simulations tab, which has its own Tools column, shows each once.
  function _toolActions(row) {
    var tools = (row && row.matched_tools) || [];
    return tools.filter(function (t) { return t.kind === "launcher" && t.launch_url; }).map(function (t) {
      return {
        group: "VIEW",
        html: _toolLaunchButton(t),
        desc: "Open this run in " + (t.label || t.id || "this tool"),
      };
    });
  }

  function _globalActions(row) {
    var list = _actionList(row).concat(_toolActions(row));
    if (!list.length) return '<span style="color:#9ca3af;">—</span>';
    // One "⌄ Actions" menu per row: ALL actions — including 📊 Viz (first in VIEW) —
    // live inside it, grouped VIEW / DOWNLOAD / RE-RUN with an inline description each.
    // (No standalone primary button pulled out front — one clean trigger per row.)
    var GROUPS = [["VIEW", "View"], ["DOWNLOAD", "Download"], ["RERUN", "Re-run"], ["SHARE", "Share"]];
    var sections = GROUPS.map(function (g) {
      var items = list.filter(function (a) { return a.group === g[0]; });
      if (!items.length) return "";
      return '<div class="sim-action-menu-group">' +
        '<div class="sim-action-menu-header" style="font-size:10px;text-transform:uppercase;' +
        'letter-spacing:.05em;color:#94a3b8;padding:6px 8px 2px;">' + g[1] + '</div>' +
        items.map(function (a) {
          return '<div class="sim-action-menu-item' + (a.cls ? ' ' + esc(a.cls) : '') +
            '" style="display:flex;align-items:center;gap:6px;">' +
            a.html +
            (a.desc ? '<span class="sim-action-desc" style="color:#94a3b8;font-size:11px;">' +
              esc(a.desc) + '</span>' : '') +
            '</div>';
        }).join("") + '</div>';
    }).join("");
    return '<details class="sim-action-menu">' +
        '<summary class="action-btn" title="Row actions" aria-label="Actions">⌄ Actions</summary>' +
        '<div class="sim-action-menu-list" role="menu">' + sections + '</div>' +
      '</details>';
  }

  // Global handler for the ⬇/↻ action buttons rendered above (sim-table.js is
  // an IIFE, so expose on window like the other row helpers). One-click
  // reproduce: POST /api/study-reproduce (reproducible-rerun-spine Task 4 —
  // replays the run's recorded manifest, never the study's current spec),
  // then refresh whichever Simulations table is mounted (global Sim-DB page
  // and/or per-study tab — both expose a refresh hook when present).
  function _rerunSim(runId, btnEl, studySlug) {
    if (!runId) return;
    var origLabel = btnEl ? btnEl.textContent : "";
    if (btnEl) { btnEl.disabled = true; btnEl.textContent = "… rerunning"; }
    fetch("/api/study-reproduce", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id: runId, study: studySlug || "" }),
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; })
        .catch(function () { return { ok: r.ok, status: r.status, body: {} }; });
    }).then(function (res) {
      if (btnEl) { btnEl.disabled = false; btnEl.textContent = origLabel || "↻ Rerun"; }
      var body = res.body || {};
      if (!res.ok) {
        var errMsg = "Rerun failed: " + (body.error || res.status);
        if (typeof _showToast === "function") _showToast(errMsg, { danger: true });
        else alert(errMsg);
        return;
      }
      var okMsg = "Rerun launched" + (body.run_id ? " — new run " + body.run_id : "");
      if (typeof _showToast === "function") _showToast(okMsg);
      else alert(okMsg);
      // Refresh whichever Simulations table(s) are on the current page.
      if (typeof window._initSimulations === "function") window._initSimulations(true);
      if (typeof window._loadStudySims === "function") window._loadStudySims(true);
    }).catch(function (err) {
      if (btnEl) { btnEl.disabled = false; btnEl.textContent = origLabel || "↻ Rerun"; }
      var netMsg = "Rerun failed: network error — " + err;
      if (typeof _showToast === "function") _showToast(netMsg, { danger: true });
      else alert(netMsg);
    });
  }
  window._rerunSim = _rerunSim;

  // Delegated ↻ Rerun click handling — wired ONCE at the document level
  // (not per-mount inside renderTable) because rows rendered by this module
  // reach the DOM through two different paths that don't share a common
  // container: the per-study SimTable.renderTable() mount AND the global
  // Sim-DB page's own tbody (walkthrough.js's _applySimFilter sets
  // tbody.innerHTML from renderRow() output directly, never calling
  // renderTable()). One document-level listener covers both without
  // duplicating wiring — and, critically, avoids double-firing that would
  // happen if a second listener were also added inside renderTable.
  //
  // Capture phase (the trailing `true`) is required, not just convenient:
  // the enclosing <tr> is itself clickable (opens the run) via its OWN
  // bubble-phase listener, so stopping propagation from a bubble-phase
  // document listener would run too late — the <tr> handler bubbles through
  // before an event reaches document. Capturing at document first lets
  // stopPropagation() here pre-empt the <tr> handler entirely.
  //
  // The run_id is read back from the enclosing <tr data-run-id="...">
  // (already safely HTML-escaped when rendered — see renderRow) rather than
  // interpolated into an inline onclick= JS string, which would need JS
  // string-escaping, not esc()'s HTML-entity escaping: the browser
  // HTML-decodes an attribute value before compiling it as JS, so a literal
  // `'` in run_id would decode back to `'` and terminate the string early.
  function _onRerunButtonClick(e) {
    var btn = e.target.closest(".rerun-btn");
    if (!btn) return;
    e.stopPropagation();
    var tr = btn.closest("tr[data-run-id]");
    var runId = tr ? tr.getAttribute("data-run-id") : "";
    if (!runId) return;
    var studySlug = tr ? tr.getAttribute("data-study") : "";
    _rerunSim(runId, btn, studySlug);
  }
  document.addEventListener("click", _onRerunButtonClick, true);

  // Land-on-demand for a remote run: POST /api/remote-run-land-artifacts (fold
  // analyses.json + copy ptools/*.tsv into .pbg/runs/<run_id>/), then refresh so
  // ⬇ Analyses resolves (the PTools viewer reads study folders only: landing into a
  // study, remote-run-land, is what makes a run viewable there). Same delegated,
  // capture-phase, read-id-from-<tr> idiom as ↻ Rerun above.
  // A remote row's run id and the deployment it was dispatched to, as <tr> attributes. The deployment is sent back
  // with every action on the run, so the server routes it by its own record and refuses one that belongs to
  // another backend (docs/backend-adapters.md step 1c).
  function _remoteAttrs(row) {
    var ro = row && row.remote_origin;
    var simId = ro && ro.simulation_id;
    if (simId == null) return "";
    return ' data-remote-sim-id="' + esc(simId) + '"' +
      (ro.deployment ? ' data-remote-deployment="' + esc(ro.deployment) + '"' : "");
  }

  // Where the row's run went, for the server's record lookup: {deployment, study} from the button's <tr>.
  function _rowWhere(btn) {
    var tr = btn && btn.closest ? btn.closest("tr") : null;
    return {
      deployment: (tr && tr.getAttribute("data-remote-deployment")) || "",
      study: (tr && tr.getAttribute("data-study")) || "",
    };
  }
  function _whereQuery(where) {
    return (where.deployment ? "&deployment=" + encodeURIComponent(where.deployment) : "") +
      (where.study ? "&study=" + encodeURIComponent(where.study) : "");
  }

  // Opaque run ids (docs/backend-adapters.md §2.5): a remote run's id is sent as the string the row carries, never
  // coerced with Number() -- a compose-api / viva-core id would become NaN -> null. The server routes it by the run's
  // record and refuses a run whose backend does not offer the operation with 409 `not-offered`; an integer id ("12")
  // is read exactly as 12 was.
  function _landRemote(runId, simId, btn) {
    if (!runId || simId == null || simId === "") return;
    var orig = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "… landing"; }
    function _reset() { if (btn) { btn.disabled = false; btn.textContent = orig || "⬇ Land"; } }
    fetch("/api/remote-run-land-artifacts", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ simulation_id: String(simId), run_id: runId }, _rowWhere(btn))),
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; })
        .catch(function () { return { ok: r.ok, status: r.status, body: {} }; });
    }).then(function (res) {
      _reset();
      var b = res.body || {};
      if (!res.ok) {
        var em = "Land failed: " + (b.error || res.status);
        if (typeof _showToast === "function") _showToast(em, { danger: true }); else alert(em);
        return;
      }
      var n = b.ptools || 0;
      var msg = "Landed " + runId + " — " + n + " PTools file" + (n === 1 ? "" : "s")
        + (b.analyses ? " + analyses" : "") + ". Analyses + PTools viewer now available.";
      if (typeof _showToast === "function") _showToast(msg); else alert(msg);
      if (typeof window._initSimulations === "function") window._initSimulations(true);
      if (typeof window._loadStudySims === "function") window._loadStudySims(true);
    }).catch(function (err) {
      _reset();
      var nm = "Land failed: network error — " + err;
      if (typeof _showToast === "function") _showToast(nm, { danger: true }); else alert(nm);
    });
  }
  window._landRemote = _landRemote;

  // Land a /viva/v1 run's results into its study (POST /api/remote-run-land {study, simulation_id: <run id>}),
  // then refresh so the landed run replaces its pending row. Same delegated, read-from-<tr> idiom as ⬇ Land.
  // A run whose results are copied file by file (a parquet store, gigabytes) answers 202 with its progress until the
  // copy is complete: the same request is sent again, and the button shows how far it is.
  var LAND_AGAIN_MS = 1000;
  // A thin bar after the button while a landing copies (the server's 202 carries files and bytes done); `p` null removes it.
  function _landBar(btn, p) {
    if (!btn || !btn.parentNode) return;
    var bar = btn.parentNode.querySelector(".land-bar");
    if (!p) { if (bar) bar.remove(); return; }
    if (!window.CloudRunProgress) return;
    var lp = window.CloudRunProgress.landing(p);
    if (!bar) {
      bar = document.createElement("span");
      bar.className = "land-bar";
      bar.setAttribute("role", "progressbar");
      bar.style.cssText = "display:inline-block;width:90px;height:6px;margin-left:6px;border-radius:3px;" +
        "background:#e5e7eb;overflow:hidden;vertical-align:middle";
      bar.innerHTML = '<span style="display:block;height:100%;width:0;background:#2563eb;transition:width .4s"></span>';
      btn.insertAdjacentElement("afterend", bar);
    }
    bar.firstChild.style.width = lp.pct + "%";
    bar.setAttribute("aria-valuenow", String(lp.pct));
    bar.title = (p.bytes || p.files) ? lp.text : "copying the results from the cluster";
  }

  // The time since the click, ticking every second beside the button: the server answers a landing request only after
  // it has copied for ~20-30 s, so without this nothing on the page moves until the first answer. `on` false stops it.
  function _landClock(btn, on) {
    if (!btn) return;
    if (!on && btn._landStop) { btn._landStop(); btn._landStop = null; }   // stopped even when a redraw detached the button
    if (!btn.parentNode) return;
    var clock = btn.parentNode.querySelector(".land-clock");
    if (!on) {
      if (clock) clock.remove();
      return;
    }
    if (btn._landStop || !window.CloudRunProgress) return;
    clock = document.createElement("span");
    clock.className = "land-clock";
    clock.style.cssText = "margin-left:6px;font-size:12px;color:#6b7280";
    btn.insertAdjacentElement("afterend", clock);
    btn._landStop = window.CloudRunProgress.tickElapsed(clock, 0);
  }

  function _landVivaRun(studySlug, vivaRunId, btn, label) {
    if (!studySlug || !vivaRunId) return;
    var orig = label || (btn ? btn.textContent : "");
    if (btn) {
      btn.disabled = true; btn.textContent = "… landing"; btn.title = "";
      _landClock(btn, true);
      if (btn.parentNode && !btn.parentNode.querySelector(".land-bar")) _landBar(btn, {});   // the track is there from the click
    }
    // Never a blocking dialog (this file has no toast to fall back on): success refreshes the table, where the
    // landed run replaces its pending row; a refusal stays on the button, with the reason as its tooltip.
    function _refused(reason) {
      _landClock(btn, false);
      _landBar(btn, null);
      if (btn) { btn.disabled = false; btn.textContent = "⚠ Not landed"; btn.title = reason; }
      if (window.console) console.warn("Land " + vivaRunId + ": " + reason);
    }
    fetch((window.__BASE_PATH__ || "") + "/api/remote-run-land", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ study: studySlug, simulation_id: vivaRunId, deployment: _rowWhere(btn).deployment }),
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; })
        .catch(function () { return { ok: r.ok, status: r.status, body: {} }; });
    }).then(function (res) {
      if (!res.ok) { _refused((res.body || {}).error || ("HTTP " + res.status)); return; }
      if (res.status === 202) {
        var p = res.body || {};
        if (btn) {
          btn.textContent = "… " + ((p.bytes_done || 0) / 1e9).toFixed(1) + " of " +
            ((p.bytes || 0) / 1e9).toFixed(1) + " GB";
          btn.title = (p.files_done || 0) + " of " + (p.files || 0) + " files copied";
          _landBar(btn, p);
        }
        setTimeout(function () { _landVivaRun(studySlug, vivaRunId, btn, orig); }, LAND_AGAIN_MS);
        return;
      }
      _landClock(btn, false);
      _landBar(btn, null);
      if (btn) { btn.disabled = false; btn.textContent = orig || "⬇ Land results"; btn.title = ""; }
      if (typeof window._clearCloudRunLine === "function") window._clearCloudRunLine();
      if (typeof window._initSimulations === "function") window._initSimulations(true);
      if (typeof window._loadStudySims === "function") window._loadStudySims(true);
    }).catch(function (err) { _refused("network error — " + err); });
  }
  window._landVivaRun = _landVivaRun;

  function _onLandVivaClick(e) {
    var btn = e.target.closest(".land-viva-btn");
    if (!btn) return;
    e.stopPropagation();
    var tr = btn.closest("tr[data-remote-sim-id]");
    if (!tr) return;
    _landVivaRun(tr.getAttribute("data-study") || "", tr.getAttribute("data-remote-sim-id") || "", btn);
  }
  document.addEventListener("click", _onLandVivaClick, true);

  // 🔓 Make public: the run's backend changes who may read it (POST /api/remote-run-visibility). Confirmed first,
  // since it exposes the run, its files and the other runs of any comparison it is in; the server's error (not
  // signed in, not the owner, 409 not-offered) is shown as it comes.
  function _makePublic(simId, btn) {
    if (simId == null || simId === "") return;
    if (!window.confirm("Make run " + simId + " public? Anyone will be able to read it and its results, along " +
                        "with the other runs of any comparison it is in.")) return;
    var orig = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "… sharing"; }
    fetch((window.__BASE_PATH__ || "") + "/api/remote-run-visibility", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ simulation_id: String(simId), visibility: "public" }, _rowWhere(btn))),
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; })
        .catch(function () { return { ok: r.ok, status: r.status, body: {} }; });
    }).then(function (res) {
      if (btn) { btn.disabled = false; btn.textContent = orig || "🔓 Make public"; }
      if (!res.ok) { _toast("Could not make the run public: " + ((res.body || {}).error || res.status)); return; }
      var changed = (res.body || {}).changed || [];
      _toast("Run " + simId + " is public" + (changed.length > 1 ? " (with " + (changed.length - 1) +
             " other run" + (changed.length > 2 ? "s" : "") + " of its comparisons)" : "") + ".");
      if (typeof window._initSimulations === "function") window._initSimulations(true);
      if (typeof window._loadStudySims === "function") window._loadStudySims(true);
    }).catch(function (err) {
      if (btn) { btn.disabled = false; btn.textContent = orig || "🔓 Make public"; }
      _toast("Could not make the run public: network error — " + err);
    });
  }

  function _onMakePublicClick(e) {
    var btn = e.target.closest(".make-public-btn");
    if (!btn) return;
    e.stopPropagation();
    var tr = btn.closest("tr[data-remote-sim-id]");
    if (!tr) return;
    _makePublic(tr.getAttribute("data-remote-sim-id") || "", btn);
  }
  document.addEventListener("click", _onMakePublicClick, true);

  function _onLandButtonClick(e) {
    var btn = e.target.closest(".land-remote-btn");
    if (!btn) return;
    e.stopPropagation();
    var tr = btn.closest("tr[data-run-id]");
    var runId = tr ? tr.getAttribute("data-run-id") : "";
    var simId = tr ? tr.getAttribute("data-remote-sim-id") : "";
    _landRemote(runId, simId, btn);
  }
  document.addEventListener("click", _onLandButtonClick, true);

  // ⬇ Analysis files for a REMOTE run — one click lands then downloads (replaces
  // the old separate ⬇ Land). POST /api/remote-run-land-artifacts folds
  // analyses.json + ptools/*.tsv into .pbg/runs/<run_id>/, which is exactly what
  // makes the local artifact resolve; then download it. Reads run_id + sim id from
  // the <tr>, capture-phase + stopPropagation like the other row buttons.
  function _landThenDownloadAnalyses(runId, simId, btn) {
    if (!runId || simId == null || simId === "") return;
    var BP = window.__BASE_PATH__ || "";
    var orig = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "… landing"; }
    fetch("/api/remote-run-land-artifacts", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.assign({ simulation_id: String(simId), run_id: runId }, _rowWhere(btn))),
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; })
        .catch(function () { return { ok: r.ok, status: r.status, body: {} }; });
    }).then(function (res) {
      if (btn) { btn.disabled = false; btn.textContent = orig || "⬇ Analysis files"; }
      if (!res.ok) { _toast("Could not land analysis files: " + ((res.body || {}).error || res.status)); return; }
      // Landed — download the now-resolvable analyses artifact.
      var a = document.createElement("a");
      a.href = BP + "/api/composite-run/" + encodeURIComponent(runId) + "/artifact/analyses";
      a.setAttribute("download", "");
      document.body.appendChild(a); a.click(); a.remove();
      if (typeof window._initSimulations === "function") window._initSimulations(true);
      if (typeof window._loadStudySims === "function") window._loadStudySims(true);
    }).catch(function (err) {
      if (btn) { btn.disabled = false; btn.textContent = orig || "⬇ Analysis files"; }
      _toast("Could not land analysis files: " + err);
    });
  }

  function _onAnalysisFilesRemoteClick(e) {
    var btn = e.target.closest(".analysis-files-remote-btn");
    if (!btn) return;
    e.stopPropagation();
    var tr = btn.closest("tr[data-run-id]");
    var runId = tr ? tr.getAttribute("data-run-id") : "";
    var simId = tr ? tr.getAttribute("data-remote-sim-id") : "";
    _landThenDownloadAnalyses(runId, simId, btn);
  }
  document.addEventListener("click", _onAnalysisFilesRemoteClick, true);

  // Open a remote run's figures from its backend. The local artifact link 404s for a remote
  // run (viz is never landed), so fetch the figure list by-id
  // (/api/remote-analysis-figures?simulation_id=… — fast, not the slow list
  // endpoint) and embed each figure from /api/remote-analysis-figure into a
  // self-contained gallery window (iframe for .html, <img> for images). No
  // figures yet → a "pending" message, never a 404.
  function _openRemoteVizGallery(simId, btnEl) {
    if (!simId) return;
    var BP = window.__BASE_PATH__ || "";
    var orig = btnEl ? btnEl.textContent : "";
    if (btnEl) { btnEl.disabled = true; btnEl.textContent = "… loading"; }
    // Open synchronously in the click so it isn't popup-blocked.
    var w = window.open("", "_blank");
    var shell = function (bodyHtml) {
      if (!w) return;
      w.document.open();
      w.document.write('<!doctype html><meta charset="utf-8"><title>Remote run ' + simId +
        ' — figures</title><body style="font-family:system-ui,-apple-system,sans-serif;margin:20px;color:#0f172a">' +
        bodyHtml + '</body>');
      w.document.close();
    };
    shell('<p>Loading figures for simulation ' + esc(simId) + '…</p>');
    var where = _rowWhere(btnEl);
    fetch(BP + "/api/remote-analysis-figures?simulation_id=" + encodeURIComponent(simId) + _whereQuery(where))
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (btnEl) { btnEl.disabled = false; btnEl.textContent = orig || "📊 Viz"; }
        if (d && d.terminal && d.error) {  // refused: the run belongs to another backend (step 1c)
          if (w) shell('<p>' + esc(d.error) + '</p>'); else _toast(d.error);
          return;
        }
        if (!d || !d.available) {
          var reason = (d && d.reason) || "no-figures";
          var msg = 'No rendered figures for simulation ' + esc(simId) + ' yet (' + esc(reason) +
            '). They appear once the remote analysis completes — use 🧪 Re-run analysis, or ⬇ Analysis files to pull what exists.';
          if (w) shell('<p>' + msg + '</p>'); else _toast(msg);
          return;
        }
        var html = '<h2 style="font-size:16px;margin:0 0 4px">Simulation ' + esc(simId) + ' — figures</h2>';
        var nFigs = 0;
        (d.analyses || []).forEach(function (a) {
          var figs = a.figures || [];
          if (!figs.length) return;
          html += '<h3 style="font-size:13px;color:#475569;margin:18px 0 6px">' + esc(a.name) +
            ' <span style="font-weight:400;color:#94a3b8">(' + figs.length + ')</span></h3>';
          figs.forEach(function (f) {
            nFigs++;
            var url = BP + "/api/remote-analysis-figure?simulation_id=" + encodeURIComponent(simId) +
              "&analysis=" + encodeURIComponent(a.name) + "&path=" + encodeURIComponent(f.path) + _whereQuery(where);
            html += /\.(svg|png|gif|jpe?g)$/i.test(f.path)
              ? '<div style="margin:8px 0"><img src="' + url + '" style="max-width:100%;border:1px solid #e2e8f0"></div>'
              : '<iframe src="' + url + '" style="width:100%;height:520px;border:1px solid #e2e8f0" loading="lazy"></iframe>';
          });
        });
        if (!nFigs) html += '<p>Analyses present but no rendered figures (ptools tables only).</p>';
        if (w) shell(html); else _toast("Opened " + nFigs + " figures for sim " + simId);
      })
      .catch(function (err) {
        if (btnEl) { btnEl.disabled = false; btnEl.textContent = orig || "📊 Viz"; }
        var m = "Failed to load remote figures for sim " + simId + ": " + err;
        if (w) shell('<p style="color:#c00">' + esc(String(err)) + '</p>'); else _toast(m);
      });
  }

  function _onVizRemoteClick(e) {
    var btn = e.target.closest(".viz-remote-btn");
    if (!btn) return;
    e.stopPropagation();
    var tr = btn.closest("tr[data-remote-sim-id]");
    var simId = tr ? tr.getAttribute("data-remote-sim-id") : "";
    _openRemoteVizGallery(simId, btn);
  }
  document.addEventListener("click", _onVizRemoteClick, true);

  // One-click analysis re-run for a completed REMOTE simulation:
  // POST /api/remote-run-analysis (the run's backend recomputes its analyses).
  // Then poll /api/remote-run-poll?analysis_id=… so the operator gets a real
  // terminal signal (the analysis job pulls a multi-GB image before it runs, so
  // "launched" alone is not useful feedback). Polling is a courtesy: giving up
  // never means the analysis failed, and the toast says so.
  var ANALYSIS_POLL_MS = 10000;
  var ANALYSIS_POLL_MAX = 30;  // ~5 min ceiling, matching vivarium_workbench_sms/sms_legacy.py

  function _toast(msg) {
    if (typeof _showToast === "function") _showToast(msg); else alert(msg);
  }

  function _pollAnalysis(analysisId, attempt) {
    if (attempt >= ANALYSIS_POLL_MAX) {
      _toast("Analysis " + analysisId + " still running — check back shortly.");
      return;
    }
    fetch("/api/remote-run-poll?analysis_id=" + encodeURIComponent(analysisId))
      .then(function (r) { return r.json(); })
      .then(function (body) {
        var phase = body && body.phase;
        if (phase === "done") {
          _toast("Analysis " + analysisId + " completed.");
          if (typeof window._initSimulations === "function") window._initSimulations(true);
          if (typeof window._loadStudySims === "function") window._loadStudySims(true);
          return;
        }
        if (phase === "failed") {
          _toast("Analysis " + analysisId + " failed: " + (body.error || "see the backend's logs"));
          return;
        }
        setTimeout(function () { _pollAnalysis(analysisId, attempt + 1); }, ANALYSIS_POLL_MS);
      })
      .catch(function () {
        setTimeout(function () { _pollAnalysis(analysisId, attempt + 1); }, ANALYSIS_POLL_MS);
      });
  }

  function _runSimAnalysis(simulationId, btnEl, studySlug) {
    if (!simulationId) return;
    var origLabel = btnEl ? btnEl.textContent : "";
    if (btnEl) { btnEl.disabled = true; btnEl.textContent = "… analyzing"; }
    fetch("/api/remote-run-analysis", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ simulation_id: String(simulationId), study: studySlug || "",
                             deployment: _rowWhere(btnEl).deployment }),
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, body: j }; })
        .catch(function () { return { ok: r.ok, status: r.status, body: {} }; });
    }).then(function (res) {
      if (btnEl) { btnEl.disabled = false; btnEl.textContent = origLabel || "🧪 Analysis"; }
      var body = res.body || {};
      if (!res.ok) {
        // Surface the server's real error (the handler returns 502 {error, …} on
        // a backend failure, 400/401/404 for known cases) plus the HTTP status,
        // rather than a bare generic message — so the actual cause is visible.
        _toast("Analysis failed to start (HTTP " + res.status + "): " +
          (body.error || body.detail || "no error detail returned by the server"));
        return;
      }
      _toast("Analysis launched for simulation " + simulationId +
        (body.analysis_id ? " — analysis " + body.analysis_id : ""));
      if (body.analysis_id) _pollAnalysis(body.analysis_id, 0);
    }).catch(function (err) {
      if (btnEl) { btnEl.disabled = false; btnEl.textContent = origLabel || "🧪 Analysis"; }
      _toast("Analysis failed to start: network error — " + err);
    });
  }
  window._runSimAnalysis = _runSimAnalysis;

  // Same delegation/capture-phase rationale as _onRerunButtonClick above.
  function _onRunAnalysisButtonClick(e) {
    var btn = e.target.closest(".run-analysis-btn");
    if (!btn) return;
    e.stopPropagation();
    var tr = btn.closest("tr[data-remote-sim-id]");
    var simId = tr ? tr.getAttribute("data-remote-sim-id") : "";
    if (!simId) return;
    // Confirm before dispatch — this fires a REAL compute job on the run's
    // backend, not a local action. An accidental per-row click of
    // this class previously caused a 36-job misfire, so gate it.
    if (!window.confirm(
        "Re-run analysis for simulation " + simId + "?\n\n" +
        "This dispatches a real compute job on the run's backend (it recomputes the run's analyses).")) {
      return;
    }
    _runSimAnalysis(simId, btn, tr ? tr.getAttribute("data-study") : "");
  }
  document.addEventListener("click", _onRunAnalysisButtonClick, true);

  // Render one <tr>. opts.scope === 'study' drops Investigation + Study columns.
  // opts.dropIds (set by renderTable() after dropEmptyColumns()) skips the
  // STUDY_COLS cells that were determined dead across the whole table; global
  // Sim-DB callers that build rows via renderRow() directly (not renderTable())
  // never pass it, so their columns are unaffected.
  // Global Runs page row (6-column redesign): Run (name + study·investigation·
  // composite subtext) · Config · Kind (origin+emitter) · Time · Status ·
  // Actions (primary + ⋯ menu). Source moves to the run-name tooltip; Location/
  // Tools fold away. The per-study Simulations tab keeps the legacy wide layout
  // (renderRow's studyScope branch below) since it drops Study/Investigation.
  function _renderGlobalRow(row) {
    var runId = row.run_id || "";
    var runLabel = row.sim_name || row.label || runId;
    var st = study(row), inv = investigation(row);
    var sep = ' <span style="color:#d1d5db;">·</span> ';
    var subBits = [];
    if (st) subBits.push('<span style="color:#4b5563;">' + esc(st) + "</span>");
    if (inv) subBits.push('<span style="color:#9ca3af;">' + esc(inv) + "</span>");
    var comp = composite(row);
    var sub = subBits.join(sep);
    if (comp) sub += (sub ? sep : "") + comp;
    var titleTip = runId + (row.db_path ? "\n" + row.db_path : "");
    var runCell =
      '<div style="min-width:0;">' +
        '<div style="font-size:12px;color:#111827;font-weight:500;overflow:hidden;' +
          'text-overflow:ellipsis;white-space:nowrap;" title="' + esc(titleTip) + '">' +
          esc(runLabel) + "</div>" +
        '<div style="font-size:11px;color:#6b7280;overflow:hidden;text-overflow:ellipsis;' +
          'white-space:nowrap;margin-top:2px;">' + (sub || "") + "</div>" +
      "</div>";
    var kindCell =
      '<div style="display:flex;flex-direction:column;gap:3px;align-items:flex-start;">' +
        originPill(row) + emitterPill(row.emitter_type) + "</div>";
    var td = function (h, extra) {
      return '<td style="padding:8px;' + (extra || "") + '">' + h + "</td>";
    };
    var cells =
      td(runCell, "overflow:hidden;") +
      td(config(row), "overflow:hidden;") +
      td(kindCell) +
      td(esc(fmtTime(row.completed_at || row.started_at)), "color:#6b7280;white-space:nowrap;") +
      td('<span class="run-status-live">' + statusChip(row.status) + "</span>") +
      td('<div class="run-actions">' + _globalActions(row) + "</div>", "vertical-align:middle;");
    var remoteSimId = row.remote_origin && row.remote_origin.simulation_id;
    var remoteAttr = _remoteAttrs(row);
    return '<tr data-run-id="' + esc(runId) + '" data-study="' + esc(study(row)) + '"' + remoteAttr +
      ' style="border-bottom:1px solid #f3f4f6;cursor:pointer;" ' +
      'title="Click to open this run">' + cells + "</tr>";
  }

  function renderRow(row, opts) {
    opts = opts || {};
    var studyScope = opts.scope === "study";
    if (!studyScope) return _renderGlobalRow(row);
    var dropIds = opts.dropIds || null;
    var keep = function (id) { return !dropIds || dropIds.indexOf(id) === -1; };
    var runId = row.run_id || "";
    var runLabel = row.sim_name || row.label || runId;
    var td = function (h, extra) { return '<td style="padding:6px 8px;' + (extra || "") + '">' + h + "</td>"; };
    var cells = "";
    if (!studyScope) {
      var inv = investigation(row), st = study(row);
      cells += td(inv ? '<code style="font-size:12px;color:#374151;">' + esc(inv) + "</code>" : '<span style="color:#9ca3af;">—</span>', "overflow-wrap:anywhere;");
      cells += td(st ? '<code style="font-size:12px;color:#374151;">' + esc(st) + "</code>" : '<span style="color:#9ca3af;">—</span>', "overflow-wrap:anywhere;");
    }
    if (keep("run")) cells += td('<code style="font-size:11px;color:#6b7280;display:block;overflow:hidden;' +
      'text-overflow:ellipsis;white-space:nowrap;" title="' + esc(runId + (row.db_path ? "\n" + row.db_path : "")) +
      '">' + esc(runLabel) + "</code>", "overflow:hidden;");
    if (keep("composite")) cells += td(composite(row), "overflow:hidden;");
    if (keep("source")) cells += td(sourceCell(row), "overflow:hidden;");
    if (keep("ranby")) cells += td(ranByCell(row), "overflow:hidden;");
    if (keep("config")) cells += td(config(row), "overflow:hidden;max-width:320px;");
    if (keep("location")) cells += td(location(row), "overflow:hidden;");
    if (keep("origin")) cells += td(originPill(row));
    if (keep("emitter")) cells += td(emitterPill(row.emitter_type));
    if (keep("time")) cells += td(esc(fmtTime(row.completed_at || row.started_at)), "color:#6b7280;");
    // .run-status-live: a stable hook so live-status polling (item 84) can
    // replace just this chip in place once a remote row's real phase is
    // known, without knowing this column's position among the others (which
    // varies — dropEmptyColumns can remove neighboring columns per-page).
    if (keep("status")) cells += td('<span class="run-status-live">' + statusChip(row.status) + "</span>");
    if (keep("tools")) cells += td(toolsCell(row), "overflow:hidden;text-overflow:ellipsis;white-space:nowrap;");
    if (keep("actions")) cells += td('<div class="run-actions">' + _actions(row) + '</div>', "vertical-align:middle;");
    // data-remote-sim-id: the remote deployment's simulation database id, present
    // only for remote rows. The 🧪 Analysis handler reads it back from here rather
    // than having it interpolated into an inline onclick= string (same reason as
    // data-run-id — see _actions).
    var remoteSimId = row.remote_origin && row.remote_origin.simulation_id;
    var remoteAttr = _remoteAttrs(row);
    return '<tr data-run-id="' + esc(runId) + '" data-study="' + esc(study(row)) + '"' + remoteAttr + " " +
      'style="border-bottom:1px solid #f3f4f6;cursor:pointer;" ' +
      'title="Click to open this run — its study, or the Composite Explorer">' + cells + "</tr>";
  }

  var STUDY_COLS = [
    { label: "Run", key: "run", id: "run" }, { label: "Composite", key: "composite", id: "composite" },
    // Source (repo@commit) — carries an html() accessor so an all-"—" column
    // (a workspace with no resolvable checkout) is dropped like Location/Emitter.
    { label: "Source", key: "source", id: "source", html: function (row) { return sourceCell(row); } },
    // Ran by (github login) — html() accessor so an all-"—" column (no run
    // recorded a user) is dropped like Source/Location/Emitter.
    { label: "Ran by", key: "ranby", id: "ranby", html: function (row) { return ranByCell(row); } },
    { label: "Config", key: "config", id: "config" },
    // `html` = the same render fn used for the cell. dropEmptyColumns() only
    // considers columns that carry one (see below) — Location/Emitter render
    // a plain "—" when unset, so an all-"—" column is genuinely dead; other
    // columns (e.g. Composite's "⚠ none") render meaningful content even
    // when the underlying value is missing, so they're left unmarked and
    // always kept.
    { label: "Location", key: "location", id: "location", html: function (row) { return location(row); } },
    { label: "Origin", key: "origin", id: "origin" },
    { label: "Emitter", key: "emitter", id: "emitter", html: function (row) { return emitterPill(row.emitter_type); } },
    { label: "Time", key: "time", id: "time" }, { label: "Status", key: "status", id: "status" },
    { label: "Tools", key: "tools", id: "tools" }, { label: "", key: null, id: "actions" },
  ];

  // Generic pre-render pass (Fable A #2 / study-design-fable-pass spec R3):
  // a table column whose rendered content is empty/"—" for EVERY row is
  // dropped rather than shown as a column of dashes. Only columns that carry
  // an `html(row)` accessor participate — columns without one (blank header,
  // interactive controls, or a warning-style empty state) always stay.
  // Shared by this module's Simulations runs table and study-detail.js's
  // Readouts table (window.SimTable.dropEmptyColumns).
  function _cellTextEmpty(html) {
    var text = String(html == null ? "" : html).replace(/<[^>]*>/g, "").trim();
    return text === "" || text === "—" || text === "-";
  }
  function dropEmptyColumns(rows, cols) {
    rows = rows || [];
    if (!rows.length) return cols;
    return cols.filter(function (c) {
      if (typeof c.html !== "function") return true;
      return rows.some(function (r) { return !_cellTextEmpty(c.html(r)); });
    });
  }

  // Active (not-finished) run statuses — always pin to the top of a sorted table
  // (a just-launched cloud run can't rise on the frozen bulk remote timestamp).
  var _ACTIVE_RUN_STATUSES = { queued: 1, running: 1, pending: 1, submitted: 1,
                               in_progress: 1, started: 1, dispatching: 1 };
  function _isActiveRun(row) {
    return !!_ACTIVE_RUN_STATUSES[String((row && row.status) || "").toLowerCase()];
  }

  function sortValue(row, key) {
    if (key === "time") return row.completed_at || row.started_at || 0;
    if (key === "composite") return String(row.spec_id || "").toLowerCase();
    if (key === "source") {
      var s = row.source_ref || {};
      return ((s.repo || "") + " " + (s.commit_short || "")).toLowerCase();
    }
    if (key === "emitter") return String(row.emitter_type || "").toLowerCase();
    if (key === "origin") return originLabel(row).toLowerCase();
    if (key === "status") return String(row.status || "").toLowerCase();
    if (key === "location") return String(row.store_path || row.db_path || "").toLowerCase();
    if (key === "run") return String(row.sim_name || row.label || row.run_id || "").toLowerCase();
    if (key === "config") {
      var c = row.config || {};
      return Object.keys(c).length ? JSON.stringify(c).toLowerCase() : "";
    }
    // Tools: matched-tool label, tool-less rows to the end (see walkthrough.js's
    // _simSortValue for the same convention) so clicking Tools groups the
    // tool-linked runs and floats them up on the first (ascending) click.
    if (key === "tools") {
      var mt = row.matched_tools || [];
      return mt.length ? String(mt[0].label || mt[0].id || "").toLowerCase() : "\uffff";
    }
    return "";
  }

  // Render a sortable, clickable <table> of rows into `mount` (study Simulations
  // tab). Clicking a header toggles asc/desc; clicking a row opens the run. State
  // is stashed on the mount so re-sorts don't re-fetch.
  function renderTable(mount, rows, opts) {
    opts = opts || { scope: "study" };
    if (!mount) return;
    if (!rows || !rows.length) {
      mount.innerHTML = '<p class="empty-state muted" style="margin:0">No simulations recorded for this study yet.</p>';
      return;
    }
    mount._simRows = rows;
    var sort = mount._simSort || { key: "time", dir: "desc" };
    mount._simSort = sort;
    var sorted = rows.slice().sort(function (a, b) {
      // Active runs (queued/running) always pin to the top, regardless of the
      // column sort — a live run can't rise on the frozen bulk remote timestamp.
      var aa = _isActiveRun(a), ba = _isActiveRun(b);
      if (aa !== ba) return aa ? -1 : 1;
      var av = sortValue(a, sort.key), bv = sortValue(b, sort.key);
      var c = av < bv ? -1 : av > bv ? 1 : 0;
      return sort.dir === "asc" ? c : -c;
    });
    // R3 — no dead columns: drop any STUDY_COLS entry whose cell is empty
    // across every row in this table (see dropEmptyColumns above).
    var cols = dropEmptyColumns(rows, STUDY_COLS);
    var dropIds = cols.length === STUDY_COLS.length ? null : STUDY_COLS
      .filter(function (c) { return cols.indexOf(c) === -1; })
      .map(function (c) { return c.id; });
    var rowOpts = dropIds ? { scope: opts.scope, onRowClick: opts.onRowClick, dropIds: dropIds } : opts;
    var head = "<thead><tr>" + cols.map(function (c) {
      var arrow = (c.key && c.key === sort.key) ? (sort.dir === "asc" ? " ▲" : " ▼") : "";
      var cursor = c.key ? "cursor:pointer;" : "";
      return '<th data-sort-key="' + (c.key || "") + '" style="text-align:left;padding:6px 8px;' +
        "border-bottom:2px solid #e5e7eb;font-size:12px;color:#6b7280;user-select:none;" + cursor +
        '">' + esc(c.label) + arrow + "</th>";
    }).join("") + "</tr></thead>";
    mount.innerHTML = '<table style="width:100%;border-collapse:collapse;">' + head +
      "<tbody>" + sorted.map(function (r) { return renderRow(r, rowOpts); }).join("") + "</tbody></table>";
    mount.querySelectorAll("th[data-sort-key]").forEach(function (th) {
      var key = th.getAttribute("data-sort-key");
      if (!key) return;
      th.addEventListener("click", function () {
        mount._simSort = { key: key, dir: (sort.key === key && sort.dir === "desc") ? "asc" : "desc" };
        renderTable(mount, mount._simRows, opts);
      });
    });
    mount.querySelectorAll("tr[data-run-id]").forEach(function (tr) {
      tr.addEventListener("click", function (e) {
        if (e.target.closest("a")) return;  // let ⬇ links work
        var id = tr.getAttribute("data-run-id");
        var row = rows.find(function (r) { return (r.run_id || "") === id; });
        if (!row) return;
        // Custom handler (study tab → per-run detail panel) wins; else the global
        // Sim-DB behavior (navigate to the run's study / Composite Explorer).
        if (typeof opts.onRowClick === "function") opts.onRowClick(row, tr);
        else if (window._openSimulation) window._openSimulation(row);
      });
    });
    // Composite links always open the run in the Composite Explorer (in-app,
    // nav preserved) with its saved config seeded — regardless of study assoc.
    mount.querySelectorAll(".sim-composite-link").forEach(function (link) {
      link.addEventListener("click", function (e) {
        e.stopPropagation();  // don't fall through to the row's default handler
        var rid = link.getAttribute("data-run-id");
        var row = rows.find(function (r) { return (r.run_id || "") === rid; });
        if (row && window._openCompositeFromRun) window._openCompositeFromRun(row);
      });
    });
    // Config cell: click to open a popover with the full config + Copy JSON.
    mount.querySelectorAll(".sim-config").forEach(function (el) {
      el.addEventListener("click", function (e) {
        e.stopPropagation();
        if (window._showConfigPopover) window._showConfigPopover(el);
      });
    });
    // Location cell: click to reveal the full path (wrap) and copy it.
    mount.querySelectorAll(".sim-loc").forEach(function (el) {
      el.addEventListener("click", function (e) {
        e.stopPropagation();  // don't trigger the row's open handler
        var full = el.getAttribute("data-loc") || "";
        if (!full) return;
        el.textContent = full;               // reveal the full path in place
        el.style.whiteSpace = "normal";
        el.style.wordBreak = "break-all";
        el.style.overflow = "visible";
        el.style.textOverflow = "clip";
        el.title = full;
        var done = function (ok) {
          var badge = document.createElement("span");
          badge.textContent = ok ? "  ✓ copied" : "  (copy failed)";
          badge.style.cssText = "color:" + (ok ? "#16a34a" : "#b91c1c") + ";font-size:10px;white-space:nowrap";
          el.appendChild(badge);
          setTimeout(function () { if (badge.parentNode) badge.parentNode.removeChild(badge); }, 1800);
        };
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(full).then(function () { done(true); }, function () { done(false); });
          } else {
            var ta = document.createElement("textarea");
            ta.value = full; document.body.appendChild(ta); ta.select();
            var ok = false; try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
            document.body.removeChild(ta); done(ok);
          }
        } catch (e3) { done(false); }
      });
    });
    // Drag-resizable columns, widths persisted per table namespace. Re-applied
    // on every renderTable() (the table is rebuilt each sort) — ColResize reads
    // the stored widths back, so a user's sizing survives sorts and reloads.
    if (window.ColResize) {
      var _tbl = mount.querySelector("table");
      if (_tbl) window.ColResize.apply(_tbl, "sim-" + (opts.scope || "study"));
    }
  }

  window.SimTable = {
    esc: esc, statusChip: statusChip, statusMeta: statusMeta, normalizeStatus: normalizeStatus, emitterPill: emitterPill, originPill: originPill,
    originLabel: originLabel, fmtTime: fmtTime, location: location, study: study,
    investigation: investigation, composite: composite, sourceCell: sourceCell, ranByCell: ranByCell, toolsCell: toolsCell,
    renderRow: renderRow, renderTable: renderTable, dropEmptyColumns: dropEmptyColumns,
    rowWhere: _rowWhere, whereQuery: _whereQuery, actionList: _actionList,
    globalActions: _globalActions,
  };
})();
