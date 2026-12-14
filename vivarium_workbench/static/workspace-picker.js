// workspace-picker.js — the sleek, self-describing workspace switcher.
//
// A always-visible "Workspace: <name> ▾" control in the rail header opens a
// searchable dropdown of workspaces. Picking one honors session-per-tab
// (pinned-for-life): it SPAWNS a new browser tab bound to that workspace via
// window.open('/?workspace=<catalog-name>') — session.js's ?workspace= bootstrap
// force-mints a fresh per-tab session and binds it — rather than re-pointing this
// tab. The current tab's workspace shows a "current" badge and is inert.
//
// Reads GET /api/workspaces (name, label, status, path). Best-effort: if that
// fails (snapshot / offline) the trigger stays but the menu shows an empty note.
// Status → dot: current/running ●green · stopped ○grey · stale ⚠amber · missing ⊘.
//
// Testable: filterWorkspaces() + statusMeta() are exported for Node tests; the
// DOM wiring auto-runs only in the browser.
(function () {
  "use strict";

  var STATUS = {
    current: { cls: "ready", dot: "●", label: "current" },
    running: { cls: "ready", dot: "●", label: "running" },
    stopped: { cls: "stopped", dot: "○", label: "stopped" },
    stale: { cls: "stale", dot: "⚠", label: "stale" },
    missing: { cls: "missing", dot: "⊘", label: "missing" },
    remote: { cls: "remote", dot: "☁", label: "remote build" },
  };

  function statusMeta(status) {
    return STATUS[status] || STATUS.stopped;
  }

  // Case-insensitive filter over name/label; empty query returns all, current first.
  function filterWorkspaces(items, query) {
    var q = String(query || "").trim().toLowerCase();
    var list = (items || []).filter(function (w) {
      if (!q) return true;
      var hay = ((w.label || "") + " " + (w.name || "")).toLowerCase();
      return hay.indexOf(q) !== -1;
    });
    return list.slice().sort(function (a, b) {
      var ac = a.status === "current" ? 0 : 1, bc = b.status === "current" ? 0 : 1;
      if (ac !== bc) return ac - bc;
      return String(a.label || a.name || "").localeCompare(String(b.label || b.name || ""));
    });
  }

  // Reduce the remote backend's flat build history (GET /api/source/builds) to one row
  // per distinct repo — its MOST RECENT build — normalized into the same
  // {name, label, status, path} shape a local workspace row has, so it can
  // share render()/openWs()/pin/recent-use machinery. Older builds of the
  // same repo (different branches/commits) stay reachable via the row's
  // "Branch settings" link into the full Source panel; this list's job is
  // "get me into a repo quickly," not replicate that panel's full picker.
  function normalizeRemoteBuilds(builds) {
    var latest = {};
    (builds || []).forEach(function (b) {
      if (!b || !b.repo) return;
      var prev = latest[b.repo];
      if (!prev || String(b.created_at || "") > String(prev.created_at || "")) {
        latest[b.repo] = b;
      }
    });
    return Object.keys(latest).sort().map(function (repo) {
      var b = latest[repo];
      return {
        name: null, path: "remote:" + repo, kind: "remote",
        status: "remote", simulator_id: b.simulator_id,
        label: b.repo + " @ " + String(b.commit || "").slice(0, 7)
          + " (build #" + b.simulator_id + ") [" + (b.branch || "") + "]",
      };
    });
  }

  // ── Pins + last-used (per-browser, localStorage) ────────────────────────────
  // Pinned workspaces float to the top; the rest sort by most-recently-opened.
  // Both are keyed by workspace PATH (stable across relabels).
  function _wsPins() {
    try { return JSON.parse(localStorage.getItem('viv.pinnedWorkspaces') || '[]') || []; }
    catch (e) { return []; }
  }
  function _wsPinned(path) { return _wsPins().indexOf(path) !== -1; }
  function _wsTogglePin(path) {
    var a = _wsPins(), i = a.indexOf(path);
    if (i >= 0) a.splice(i, 1); else a.push(path);
    try { localStorage.setItem('viv.pinnedWorkspaces', JSON.stringify(a)); } catch (e) { /* private mode */ }
    return i < 0;
  }
  function _wsLastUsed() {
    try { return JSON.parse(localStorage.getItem('viv.wsLastUsed') || '{}') || {}; }
    catch (e) { return {}; }
  }
  function _wsRecordUsed(path) {
    if (!path) return;
    var m = _wsLastUsed(); m[path] = Date.now();
    try { localStorage.setItem('viv.wsLastUsed', JSON.stringify(m)); } catch (e) { /* private mode */ }
  }
  // Order for the dropdown: current → pinned → most-recently-used → label.
  function _sortWorkspaces(list) {
    var pins = _wsPins(), lu = _wsLastUsed();
    return list.slice().sort(function (a, b) {
      var ac = a.status === 'current' ? 0 : 1, bc = b.status === 'current' ? 0 : 1;
      if (ac !== bc) return ac - bc;
      var ap = pins.indexOf(a.path) >= 0 ? 0 : 1, bp = pins.indexOf(b.path) >= 0 ? 0 : 1;
      if (ap !== bp) return ap - bp;
      var al = lu[a.path] || 0, bl = lu[b.path] || 0;
      if (al !== bl) return bl - al;   // most-recent first
      return String(a.label || a.name || '').localeCompare(String(b.label || b.name || ''));
    });
  }

  // The repo a workspace belongs to — the git-origin repo from the backend, else
  // a sensible fallback (remote rows carry it in `path` as "remote:<repo>"; local
  // rows without a git remote fall back to their catalog name).
  function _repoKey(ws) {
    if (ws.repo) return ws.repo;
    if (ws.path && ws.path.indexOf("remote:") === 0) return ws.path.slice(7);
    return ws.name || ws.label || ws.path || "";
  }
  // Collapse to ONE row per repo — the first of each group (the list is pre-sorted
  // current → pinned → most-recently-used, so the kept row is the "most relevant"
  // worktree). Returns {rows, hidden}. The current workspace is always kept.
  function collapseByRepo(list) {
    var seen = {}, out = [], hidden = 0;
    list.forEach(function (ws) {
      var k = _repoKey(ws);
      if (ws.status === "current" || !seen[k]) { seen[k] = true; out.push(ws); }
      else hidden++;
    });
    return { rows: out, hidden: hidden };
  }
  function _showAll() {
    try { return localStorage.getItem("viv.wsShowAll") === "1"; } catch (e) { return false; }
  }
  function _setShowAll(v) {
    try { localStorage.setItem("viv.wsShowAll", v ? "1" : "0"); } catch (e) { /* private mode */ }
  }

  // The dropdown's two sources, fetched in parallel: local catalog workspaces
  // (GET /api/workspaces) and remote builds (GET /api/source/builds). Remote
  // builds are the `builds` feature (docs/backend-adapters.md §2.1, step P3 F3):
  // when the declared features are KNOWN and lack it, no builds request is sent
  // (it would only 404). Unknown features (a failed fetch, or no
  // BackendFeatures on the page) behave as before: ask, and treat a failure as
  // "no builds". The wait on the features is bounded (FEATURES_WAIT_MS, the
  // same as the Source panel's): no answer by then counts as unknown, so the
  // builds request goes out as before. The local rows never wait on the
  // features: `onLocal(wsData)` (optional) fires as soon as /api/workspaces
  // answers. Resolves [wsData|null, buildsData|null]; never rejects.
  var FEATURES_WAIT_MS = 1500;
  function loadSources(fetchImpl, features, onLocal, waitMs) {
    function getJson(url) {
      return Promise.resolve().then(function () { return fetchImpl(url); })
        .then(function (r) { return r && r.ok ? r.json() : null; })
        .catch(function () { return null; });
    }
    var wait = (typeof waitMs === "number") ? waitMs : FEATURES_WAIT_MS;
    var timer = null;
    var ready = (features && typeof features.ready === "function")
      ? Promise.race([
          Promise.resolve().then(function () { return features.ready(); }).catch(function () { return null; }),
          new Promise(function (res) { timer = setTimeout(function () { res(null); }, wait); }),
        ]).then(function (f) { if (timer) clearTimeout(timer); return f; })
      : Promise.resolve(null);
    var wsFetch = getJson("/api/workspaces").then(function (ws) {
      if (typeof onLocal === "function") { try { onLocal(ws); } catch (e) { /* render error: ignore */ } }
      return ws;
    });
    var buildsFetch = ready.then(function (f) {
      if (f && f.known && (f.features || []).indexOf("builds") === -1) return null;
      return getJson("/api/source/builds");
    });
    return Promise.all([wsFetch, buildsFetch]);
  }

  // ── Hub-directory helpers (pure; shared by initHub + Node tests) ────────────
  // Trim trailing slashes so a directory `data` URL and a shell's ?data= compare
  // equal regardless of a stray slash.
  function _trimUrl(u) { return String(u || "").replace(/\/+$/, ""); }

  // The vivaworkbench.org subdomain ROOT for a directory entry (its own published
  // bundle), e.g. https://viva-genesis.vivaworkbench.org — or "" for an entry that
  // has no such subdomain (an externally-hosted CORS bundle).
  function _entrySubdomainUrl(e) {
    e = e || {};
    var host = e.subdomain
      ? String(e.subdomain).replace(/^https?:\/\//, "").replace(/\/.*$/, "")
      : "";
    if (host) return "https://" + _trimUrl(host);
    if (e.data && /^https?:\/\/[^.\/]+\.vivaworkbench\.org/i.test(e.data)) return _trimUrl(e.data);
    return "";
  }

  // The self-describing switch URL for a directory entry. On the apex hub shell
  // (``toSub`` falsy): a CORS bundle → the shared frontend in ?data= mode, else a
  // per-workspace subdomain via ?ws= — both root-relative to the apex. On a
  // WORKSPACE subdomain (``toSub`` true) there is no local /app shell, so switch
  // straight to the target's own ``<slug>.vivaworkbench.org`` root, and route any
  // externally-hosted entry through the apex /app shell with an ABSOLUTE URL.
  function hubSwitchHref(e, toSub) {
    e = e || {};
    if (toSub) {
      var sub = _entrySubdomainUrl(e);
      if (sub) return sub;
      return e.data
        ? "https://vivaworkbench.org/app/?data=" + encodeURIComponent(_trimUrl(e.data))
        : "https://vivaworkbench.org/app/?ws=" + encodeURIComponent(String(e.slug || ""));
    }
    return e.data
      ? "/app/?data=" + encodeURIComponent(_trimUrl(e.data))
      : "/app/?ws=" + encodeURIComponent(String(e.slug || ""));
  }

  // Map a directory (workspaces.json) list to switcher rows, marking the one the
  // current shell is showing as "current". The shell may be addressed as its data
  // origin (`?data=<subdomain>` or `?data=<cors-bundle>`, or basePath after the URL
  // is prettified) OR as its `?ws=<slug>`, so match on any of the entry's identities:
  // its data URL, its subdomain, or its slug.
  // ``toSub``: build each row's switch URL as the workspace's own subdomain root
  // (for a shell running on a ``<slug>.vivaworkbench.org`` subdomain, which has no
  // local /app shell) instead of the apex ``/app/?data=`` form.
  function hubRows(list, curData, curWs, toSub) {
    curData = _trimUrl(curData);
    curWs = String(curWs || "");
    return (list || []).map(function (e) {
      e = e || {};
      var sub = e.subdomain
        ? _trimUrl("https://" + String(e.subdomain).replace(/^https?:\/\//, ""))
        : "";
      var current =
        (!!curData && (_trimUrl(e.data) === curData || (!!sub && sub === curData)))
        || (!!curWs && String(e.slug || "") === curWs);
      return {
        kind: "hub",
        name: e.slug || e.name,      // stable id (search + keying)
        label: e.name || e.slug,     // pretty display
        description: e.description || "",
        avatar: e.avatar || "",      // optional; monogram otherwise
        switchUrl: hubSwitchHref(e, toSub),
        status: current ? "current" : "stopped",
      };
    });
  }

  // Standalone published bundle (no /workspaces.json directory to switch across):
  // the workspace AVATAR links home to the hub, since there is nothing to pick.
  // But the HUB SHELL (hubMode) DOES have a directory, so there the avatar opens
  // the dropdown like the name/caret — navigating home would make the switcher
  // (workspaces + the vivaworkbench.org link) unreachable when the rail is
  // collapsed to just the avatar. Live local workbench: null (never navigates).
  var HUB_HOME_URL = "https://vivaworkbench.org";
  function avatarHomeUrl(isSnap, onAvatar, hubMode) {
    return (isSnap && !hubMode && onAvatar) ? HUB_HOME_URL : null;
  }

  // The two ecosystem actions shown in the switcher dropdown, under the hub link:
  // run the current workspace locally, and publish your own. Both point at the hub's
  // Contribute view (run-locally recipe + publish steps). Pure + exported for tests.
  function hubActionsHtml() {
    var CONTRIBUTE = HUB_HOME_URL + "/#/build";
    return '<a class="viv-wsp-act-link" href="' + CONTRIBUTE + '" target="_top" rel="noopener">'
      + '<span class="viv-wsp-act-ico" aria-hidden="true">↓</span> Run this workspace locally</a>'
      + '<a class="viv-wsp-act-link" href="' + CONTRIBUTE + '" target="_top" rel="noopener">'
      + '<span class="viv-wsp-act-ico" aria-hidden="true">+</span> Publish your own →</a>';
  }

  var api = { HUB_HOME_URL: HUB_HOME_URL, avatarHomeUrl: avatarHomeUrl, filterWorkspaces: filterWorkspaces, statusMeta: statusMeta,
              normalizeRemoteBuilds: normalizeRemoteBuilds,
              collapseByRepo: collapseByRepo, repoKey: _repoKey,
              loadSources: loadSources,
              hubSwitchHref: hubSwitchHref, hubRows: hubRows, hubActionsHtml: hubActionsHtml };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }
  if (typeof window !== "undefined") window.vivWorkspacePicker = api;

  // ── browser DOM wiring ──────────────────────────────────────────────────────
  function boot() {
    var trigger = document.getElementById("viv-workspace-picker-trigger");
    if (!trigger) return;

    // Read-only snapshot: there are no other workspaces to switch to, so the
    // dropdown is pointless (and cramped when the rail is collapsed). The trigger
    // instead opens the Source page directly, and its status dot goes grey (not a
    // running local workspace).
    var isSnap = (document.body && document.body.classList.contains("snapshot"))
      || (window.__DASH_CONFIG__ && window.__DASH_CONFIG__.mode === "snapshot");
    function goSource() {
      try { window.location.hash = "#github"; } catch (e) { /* ignore */ }
      if (typeof window._switchPage === "function") window._switchPage("github");
    }
    // Read-only snapshot: the grey status dot on the avatar IS the read-only
    // indicator (there is no top banner). Its tooltip says so on hover.
    var RO_TIP = "Read-only — viewing a published snapshot";
    if (isSnap) {
      var d = trigger.querySelector(".viv-wsp-dot");
      if (d) {
        d.classList.remove("viv-wsp-ready", "viv-wsp-remote");
        d.classList.add("viv-wsp-stopped");
        d.setAttribute("title", RO_TIP);
      }
      var av = trigger.querySelector(".viv-ws-avatar");
      if (av) av.setAttribute("title", RO_TIP);
    }

    var menu = null, searchEl = null, listEl = null, all = [], activeIdx = -1;

    // Hub shell (vivaworkbench.org/app): a workspace-agnostic read-only frontend
    // opened against one workspace via ?data=/?ws=. When the same origin serves a
    // /workspaces.json directory, the snapshot switcher is NOT a dead end — it
    // lists those workspaces and switches between them (navigate to the entry's
    // /app/?data=… URL). Set asynchronously once that file is fetched (below).
    var hubMode = false, hubEntries = [];

    function close() {
      if (!menu) return;
      menu.parentNode && menu.parentNode.removeChild(menu);
      menu = null; activeIdx = -1;
      trigger.setAttribute("aria-expanded", "false");
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("mousedown", onOutside, true);
    }

    // Open a workspace in a NEW tab, or SWITCH the current one. Both paths now
    // go through the workspace's self-describing URL: `/?workspace=<name>`.
    //  - New tab: prefer the workspace's own running-server URL; else spawn via
    //    the ?workspace= session bootstrap (session.js binds it).
    //  - Switch this tab: NAVIGATE to `/?workspace=<name>`, so the workspace is
    //    reflected in the address bar and the link stays valid + shareable after
    //    the switch. The server honors ?workspace= with PRECEDENCE (binds this
    //    session + renders that workspace's name AND content), so this no longer
    //    leaves the header name stale — the reason the old code re-pointed by
    //    path + reloaded (which clobbered the shared cookie, breaking other
    //    tabs' links). A nameless legacy catalog row still falls back to the
    //    path re-point.
    function openWs(ws, newTab) {
      close();
      _wsRecordUsed(ws && ws.path);   // stamp before we navigate/switch away
      // Hub directory row: a ready-made self-describing switch URL (/app/?data=…).
      // Switch this tab (or open a new one) straight to it — no live server, no
      // ?workspace=/path re-point. The base-path shim doesn't touch
      // window.location, but these URLs are already app-relative + correct.
      if (ws && ws.switchUrl) {
        if (newTab) { window.open(ws.switchUrl, "_blank"); return; }
        try { sessionStorage.setItem("viv-switch-splash", "1"); } catch (e) { /* private mode */ }
        window.location.assign(ws.switchUrl);
        return;
      }
      // EVERY navigation below needs this. report.py's _base_path_shim patches
      // fetch / EventSource / XMLHttpRequest, but NOT window.open or
      // window.location — so a root-absolute URL escapes the workbench: under
      // `--base-path /workbench` it hits the ALB root, which serves PTools.
      var BP = window.__BASE_PATH__ || "";
      if (ws && ws.kind === "remote") {
        // Same URL shape branch-source.js's Open button already uses —
        // session.js's ?build= bootstrap materializes it and binds this new
        // tab's session, honoring the base path behind the shared ALB.
        window.open(BP + "/?build=" + encodeURIComponent(ws.simulator_id), "_blank");
        return;
      }
      if (newTab) {
        var url = ws && ws.url ? ws.url
          : (ws && ws.name ? BP + "/?workspace=" + encodeURIComponent(ws.name) : null);
        if (url) window.open(url, "_blank");
        else window.alert("No running server for \"" + ((ws && (ws.label || ws.name)) || "this workspace") +
          "\" to open in a new tab. Start it from that repo, then it'll appear here.");
        return;
      }
      // Item 70 phase 3: flag the branded splash for the next paint
      // (index.html.j2's inline body script reads + clears it) — covers the
      // boot gap a navigation/reload otherwise leaves blank while scripts load.
      if (ws && ws.name) {
        try { sessionStorage.setItem("viv-switch-splash", "1"); } catch (e) { /* private mode */ }
        window.location.assign(BP + "/?workspace=" + encodeURIComponent(ws.name));
      } else if (ws && ws.path) {
        // Legacy fallback: a catalog row with a path but no name. Re-point by
        // path + reload (the old behavior). Prefer giving rows a name.
        fetch("/api/source/switch", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: ws.path }) })
          .then(function (r) {
            if (r.ok) {
              try { sessionStorage.setItem("viv-switch-splash", "1"); } catch (e) { /* private mode */ }
              location.reload();
            } else window.alert("Switch failed.");
          })
          .catch(function () { window.alert("Switch failed (network)."); });
      }
    }

    function rows() { return listEl ? listEl.querySelectorAll(".viv-wsp-row") : []; }
    function setActive(i) {
      var rs = rows(); if (!rs.length) { activeIdx = -1; return; }
      activeIdx = (i + rs.length) % rs.length;
      for (var k = 0; k < rs.length; k++) rs[k].classList.toggle("active", k === activeIdx);
      rs[activeIdx].scrollIntoView({ block: "nearest" });
    }

    var _hiddenDupes = 0;   // worktrees collapsed under their repo (for the footer toggle)
    var _syncFoot = null;   // refreshes the footer toggle + stale-cleanup control
    function render() {
      if (!listEl) return;
      listEl.innerHTML = "";
      var list = _sortWorkspaces(filterWorkspaces(all, searchEl ? searchEl.value : ""));
      // Default to one row per repo (the most relevant worktree); a footer toggle
      // reveals every worktree. Searching always shows all matches.
      _hiddenDupes = 0;
      if (!_showAll() && !(searchEl && searchEl.value.trim())) {
        var c = collapseByRepo(list);
        _hiddenDupes = c.hidden;
        list = c.rows;
      }
      if (typeof _syncFoot === "function") _syncFoot();
      if (!list.length) {
        var e = document.createElement("li");
        e.className = "viv-wsp-empty";
        e.textContent = all.length ? "No workspaces match" : "No workspaces available";
        listEl.appendChild(e);
        return;
      }
      list.forEach(function (ws) {
        var isCur = ws.status === "current";
        var m = statusMeta(ws.status);
        var li = document.createElement("li");
        li.className = "viv-wsp-row" + (isCur ? " is-current" : "");
        li.setAttribute("role", "option");
        li.tabIndex = -1;

        var dot = document.createElement("span");
        dot.className = "viv-wsp-dot viv-wsp-" + m.cls;
        dot.textContent = m.dot;
        dot.title = m.label;
        li.appendChild(dot);

        var name = document.createElement("span");
        name.className = "viv-wsp-name";
        name.textContent = ws.label || ws.name || ws.path || "(unnamed)";
        li.appendChild(name);

        var isRemote = ws.kind === "remote";
        if (isCur) {
          var tail = document.createElement("span");
          tail.className = "viv-wsp-tail";
          tail.textContent = "current";
          li.appendChild(tail);
        } else {
          // Local workspaces get two actions (Switch this tab / Open in a new
          // tab); remote builds are session-per-tab only (branch-source.js
          // established this: window.open('/?build=<id>') spawns a fresh
          // per-tab session — there is no in-place "switch this tab" for a
          // remote build), so they get Open ↗ only.
          var acts = document.createElement("span");
          acts.className = "viv-wsp-actions";
          if (!isRemote) {
            var switchBtn = document.createElement("button");
            switchBtn.type = "button"; switchBtn.className = "viv-wsp-act";
            switchBtn.textContent = "Switch";
            switchBtn.title = "Switch this tab to " + (ws.label || ws.name || "this workspace");
            switchBtn.addEventListener("click", function (e) { e.stopPropagation(); openWs(ws, false); });
            acts.appendChild(switchBtn);
          }
          if (ws.name || isRemote) {   // a new tab needs a bindable ?workspace=/?build=
            var openBtn = document.createElement("button");
            openBtn.type = "button"; openBtn.className = "viv-wsp-act viv-wsp-act-open";
            openBtn.textContent = "Open ↗";
            openBtn.title = "Open " + (ws.label || ws.name) + " in a new tab";
            openBtn.addEventListener("click", function (e) { e.stopPropagation(); openWs(ws, true); });
            acts.appendChild(openBtn);
          }
          li.appendChild(acts);
          // Clicking the row defaults to Open (remote) or Switch (local).
          li.addEventListener("click", function () { openWs(ws, isRemote); });
          li.addEventListener("mouseenter", function () {
            var rs = rows(); for (var k = 0; k < rs.length; k++) if (rs[k] === li) setActive(k);
          });
        }
        // Pin toggle (far right) — pinned workspaces float to the top. Keyed on
        // the local catalog path; hub directory rows have none, so skip it there.
        if (ws.kind !== "hub") {
          var pinned = _wsPinned(ws.path);
          var pin = document.createElement("button");
          pin.type = "button";
          pin.className = "viv-wsp-pin" + (pinned ? " pinned" : "");
          pin.textContent = "📌";
          pin.title = pinned ? "Unpin" : "Pin to top";
          pin.setAttribute("aria-pressed", pinned ? "true" : "false");
          pin.addEventListener("click", function (e) {
            e.stopPropagation(); _wsTogglePin(ws.path); render();
          });
          li.appendChild(pin);
        }
        // Remove (Forget) — drop an unwanted/stale local workspace from the
        // global catalog (~/.pbg/workspaces.json), so the dropdown itself lets you
        // prune it. Not for the current workspace or remote builds (those
        // are not catalog entries). Uses the existing /api/workspaces/forget.
        if (!isCur && !isRemote && ws.path) {
          var forget = document.createElement("button");
          forget.type = "button";
          forget.className = "viv-wsp-forget";
          forget.textContent = "✕";
          forget.title = "Remove from this list (forget " + (ws.label || ws.name || "workspace") + ")";
          forget.setAttribute("aria-label", "Remove " + (ws.label || ws.name || "workspace"));
          forget.style.cssText = "background:none;border:0;cursor:pointer;opacity:0.35;font-size:12px;padding:0 4px";
          forget.addEventListener("mouseenter", function () { this.style.opacity = "0.9"; });
          forget.addEventListener("mouseleave", function () { this.style.opacity = "0.35"; });
          forget.addEventListener("click", function (e) {
            e.stopPropagation();
            forget.disabled = true;
            fetch("/api/workspaces/forget", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ path: ws.path }),
            }).then(function (r) { return r.ok; }).then(function (ok) {
              if (ok) { all = all.filter(function (w) { return w.path !== ws.path; }); render(); }
              else { forget.disabled = false; }
            }).catch(function () { forget.disabled = false; });
          });
          li.appendChild(forget);
        }
        listEl.appendChild(li);
      });
      activeIdx = -1;
    }

    function onKey(e) {
      if (e.key === "Escape") { e.preventDefault(); close(); trigger.focus(); return; }
      if (e.key === "ArrowDown") { e.preventDefault(); setActive(activeIdx + 1); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setActive(activeIdx - 1); return; }
      if (e.key === "Enter") {
        var rs = rows();
        if (activeIdx >= 0 && rs[activeIdx]) { e.preventDefault(); rs[activeIdx].click(); }
      }
    }
    function onOutside(e) { if (menu && !menu.contains(e.target) && !trigger.contains(e.target)) close(); }

    function open() {
      if (menu) { close(); return; }
      menu = document.createElement("div");
      menu.className = "viv-wsp-menu";
      menu.setAttribute("role", "listbox");

      var head = document.createElement("div");
      head.className = "viv-wsp-head";
      // Link to the vivaworkbench.org directory of all workspaces, at the top of the menu.
      var homeLink = document.createElement("a");
      homeLink.className = "viv-wsp-home";
      homeLink.href = "https://vivaworkbench.org";
      homeLink.target = "_top";
      homeLink.rel = "noopener";
      homeLink.title = "Vivarium Workbench — all workspaces";
      homeLink.innerHTML = '<span class="viv-wsp-home-arrow" aria-hidden="true">↗</span> vivaworkbench.org';
      head.appendChild(homeLink);
      // Ecosystem actions under the hub link: run this workspace locally / publish your own.
      var acts = document.createElement("div");
      acts.className = "viv-wsp-actions";
      acts.innerHTML = hubActionsHtml();
      head.appendChild(acts);
      searchEl = document.createElement("input");
      searchEl.type = "text";
      searchEl.className = "viv-wsp-search";
      searchEl.placeholder = "Search workspaces…";
      searchEl.setAttribute("aria-label", "Search workspaces");
      searchEl.addEventListener("input", render);
      head.appendChild(searchEl);
      menu.appendChild(head);

      listEl = document.createElement("ul");
      listEl.className = "viv-wsp-list";
      menu.appendChild(listEl);

      var foot = document.createElement("div");
      foot.className = "viv-wsp-foot";
      foot.innerHTML =
        '<span class="viv-wsp-legend">' +
          '<b class="viv-wsp-ready" title="running or current">●</b> ready ' +
          '<b class="viv-wsp-stopped" title="not running (no server) — click Switch/Open to start">○</b> stopped ' +
          '<b class="viv-wsp-stale" title="a crashed/killed server left a dead record — safe to clean up">⚠</b> stale' +
        '</span>' +
        '<span class="viv-wsp-foot-actions">' +
          '<button type="button" class="viv-wsp-cleanstale" hidden></button>' +
          '<button type="button" class="viv-wsp-showall"></button>' +
        '</span>';
      menu.appendChild(foot);

      var showAllBtn = foot.querySelector(".viv-wsp-showall");
      showAllBtn.addEventListener("click", function () { _setShowAll(!_showAll()); render(); });
      var cleanBtn = foot.querySelector(".viv-wsp-cleanstale");
      cleanBtn.addEventListener("click", function () {
        var stale = all.filter(function (w) { return w.status === "stale" && w.path; });
        if (!stale.length) return;
        cleanBtn.disabled = true; cleanBtn.textContent = "Cleaning…";
        Promise.all(stale.map(function (w) {
          return fetch("/api/workspaces/cleanup-stale", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: w.path }),
          }).then(function (r) {
            // Dead record removed → the workspace is now just "stopped".
            if (r.ok) w.status = "stopped";
            return r.ok;
          }).catch(function () { return false; });
        })).then(function () { render(); });
      });
      // Keep the footer controls in sync with the current render (hidden count + stale count).
      _syncFoot = function () {
        var staleN = all.filter(function (w) { return w.status === "stale"; }).length;
        if (_showAll()) {
          showAllBtn.textContent = "Show one per repo";
          showAllBtn.title = "Collapse to the most relevant worktree per repository";
        } else {
          showAllBtn.textContent = _hiddenDupes ? ("Show all worktrees (+" + _hiddenDupes + ")") : "Showing one per repo";
          showAllBtn.disabled = !_hiddenDupes;
          showAllBtn.title = "Reveal every worktree/branch (not just one per repository)";
        }
        showAllBtn.disabled = _showAll() ? false : !_hiddenDupes;
        cleanBtn.hidden = staleN === 0;
        cleanBtn.textContent = "Clean up stale (" + staleN + ")";
        cleanBtn.disabled = false;
        cleanBtn.title = "Remove " + staleN + " dead server record(s) (⚠ stale)";
      };

      // Mount on <body> and position at the trigger (fixed) so the rail's
      // overflow-x:hidden can't clip/squish it — the menu can be wider than the
      // sidebar.
      document.body.appendChild(menu);
      var r = trigger.getBoundingClientRect();
      menu.style.top = Math.round(r.bottom + 4) + "px";
      menu.style.left = Math.round(r.left) + "px";
      trigger.setAttribute("aria-expanded", "true");
      document.addEventListener("keydown", onKey, true);
      document.addEventListener("mousedown", onOutside, true);

      var loading = document.createElement("li");
      loading.className = "viv-wsp-empty";
      loading.textContent = "Loading…";
      listEl.appendChild(loading);
      searchEl.focus();

      // Hub shell: the list is the directory (already fetched), not a live
      // /api/workspaces call (there is no server to answer it in a snapshot).
      if (hubMode) { all = hubEntries; render(); return; }

      // Local catalog workspaces + remote builds, fetched in parallel and
      // merged into one list — previously remote builds were reachable only
      // through the separate Source panel, which a user switching workspaces
      // had no reason to know existed. No builds request without `builds`.
      // The local rows paint as soon as they arrive; the remote rows join them.
      function localOf(wsData) { return (wsData && wsData.workspaces) || wsData || []; }
      loadSources(function (u) { return fetch(u); }, window.BackendFeatures, function (wsData) {
        all = localOf(wsData);
        render();
      }).then(function (results) {
        var wsData = results[0], buildsData = results[1];
        var local = localOf(wsData);
        var remote = normalizeRemoteBuilds(buildsData && buildsData.builds);
        all = local.concat(remote);
        var cur = local.filter(function (w) { return w.status === "current"; })[0];
        if (cur) _wsRecordUsed(cur.path);   // seed "last used" for the active one
        render();
      });
    }

    // Registered before the open handler so it can pre-empt it: in a STANDALONE
    // published bundle (no directory, hubMode=false) a click on the avatar goes
    // home. In the hub shell (hubMode=true, set once /workspaces.json loads) the
    // avatar falls through to the open handler and shows the directory dropdown.
    trigger.addEventListener("click", function (e) {
      var onAvatar = !!(e.target && e.target.closest && e.target.closest(".viv-ws-avatar"));
      var home = avatarHomeUrl(isSnap, onAvatar, hubMode);
      if (!home) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      window.location.assign(home);
    });
    trigger.addEventListener("click", function (e) {
      e.preventDefault();
      // Read-only standalone bundle → Source page (nothing to switch to). The
      // hub shell IS a snapshot but has a directory to switch across, so it opens
      // the menu like the live switcher does.
      if (isSnap && !hubMode) { goSource(); return; }
      open();
    });
    // The trigger is a role="button" div (so the Source <button> can nest inside
    // it); wire keyboard activation like a real button.
    trigger.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); trigger.click(); }
    });
    trigger.setAttribute("aria-haspopup", isSnap ? "false" : "listbox");
    trigger.setAttribute("aria-expanded", "false");
    if (isSnap) trigger.title = "Open Source — repository, branch, commit";
    // The chip is switch-only; the Branch/Source page is reached from the rail's
    // Branch tab (the dedicated ↗ Source button was removed). goSource() still
    // backs the standalone-snapshot fallback above (isSnap && !hubMode).

    // ── Hub shell: directory-driven switcher + per-workspace branding ──────────
    // Only in snapshot mode, and only when the SAME origin serves a
    // /workspaces.json directory (the hub). A standalone published bundle has no
    // such file → the fetch 404s and we stay in the plain "Source page" mode.
    if (isSnap) initHub();

    function initHub() {
      // Which workspace is this shell currently showing? Read it from the data origin
      // (__DASH_CONFIG__.basePath — set once at boot, so it survives the pretty-URL
      // rewrite that strips ?ws=/?data= from the bar), falling back to the raw search.
      // basePath is `https://<slug>.vivaworkbench.org` for both entry forms, so its
      // subdomain label is the slug; an external ?data= bundle keeps its own origin.
      function trimUrl(u) { return String(u || "").replace(/\/+$/, ""); }
      function slugFromBase(b) {
        var m = /^https?:\/\/([^.\/]+)\.vivaworkbench\.org(?:[\/:?#]|$)/i.exec(trimUrl(b));
        return m ? m[1] : "";
      }
      var sp;
      try { sp = new URLSearchParams(window.location.search || ""); } catch (e) { sp = null; }
      var cfgBase = trimUrl((window.__DASH_CONFIG__ && window.__DASH_CONFIG__.basePath) || "");
      var curData = (sp ? trimUrl(sp.get("data")) : "") || cfgBase;
      var curWs = (sp ? String(sp.get("ws") || "") : "") || slugFromBase(cfgBase);

      // Monogram fill for the rail avatar — same initials + name-derived hue as
      // the template's initAvatars(), so a re-branded chip matches a rendered one.
      function paintMono(avatarSpan, name) {
        var mono = avatarSpan.querySelector(".viv-ws-mono");
        if (!mono) return;
        var n = String(name || "").trim();
        var toks = n.split(/[-_ /.]+/).filter(Boolean);
        var initials = ((toks[0] || n).charAt(0) + ((toks[1] || "").charAt(0))).toUpperCase();
        mono.textContent = initials || n.charAt(0).toUpperCase() || "?";
        var h = 0;
        for (var i = 0; i < n.length; i++) h = (h * 31 + n.charCodeAt(i)) >>> 0;
        mono.style.background = "hsl(" + (h % 360) + ", 50%, 52%)";
      }

      // Re-brand the rail trigger for the opened workspace: name text, title,
      // flyout, and avatar (real image if the workspace has one, else monogram).
      function applyIdentity(name, avatar) {
        if (!name) return;
        try { window._workspaceName = name; } catch (e) { /* ignore */ }
        trigger.title = name + " — click to switch workspace";
        var strongs = trigger.querySelectorAll(".viv-wsp-trigger-names strong, .viv-ws-flyout strong");
        strongs.forEach(function (s) { s.textContent = name; });
        var avatarSpan = trigger.querySelector(".viv-ws-avatar");
        if (!avatarSpan) return;
        avatarSpan.setAttribute("data-ws-name", name);
        var img = avatarSpan.querySelector(".viv-ws-avatar-img");
        if (avatar) {
          avatarSpan.classList.remove("viv-ws-avatar-mono");
          if (!img) {
            img = document.createElement("img");
            img.className = "viv-ws-avatar-img"; img.alt = ""; img.loading = "lazy";
            img.onerror = function () { this.remove(); avatarSpan.classList.add("viv-ws-avatar-mono"); paintMono(avatarSpan, name); };
            avatarSpan.insertBefore(img, avatarSpan.firstChild);
          }
          img.src = avatar;
        } else {
          if (img) img.remove();
          avatarSpan.classList.add("viv-ws-avatar-mono");
          paintMono(avatarSpan, name);
        }
      }

      function applyDirectory(data, toSub) {
        var list = data && (data.workspaces || (Array.isArray(data) ? data : null));
        if (!list || !list.length) return false;
        hubEntries = hubRows(list, curData, curWs, toSub);
        var cur = hubEntries.filter(function (r) { return r.status === "current"; })[0] || null;
        hubMode = true;
        trigger.setAttribute("aria-haspopup", "listbox");
        trigger.style.cursor = "pointer";
        // Keep the grey dot: the hub shell is read-only, and the dot is the
        // read-only indicator (tooltip set above). It does NOT go green here.

        if (cur) applyIdentity(cur.label, cur.avatar);

        // Enrich the current workspace's avatar/name from its OWN bundle
        // (api/workspace.json now carries avatar+name) — "use the ones they
        // have" — preferring the directory's pretty name but the bundle's real
        // avatar. Best-effort; the monogram already stands if this fails.
        var bp = (window.__DASH_CONFIG__ && window.__DASH_CONFIG__.basePath) || "";
        if (cur && bp) {
          fetch(trimUrl(bp) + "/api/workspace.json", { credentials: "omit" })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (ws) {
              if (!ws) return;
              applyIdentity(cur.label || ws.name, ws.avatar || cur.avatar || "");
            })
            .catch(function () { /* keep directory identity */ });
        }
        return true;
      }
      function loadDir(url, toSub) {
        return fetch(url, { credentials: "omit" })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (data) { return applyDirectory(data, toSub); })
          .catch(function () { return false; });
      }

      // The apex hub shell (vivaworkbench.org/app) serves /workspaces.json
      // same-origin, so a root-relative fetch reaches it and switches via
      // /app/?data=. A published WORKSPACE bundle on its own
      // <slug>.vivaworkbench.org subdomain has NO such file (and no /app shell),
      // so fall back to the apex directory (CORS-enabled) and switch straight to
      // each workspace's own subdomain — otherwise the avatar dropdown (with the
      // link back to vivaworkbench.org and the workspace switcher) never appears
      // and the trigger is a dead end.
      loadDir("/workspaces.json", false).then(function (ok) {
        if (ok) return;
        var h = String((window.location && window.location.hostname) || "");
        var onVivaSubdomain = /\.vivaworkbench\.org$/i.test(h)
          && !/^(www\.)?vivaworkbench\.org$/i.test(h);
        if (onVivaSubdomain) loadDir("https://vivaworkbench.org/workspaces.json", true);
      });
    }
  }

  if (document.readyState !== "loading") boot();
  else document.addEventListener("DOMContentLoaded", boot);
})();
