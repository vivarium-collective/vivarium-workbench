// branch-source.js — the Branch-tab Source panel. Organizes the dashboard's
// source as local/remote · repo · branch · commit, and re-points the active
// source in-process. Replaces the rail dropdown (source-switch.js).
(function () {
  "use strict";

  var state = { scope: "local", repo: null, branch: null, entries: [], current: null, health: null, newBranch: "", showAllBuilds: false };
  var BUILD_LIST_LIMIT = 12;   // collapse a long remote build history to the recent N
  var NEW_BRANCH_SENTINEL = "__new_branch__";
  var pollTimer = null;

  // Remote builds are the `builds` feature (docs/backend-adapters.md §2.1, step
  // P3 F3): the Cloud scope, the remote-health row, the build rows/actions and
  // the /api/source/builds request all need it, and so does VivEnv's Cloud scope
  // (the loom and the composite cards route by it). "Off" only when the declared
  // features are KNOWN and lack `builds`; unknown (no answer yet, a failed fetch,
  // no BackendFeatures on the page) behaves as before this step, and the server
  // refuses what it cannot do.
  var FEATURES_WAIT_MS = 1500;   // longest the first paint waits for the features
  function _features() {
    var F = window.BackendFeatures;
    return (F && typeof F.ready === "function" && typeof F.known === "function") ? F : null;
  }
  function _buildsOff() {
    var F = _features();
    return !!(F && F.known() && !F.has("builds"));
  }
  // Resolves once the features are settled (known or unknown); never rejects.
  function _featuresSettled() {
    var F = _features();
    if (!F) return Promise.resolve();
    return Promise.resolve().then(function () { return F.ready(); }).then(function () {}, function () {});
  }
  // A Cloud scope held from before the features were known (the active source
  // was a materialized build, or a card flipped the scope) reads Local once they
  // are known without `builds`. Returns whether it changed.
  function _dropCloudScope() {
    if (state.scope !== "remote" || !_buildsOff()) return false;
    state.scope = "local";
    state.repo = null; state.branch = null; state.newBranch = ""; state.showAllBuilds = false;
    state.entries = []; state.error = null; state.health = null;
    return true;
  }
  // The help text's build-only items (index.html.j2, data-feature="builds").
  function _hideBuildHelp() {
    if (!_buildsOff() || typeof document.querySelectorAll !== "function") return;
    try {
      document.querySelectorAll('[data-feature="builds"]').forEach(function (el) { el.style.display = "none"; });
    } catch (e) { /* no DOM */ }
  }

  // Snapshot (published static bundle / hub shell): no live backend. The Source
  // panel shows only THIS published workspace — its provenance (repo · branch ·
  // commit · env, with GitHub links) and the "Run on your computer" sync command.
  // The cross-workspace navigator was removed; the top-left workspace switcher
  // already lists every published workspace.
  var SNAP = (window.__DASH_CONFIG__ || {}).mode === "snapshot";

  function _el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  // A descriptive action row: plain name + one-line "what it does" + the button
  // on the right. Replaces the bare button grid so every action explains itself.
  function _actRow(name, desc, btn) {
    var row = _el("div", "viv-act");
    var text = _el("div", "viv-act-text");
    text.appendChild(_el("div", "viv-act-name", name));
    if (desc) text.appendChild(_el("div", "viv-act-desc", desc));
    row.appendChild(text);
    if (btn) {
      if (btn.classList && btn.classList.add) btn.classList.add("viv-act-go");
      else btn.className = (btn.className || "") + " viv-act-go";
      row.appendChild(btn);
    }
    return row;
  }

  // Turn a publish failure into a next step, not a dead end. The API returns a
  // stable `code` (dirty / no_auth / detached / no_remote / no_git / …); map each
  // to what to do, and for the common "dirty tree" case offer to commit right now.
  function _publishGuide(code, message) {
    if (code === "dirty") {
      var go = window.confirm(
        "Publishing builds a clean, read-only copy of this branch, so it needs your "
        + "changes committed first — and you have uncommitted changes.\n\n"
        + "Commit & push them now? Then click “Publish to web” again.\n\n"
        + "OK = commit & push now   ·   Cancel = leave them (commit or stash yourself)");
      if (go && typeof window._commitAndPush === "function") window._commitAndPush();
      return;
    }
    if (code === "no_auth") {
      window.alert("Publishing pushes to GitHub, but you’re not signed in for push.\n\n"
        + "Open “Manage sign-in” in the GitHub section below, add a token, then publish again.");
      return;
    }
    if (code === "detached") {
      window.alert("This checkout isn’t on a branch (detached HEAD).\n\n"
        + "Check out a branch, then publish.");
      return;
    }
    if (code === "no_remote") {
      window.alert("This repo has no GitHub “origin” remote to publish to.\n\n"
        + "Add one (git remote add origin …), then publish.");
      return;
    }
    if (code === "no_git") {
      window.alert("This workspace isn’t a git repository, so there’s nothing to publish.");
      return;
    }
    // build_failed / push_failed / bad_branch / unknown → show the detail.
    window.alert("Publish failed: " + (message || "error"));
  }

  function _short(c) { return (c || "").slice(0, 10); }
  function _dateSuffix(iso) { return iso ? " · " + String(iso).slice(0, 10) : ""; }
  // A human label for a build/workspace row: short sha + date (remote) or label (local).
  function _entryText(m) {
    if (m.simulator_id != null) {
      return m.repo + " @ " + _short(m.commit) + _dateSuffix(m.created_at)
        + " (build #" + m.simulator_id + ")" + (m.branch ? "  [" + m.branch + "]" : "");
    }
    return m.label;
  }

  // A small, subtle per-row action button (matches the health-row's inline
  // styling convention in this file). `variant === "primary"` tints Switch here.
  function _rowBtn(text, title, variant) {
    var b = _el("button", "viv-bs-rowbtn", text);
    if (title) b.title = title;
    var primary = variant === "primary";
    b.style.cssText = "font-size:11px; line-height:1.4; padding:2px 8px; border-radius:5px; "
      + "cursor:pointer; white-space:nowrap; "
      + (primary
        ? "border:1px solid #b7c6ea; background:#eef3fd; color:#2f57b5;"
        : "border:1px solid #d5dbe4; background:#fff; color:#3a4657;");
    return b;
  }
  function _rowTag(text) {
    var t = _el("span", "viv-bs-rowtag", text);
    t.style.cssText = "font-size:11px; color:#41a06a; white-space:nowrap; padding:0 2px";
    return t;
  }

  async function _switchLocal(path) {
    var r = await fetch("/api/source/switch", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: path }),
    });
    _afterSwitch(r);
  }

  // Session-per-tab (pinned-for-life): a tab is one source for its life, so a
  // selection OPENS A NEW TAB bound to it rather than re-pointing this one.
  //   local workspace → /?workspace=<catalog-name>   (session.js binds by name)
  //   remote build     → /?build=<simulator_id>        (…→ switch-build, materialize)
  // session.js's bootstrap force-mints a fresh per-tab session in the new tab and
  // performs the bind; session-status.js shows the ⏳ favicon while a build
  // materializes. A local entry with no catalog name falls back to the in-place
  // switch (can't spawn by name).
  function _openEntry(entry) {
    if (!entry) return;
    // Honor the deployment base path (e.g. "/workbench" behind the ALB). The
    // global fetch/XHR shim prefixes /api/… itself, but does NOT patch
    // window.open, and "/?workspace=" wouldn't match its prefix list anyway — so
    // build the spawn URL with __BASE_PATH__ here. Empty in local/root hosting.
    var BP = window.__BASE_PATH__ || "";
    if (entry.simulator_id != null) {
      window.open(BP + "/?build=" + encodeURIComponent(entry.simulator_id), "_blank");
    } else if (entry.name) {
      window.open(BP + "/?workspace=" + encodeURIComponent(entry.name), "_blank");
    } else if (entry.path) {
      _switchLocal(entry.path);   // name-less catalog entry → in-place fallback
    }
  }

  async function _switchRemote(simulatorId, btn) {
    if (btn) { btn.disabled = true; btn.textContent = "Loading…"; }
    // First materialization downloads the build's workspace (~hundreds of MB, up
    // to a few minutes); cached builds switch instantly. A ticking counter + Cancel
    // + a client-side timeout matching the server's 600s download cap mean a long
    // download reads as progress, never a dead spinner (hardening for external users).
    var controller = new AbortController();
    var t0 = Date.now();
    function _elapsed() { return Math.round((Date.now() - t0) / 1000); }
    function _msg() {
      return "Loading build " + simulatorId + " — downloading its workspace (" + _elapsed()
        + "s; a big workspace can take a few minutes; cached builds are instant)…";
    }
    // Tick the BUTTON text too (not just the banner) so a slow download reads as
    // live progress with a running clock, never a frozen "Loading…" spinner.
    function _tick() {
      _setBusy(_msg(), function () { controller.abort(); });
      if (btn) btn.textContent = "Loading… " + _elapsed() + "s (Cancel below)";
    }
    _tick();
    var ticker = setInterval(_tick, 1000);
    var deadline = setTimeout(function () { controller.abort(); }, 610000);  // 600s server cap + buffer
    function _cleanup() { clearInterval(ticker); clearTimeout(deadline); }
    try {
      var r = await fetch("/api/source/switch-build", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ simulator_id: Number(simulatorId) }),
        signal: controller.signal,
      });
    } catch (e) {
      _cleanup(); _setBusy(""); if (btn) { btn.disabled = false; btn.textContent = "Use this environment"; }
      alert(e && e.name === "AbortError"
        ? "Switch cancelled or timed out — the workspace download took too long. The remote endpoint may be slow or unreachable."
        : "Switch failed: network error");
      return;
    }
    _cleanup();
    if (btn) { btn.disabled = false; btn.textContent = "Use this environment"; }
    if (!r.ok) _setBusy("");
    _afterSwitch(r);
  }

  function _setBusy(msg, onCancel) {
    var el = document.getElementById("viv-bs-busy");
    if (!el) {
      var host = document.getElementById("viv-branch-source");
      if (!host) return;
      el = _el("div", "viv-bs-busy"); el.id = "viv-bs-busy";
      host.appendChild(el);
    }
    el.innerHTML = "";
    if (msg) {
      el.appendChild(_el("span", "viv-bs-busy-msg", msg));
      if (typeof onCancel === "function") {
        var c = _el("button", "viv-bs-cancel", "Cancel");
        c.style.cssText = "margin-left:10px";
        c.addEventListener("click", onCancel);
        el.appendChild(c);
      }
    }
    el.style.display = msg ? "block" : "none";
  }

  async function _afterSwitch(r) {
    if (r.ok) {
      try { sessionStorage.setItem("viv-source-switched", "1"); } catch (e) {}
      window.location.reload();
    } else {
      var d = await r.json().catch(function () { return {}; });
      alert("Switch failed: " + (d.error || r.status));
    }
  }

  async function _forget(path, row) {
    var r = await fetch("/api/workspaces/forget", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: path }),
    });
    if (r.ok) { row.remove(); }
    else { var d = await r.json().catch(function () { return {}; }); alert("Couldn't forget: " + (d.error || r.status)); }
  }

  async function _loadEntries() {
    state.error = null;  // start each load clean so a stale remote error never lingers
    if (state.scope === "local") {
      // Reuse the workspaces payload refresh() already fetched (it's slow); only
      // fetch again if we don't have it (e.g. a scope-toggle re-load).
      var d = state._wsData;
      if (!d) {
        var r = await fetch("/api/workspaces").catch(function () { return null; });
        d = (r && r.ok) ? await r.json() : { workspaces: [] };
      }
      state._wsData = null;  // consume it, so an explicit reload refetches
      state.entries = (d.workspaces || []).map(function (w) {
        return { repo: w.repo || w.name, branch: w.branch || "", commit: w.commit || "",
                 label: w.label || w.name, path: w.path, name: w.name,
                 current: w.status === "current" };
      });
    } else {
      // Health probe for the panel indicator — best-effort, independent of the
      // builds list (so the dot shows red-unreachable even when builds is empty).
      var rh = await fetch("/api/source/remote-health").catch(function () { return null; });
      state.health = (rh && rh.ok) ? await rh.json().catch(function () { return null; }) : null;
      var rb = await fetch("/api/source/builds").catch(function () { return null; });
      var db = (rb && rb.ok)
        ? await rb.json().catch(function () { return { error: "bad response" }; })
        : { error: "unreachable" };
      if (db.error) {
        // Transient outage (the remote backend reconnecting): ride it out. Keep
        // the last-known builds on screen instead of blanking the panel —
        // _render shows a quiet "reconnecting" chip, not the raw error.
        state.error = db.error;
      } else {
        state.error = null;
        var curC = state.currentCommit ? _short(state.currentCommit) : "";
        state.entries = (db.builds || []).map(function (b) {
          return { repo: b.repo, repo_url: b.repo_url, branch: b.branch || "", commit: b.commit || "",
                   created_at: b.created_at || "", label: b.label, simulator_id: b.simulator_id,
                   // `current` = THIS build is the tab's active source (a materialized
                   // build). `matchesWorkspace` = a build of the commit the workspace
                   // is on (may be several; shown when not the exact active build).
                   current: b.simulator_id === state.currentSimId,
                   // `cached` = this build's workspace is already in the local
                   // build cache, so Open / Use this environment is instant (no download).
                   cached: !!b.cached,
                   matchesWorkspace: !!curC && _short(b.commit) === curC };
        });
      }
    }
  }

  function _distinct(arr, key) {
    var seen = {}, out = [];
    arr.forEach(function (x) { var v = x[key] || ""; if (!seen[v]) { seen[v] = 1; out.push(v); } });
    return out.sort();
  }

  // Remote backend health indicator row (state.health = {configured, base_url,
  // reachable, version, error} from /api/source/remote-health).
  function _healthRow() {
    var h = state.health;
    var row = _el("div", "viv-bs-row viv-bs-health");
    row.style.cssText = "align-items:center; gap:8px; font-size:12px; margin:2px 0 8px";
    var dot = _el("span", "viv-bs-health-dot");
    dot.style.cssText = "width:8px; height:8px; border-radius:50%; display:inline-block; flex:0 0 auto";
    var color, txt;
    if (!h) {
      color = "#93a1b5"; txt = "checking remote endpoint…";
    } else if (!h.configured && !h.reachable) {
      color = "#5d6b7e"; txt = "No remote backend configured — remote disabled";
    } else if (h.reachable) {
      color = "#41d886";
      txt = (h.base_url || "") + (h.version ? "  ·  backend v" + h.version : "") + "  ·  reachable ✓";
      dot.style.boxShadow = "0 0 6px " + color;
    } else {
      color = "#ff5d6c";
      txt = (h.base_url || "remote backend") + " — unreachable ✗ (is the tunnel up?)";
      if (h.error) row.title = h.error;
    }
    dot.style.background = color;
    var label = _el("span", "viv-bs-health-txt", txt);
    label.style.cssText = "color:#93a1b5; font-family:ui-monospace,SFMono-Regular,Menlo,monospace";
    row.appendChild(dot);
    row.appendChild(label);
    return row;
  }

  function _render() {
    var host = document.getElementById("viv-branch-source");
    if (!host) return;
    host.innerHTML = "";
    // Publish lives in the GitHub "Share" row below (appended there on render),
    // so it survives this host.innerHTML reset — drop any stale copy first.
    var _oldPub = document.getElementById("viv-act-publish");
    if (_oldPub) _oldPub.remove();
    host.appendChild(_el("h3", "viv-bs-title", "Working on"));
    var buildsOff = _buildsOff();
    // Local is self-evident (a checkout on your computer); only Cloud needs a
    // word, and only when builds are enabled. No jargon when there's one option.
    if (!buildsOff) {
      var _sub = _el("div", "viv-bs-subtitle",
        "Local is a checkout on your computer; Cloud is a reusable environment managed by Workbench.");
      _sub.style.cssText = "color:#93a1b5; font-size:12px; margin:-4px 0 12px";
      host.appendChild(_sub);
    }

    // Read-only (remote-server) mode: the switchable sources are the workspaces
    // checked out ON the server — these are the "local" workspace-catalog entries
    // (path-based, switched in-process via /api/source/switch). The "remote"
    // scope (remote repo@commit builds) is a separate capability that needs the
    // remote backend; keep it available but do NOT force it (forcing remote routed
    // the Switch button to the simulator_id path, which on-disk workspaces lack →
    // the button silently did nothing). Labels are clarified for the remote client.
    var RO = !!((window._uiConfig || {}).readonly);

    // Scope toggle — wrap the buttons in a segmented group so they share one grid
    // cell (otherwise each button lands in its own cell and "Remote" wraps).
    // Without `builds` there is only Local: no toggle.
    if (!buildsOff) {
    var scopeRow = _el("div", "viv-bs-row");
    scopeRow.appendChild(_el("label", "viv-bs-key", "Environment"));
    var scopeGroup = _el("div", "viv-bs-scope-group");
    ["local", "remote"].forEach(function (s) {
      var label = RO
        ? (s === "local" ? "Workspaces" : "Remote builds")
        : (s === "local" ? "Local" : "Cloud");
      var b = _el("button", "viv-bs-toggle" + (state.scope === s ? " active" : ""), label);
      b.addEventListener("click", function () { state.scope = s; state.repo = null; state.branch = null; state.newBranch = ""; state.showAllBuilds = false; refresh(); });
      scopeGroup.appendChild(b);
    });
    scopeRow.appendChild(scopeGroup);
    host.appendChild(scopeRow);
    }

    // Remote endpoint health indicator: a 🟢/🔴 dot + the configured base URL,
    // so a user knows whether the remote deployment is even reachable *before* they
    // pick a build (no more silent hangs on an unreachable tunnel).
    if (state.scope === "remote") host.appendChild(_healthRow());

    var repos = _distinct(state.entries, "repo");
    if (state.repo == null || repos.indexOf(state.repo) < 0) {
      // Seed from the entry flagged `current` — it carries the same git-origin
      // `repo` key the dropdown lists. (state.current.repo is the workspace.yaml
      // NAME, which can differ from the git-origin repo; then indexOf misses and
      // the default wrongly falls through to the alphabetically-first repo.)
      var curEntry = state.entries.filter(function (e) { return e.current; })[0];
      var seed = (curEntry && curEntry.repo) || (state.current && state.current.repo);
      state.repo = (seed && repos.indexOf(seed) >= 0) ? seed : (repos[0] || null);
    }

    host.appendChild(_selectRow("Repo", "viv-bs-repo", repos, state.repo, function (v) {
      state.repo = v; state.branch = null; state.newBranch = ""; state.showAllBuilds = false; _render();
    }));

    var inRepo = state.entries.filter(function (e) { return e.repo === state.repo; });
    // Order the branch list for usefulness, not alphabetically (clearer remote
    // selection): `main` first, then most-recently-built branch first (recency =
    // the branch's highest remote build id). Local scope has no build ids, so it
    // falls back to main-first + the alphabetical order _distinct already gives.
    function _branchRecency(br) {
      var t = 0;
      inRepo.forEach(function (e) {
        if (e.branch !== br) return;
        var v = e.simulator_id != null ? Number(e.simulator_id) : 0;
        if (v > t) t = v;
      });
      return t;
    }
    var branches = _distinct(inRepo, "branch").sort(function (a, b) {
      if (a === "main" && b !== "main") return -1;
      if (b === "main" && a !== "main") return 1;
      return _branchRecency(b) - _branchRecency(a);
    });
    // Remote scope: `branches` only ever covers branches with an existing remote
    // build (state.entries is sourced from /api/source/builds) — registering a
    // brand-new branch's build already works server-side (/api/source/build-remote
    // resolves any real branch's live HEAD via the remote backend), the picker just never
    // offered a way to type one (item 67). Append a sentinel option that reveals a
    // free-text branch input instead of forcing a pick from already-built ones.
    var branchOptions = branches.slice();
    if (state.scope === "remote" && state.repo) branchOptions.push(NEW_BRANCH_SENTINEL);
    if (state.branch == null || (branches.indexOf(state.branch) < 0 && state.branch !== NEW_BRANCH_SENTINEL)) {
      // Default to `main` when it exists (clearer remote selection) so the picker
      // opens on the mainline HEAD, not an arbitrary alphabetically-first feature
      // branch; otherwise the most-recent branch (branches[0] after the sort above).
      state.branch = (branches.indexOf("main") >= 0 ? "main" : (branches[0] || null));
    }
    host.appendChild(_selectRow("Branch", "viv-bs-branch", branchOptions, state.branch, function (v) {
      state.branch = v; state.showAllBuilds = false; _render();
    }, function (v) { return v === NEW_BRANCH_SENTINEL ? "+ New branch…" : (v || "—"); }));

    if (state.branch === NEW_BRANCH_SENTINEL) {
      var newBranchRow = _el("div", "viv-bs-row");
      newBranchRow.appendChild(_el("label", "viv-bs-key", ""));
      var nbInput = _el("input", "viv-bs-select"); nbInput.id = "viv-bs-new-branch";
      nbInput.type = "text";
      nbInput.placeholder = "branch name — no build yet, HEAD resolved on Build";
      nbInput.value = state.newBranch || "";
      // Update state only — NOT a full _render(), which would tear down and
      // recreate this input on every keystroke and drop focus/cursor position
      // (same reasoning as the existing search-filter input below).
      nbInput.addEventListener("input", function () {
        state.newBranch = nbInput.value;
        // buildBtn/repoUrlForBuild are declared later in this same _render() call
        // but already assigned by the time a keystroke fires this handler (var
        // hoisting + closure-by-reference) — keep the button's enabled state
        // live as the user types, without a full re-render.
        if (typeof buildBtn !== "undefined" && buildBtn) {
          var eb = nbInput.value.trim();
          buildBtn.disabled = !(repoUrlForBuild && eb);
          buildBtn.title = buildBtn.disabled
            ? "Select a Remote repo and branch (or type a new branch name) to register a build" : "";
        }
      });
      newBranchRow.appendChild(nbInput);
      host.appendChild(newBranchRow);
    }

    var matches = inRepo.filter(function (e) { return e.branch === state.branch; });
    // Commit line (+ a select when a branch has multiple builds)
    var commitRow = _el("div", "viv-bs-row");
    commitRow.appendChild(_el("label", "viv-bs-key", "Commit"));
    if (state.branch === NEW_BRANCH_SENTINEL) {
      commitRow.appendChild(_el("span", "viv-bs-commit", "resolved from branch HEAD on Build"));
      state.selected = {};
    } else if (matches.length <= 1) {
      var c = matches[0] || {};
      commitRow.appendChild(_el("span", "viv-bs-commit", c.commit ? (_short(c.commit) + _dateSuffix(c.created_at)) : "—"));
      if (c.current) commitRow.appendChild(_el("span", "viv-bs-current", "current ✓"));
      state.selected = c;
    } else {
      // Multiple builds for this branch (e.g. many `main` builds as it advanced):
      // list newest-first and default to the current build if loaded, else the
      // newest — so picking `main` means the LATEST main, not the oldest registered.
      var ordered = matches.slice().sort(function (a, b) {
        return (Number(b.simulator_id) || 0) - (Number(a.simulator_id) || 0);
      });
      var sel = _el("select", "viv-bs-commit-select");
      ordered.forEach(function (m, i) {
        var tag = m.current ? " (current)" : (i === 0 ? " (latest)" : "");
        var o = _el("option", null, _short(m.commit) + _dateSuffix(m.created_at) + tag);
        o.value = m.commit; sel.appendChild(o);
      });
      sel.addEventListener("change", function () {
        state.selected = ordered.filter(function (m) { return m.commit === sel.value; })[0];
        try { window.dispatchEvent(new Event('viv:envchange')); } catch (e) { /* older browsers */ }
      });
      var cur = ordered.filter(function (m) { return m.current; })[0] || ordered[0];
      state.selected = cur;
      sel.value = cur.commit;
      commitRow.appendChild(sel);
    }
    host.appendChild(commitRow);

    // The on-disk location of the active local source — the one orienting detail
    // the Repo/Branch/Commit rows don't carry (so the cryptic one-row list below
    // can be hidden when there's nothing else to pick).
    var _selPath = (state.selected && state.selected.path) || (state.current && state.current.path);
    if (_selPath && state.scope !== "remote") {
      var pathRow = _el("div", "viv-bs-row");
      pathRow.appendChild(_el("label", "viv-bs-key", ""));
      pathRow.appendChild(_el("div", "viv-bs-path", _selPath));
      host.appendChild(pathRow);
    }

    // Actions — grouped by intent, each a descriptive row (name + what it does).
    // "Open & run" is the everyday group; "Share" (Commit/PR/Publish) is the row
    // below, in the GitHub card.
    host.appendChild(_el("div", "viv-bs-grouplabel", "Open & run"));
    host.appendChild(_el("div", "viv-bs-grouplead", "Look at this branch, or get it running."));
    var actions = _el("div", "viv-act-list");
    // Switch HERE — re-point THIS tab to the selected source in place. A remote
    // build downloads its workspace the first time (a few minutes; cached builds
    // are instant); a local workspace switches in-process. Distinct from "Open in
    // new tab" (which leaves this tab untouched).
    var remoteScope = state.scope === "remote";

    var switchHereBtn = _el("button", "viv-bs-action", "Switch");
    switchHereBtn.id = "viv-bs-switch-here";
    switchHereBtn.title = remoteScope
      ? "Switch THIS tab to the selected remote build — downloads its ENTIRE workspace (hundreds of "
        + "MB, up to a few minutes) the first time. You do NOT need this to view results; prefer "
        + "“Open in new tab” unless you specifically need this tab to run that build's code."
      : "Switch THIS tab to the selected source (a local workspace switches in place). Use “Open in "
        + "new tab” to keep this tab as it is.";
    switchHereBtn.addEventListener("click", function () {
      var s = state.selected || {};
      if (s.simulator_id != null) _switchRemote(s.simulator_id, switchHereBtn);
      else if (s.path) _switchLocal(s.path);
      else if (s.name) _openEntry(s);   // catalog workspace with no local path → spawn by name (new tab)
      else alert("Nothing to switch to — pick a repo/branch with a build or workspace.");
    });

    var openBtn = _el("button", "viv-bs-action", "Open ↗"); openBtn.id = "viv-bs-open";
    openBtn.title = "Open the selected source in a NEW browser tab, leaving this tab unchanged "
      + "(each tab stays bound to its own source) — instant, and doesn't download anything.";
    openBtn.addEventListener("click", function () {
      var s = state.selected || {};
      // build → /?build=, catalog workspace → /?workspace=, path-only → in-place fallback.
      if (s.path || s.name || s.simulator_id != null) _openEntry(s);
      else alert("Nothing to open — pick a repo/branch with a build or workspace.");
    });

    // For a REMOTE build, "Open in new tab" is instant + non-destructive, while
    // "Switch here" downloads the whole workspace and re-points this tab — so
    // emphasize Open (first, tinted) and de-emphasize Switch. A local workspace
    // switch is cheap, so there Switch here stays first.
    // Row names + "what it does". "Open in a new tab" / "Switch this tab to it"
    // are the plain names users scan; the buttons stay short (Open ↗ / Switch).
    var openRow = _actRow("Open in a new tab",
      "Look at this branch in a new tab. Nothing here changes — the quickest way to just look.", openBtn);
    var switchRow = _actRow("Switch this tab to it", remoteScope
      ? "Re-point the current tab to this cloud build (downloads its workspace the first time)."
      : "Re-point the current tab at this source, in place of what it shows now.", switchHereBtn);
    if (remoteScope) {
      openBtn.style.cssText = "font-weight:600; border-color:#4bb3ae; color:#0d6e6b; background:#ecfdf9";
      switchHereBtn.style.cssText = "opacity:.75";
      actions.appendChild(openRow);
      actions.appendChild(switchRow);
    } else {
      actions.appendChild(switchRow);
      actions.appendChild(openRow);
    }

    // Commit + Push moved to the GitHub card below (that card owns git sync;
    // this card owns "where the tab runs"). See index.html.j2 #viv-git-actions.

    var buildBtn = _el("button", "viv-bs-action", "Build on cloud"); buildBtn.id = "viv-bs-build";
    // repo_url comes from the REPO (any entry for it carries the same repo_url),
    // not from state.selected specifically — that field only exists for branches
    // that already have a build, which is exactly the gap item 67 fixes: this
    // button IS the "register a new branch's build" action, so it must not
    // require the branch to already have a build to become enabled.
    var repoUrlForBuild = (inRepo[0] || {}).repo_url || "";
    var effectiveBranch = state.branch === NEW_BRANCH_SENTINEL ? (state.newBranch || "").trim() : state.branch;
    buildBtn.disabled = !(state.scope === "remote" && repoUrlForBuild && effectiveBranch);
    buildBtn.title = buildBtn.disabled
      ? "Pick a Cloud repo and branch (or type a new branch name) to build it on the cloud"
      : "Build this repo@branch’s current HEAD on the cloud so it can be run remotely — for a "
        + "commit that isn’t in the list above yet. Resolves the live HEAD in the cloud; no "
        + "local checkout or push needed.";
    buildBtn.addEventListener("click", function () {
      var repo = repoUrlForBuild, branch = effectiveBranch;
      if (!repo || !branch) { alert("Pick a repo and branch first"); return; }
      buildBtn.disabled = true; buildBtn.textContent = "Registering…";
      fetch("/api/source/build-remote", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo: repo, branch: branch }),
      }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
        .then(function (res) {
          buildBtn.disabled = false; buildBtn.textContent = "Build on cloud";
          if (res.ok) {
            alert("Building on cloud: build #" + res.d.simulator_id + " @ " + (res.d.commit || "").slice(0, 7)
              + " — it’ll show as ☁ cloud in the list.");
            state.branch = res.d.branch || branch; state.newBranch = ""; state.scope = "remote"; refresh();
          }
          else alert("Build failed: " + (res.d.error || "error"));
        })
        .catch(function () {
          buildBtn.disabled = false; buildBtn.textContent = "Build on cloud";
          alert("Build failed: network error");
        });
    });
    // "Build on cloud" only makes sense in Cloud scope (in Local it's disabled
    // noise). Hidden here keeps the common Local view to just Open & Run.
    if (!buildsOff && remoteScope) actions.appendChild(_actRow("Register a cloud build",
      "Build this branch's current HEAD on the cloud so it can run remotely.", buildBtn));

    var syncBtn = _el("button", "viv-bs-action", "Copy command"); syncBtn.id = "viv-bs-sync";
    syncBtn.title = "Get a copy of this exact source on YOUR machine: pops a "
      + "‘vivarium-workbench sync <url>’ command that materializes this repo@commit workspace "
      + "(pinned by its uv.lock) locally. Copy-and-run it in a terminal — it does not change this tab.";
    syncBtn.addEventListener("click", function () {
      fetch("/api/source/manifest").then(function (r) { return r.json(); }).then(function (m) {
        var base = window.location.origin;
        var cmd = "vivarium-workbench sync " + base;
        var note = "Reproduce " + (m.repo || "") + " @ " + String(m.commit || "").slice(0, 7) +
                   "\n  " + cmd + "\n(verifies uv.lock " + (m.lockfile || "—") + ")";
        window.prompt("Run this locally to sync + reproduce:", cmd);
        console.log(note);
      }).catch(function () { alert("Could not fetch manifest"); });
    });
    actions.appendChild(_actRow("Run on your computer",
      "Copy a terminal command that recreates this exact source on your own machine.", syncBtn));

    // Publish THIS branch to vivaworkbench.org. Local only (the published
    // snapshot has no backend to push from). Builds the read-only bundle and
    // pushes it to the repo's gh-pages under workbench/branch/<slug>/, then hands
    // back the hub URL. Guards (clean tree, signed in, branch checked out) are
    // enforced server-side and surfaced as the error message.
    if (state.scope === "local" && !SNAP) {
      var pubBtn = _el("button", "viv-bs-action", "Publish to web ↗");
      pubBtn.id = "viv-bs-publish-branch";
      pubBtn.title = "Build this branch’s read-only workbench and publish it to "
        + "vivaworkbench.org (pushed to this repo’s gh-pages). Needs a clean working "
        + "tree, a GitHub sign-in (below), and a branch checked out.";
      pubBtn.addEventListener("click", function () {
        pubBtn.disabled = true; pubBtn.textContent = "Publishing…";
        _setBusy("Building + publishing this branch to vivaworkbench.org…");
        fetch("/api/source/publish-branch", {
          method: "POST", headers: { "Content-Type": "application/json" },
        }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
          .then(function (res) {
            _setBusy(""); pubBtn.disabled = false; pubBtn.textContent = "Publish branch to web";
            if (res.ok && res.d && res.d.url) {
              window.prompt("Published " + (res.d.branch || "this branch")
                + " → open or copy this link:", res.d.url);
            } else {
              _publishGuide((res.d && res.d.code) || "", (res.d && res.d.error) || "");
            }
          })
          .catch(function () {
            _setBusy(""); pubBtn.disabled = false; pubBtn.textContent = "Publish branch to web";
            alert("Publish failed: network error");
          });
      });
      // Share action: sit next to Commit & Push / Open PR in the GitHub row
      // below (as a descriptive row), so everything that pushes work outward is
      // in one place. Falls back to the local actions group if that row's absent.
      var _pubRow = _actRow("Publish a shareable site",
        "Build a read-only copy of this branch and publish it to vivaworkbench.org.", pubBtn);
      _pubRow.id = "viv-act-publish";
      var _gitActions = document.getElementById("viv-git-actions");
      (_gitActions || actions).appendChild(_pubRow);
    }

    host.appendChild(actions);

    if (state.error) {
      if (state.scope === "remote") _ensureBuildsPoll();  // keep recovering in the background
      var haveBuilds = state.entries && state.entries.length;
      if (haveBuilds) {
        // Builds already on screen → a transient blip (tunnel reconnecting).
        // Quiet indicator only; the selectors/list above keep the last-known
        // builds, and this clears itself the moment a poll succeeds.
        var chip = _el("div", "viv-bs-note", "⟳ remote backend reconnecting… showing last-known builds");
        chip.style.cssText = "color:#92740e;font-size:0.82em;opacity:0.8;margin-top:6px";
        host.appendChild(chip);
      } else {
        // No builds yet (first-load failure): a calm, actionable message — not
        // the raw urlopen error.
        var errNote = _el("div", "viv-bs-note", "Remote backend not reachable — is the tunnel up?"
          + (state.scope === "remote" ? " Auto-retrying every 5s…" : ""));
        var retryBtn = _el("button", "viv-bs-toggle", "Retry");
        retryBtn.style.marginLeft = "8px";
        retryBtn.title = "Re-check the remote backend now";
        retryBtn.addEventListener("click", function () { _stopBuildsPoll(); refresh(); });
        errNote.appendChild(retryBtn);
        host.appendChild(errNote);
      }
    } else {
      _stopBuildsPoll();
    }

    // Search / paste-a-commit filter. While filtering in remote scope, search
    // across ALL builds of the repo (every branch) so you can paste any commit.
    // Only shown when there's actually more than one source to pick from — a lone
    // current workspace doesn't need a filter box (it read as idle noise).
    var showList = matches.length > 1 || (state.filter || "").trim();
    var search = null;
    if (showList) {
      // Section header — the list below is the browsable CATALOG (every
      // registered build / known workspace), conceptually distinct from the
      // Repo/Branch/Commit picker + actions above, which point THIS tab. The
      // picker changes where this workspace runs; the list is what exists.
      var _listHead = _el("div", "viv-bs-list-head");
      _listHead.style.cssText = "margin-top:16px; padding-top:12px; border-top:1px solid #eef1f4";
      var _lTitle = _el("div", "viv-bs-list-title",
        state.scope === "remote" ? "Registered builds" : "Known workspaces");
      _lTitle.style.cssText = "font-size:11px; font-weight:700; letter-spacing:.05em; "
        + "text-transform:uppercase; color:#64748b";
      var _lSub = _el("div", "viv-bs-list-sub", state.scope === "remote"
        ? "Every build registered on the cloud (☁ cloud) — browse the history; ⚡ local copy marks the ones already downloaded to your machine. Open ↗ explores one in a new tab; Use this environment re-points THIS tab to it. Not here yet? Build it on the cloud above."
        : "Local checkouts known to this workbench. Open ↗ for a new tab; Switch here re-points THIS tab.");
      _lSub.style.cssText = "font-size:12px; color:#94a3b8; margin:2px 0 8px";
      _listHead.appendChild(_lTitle); _listHead.appendChild(_lSub);
      host.appendChild(_listHead);

      search = _el("input", "viv-bs-search");
      search.type = "search";
      search.placeholder = state.scope === "remote"
        ? "search or paste a commit / date / branch…" : "filter workspaces…";
      search.value = state.filter || "";
      host.appendChild(search);
    }

    var list = showList ? _el("ul", "viv-bs-list") : null;
    if (list) host.appendChild(list);

    function _fillList() {
      if (!list) return;
      list.innerHTML = "";
      var f = (state.filter || "").trim().toLowerCase();
      var rows = matches;
      if (f) {
        var pool = (state.scope === "remote") ? inRepo : state.entries;
        rows = pool.filter(function (e) {
          return [(e.commit || ""), (e.label || ""), (e.created_at || ""), (e.branch || "")]
            .join(" ").toLowerCase().indexOf(f) >= 0;
        });
      }
      // Newest-first (remote builds carry a monotonic simulator_id), with the
      // active source floated to the very top, then any build of the commit the
      // workspace is on. The backend accumulates a build per register/upload and has
      // no delete, so this history gets long — hence the sort + collapse below.
      rows = rows.slice().sort(function (a, b) {
        var ac = a.current ? 2 : (a.matchesWorkspace ? 1 : 0);
        var bc = b.current ? 2 : (b.matchesWorkspace ? 1 : 0);
        if (ac !== bc) return bc - ac;
        return (Number(b.simulator_id) || 0) - (Number(a.simulator_id) || 0);
      });
      // The single newest build (highest id) — tagged "latest" so it's obvious
      // which row is the branch HEAD without reading build numbers.
      var latestId = rows.reduce(function (mx, r) {
        var v = Number(r.simulator_id) || 0; return v > mx ? v : mx;
      }, 0);
      var total = rows.length;
      // Collapse a long history to the recent N — but never while filtering (a
      // search should reach every match), and not once "show all" is expanded.
      var truncated = !f && !state.showAllBuilds && total > BUILD_LIST_LIMIT;
      var shown = truncated ? rows.slice(0, BUILD_LIST_LIMIT) : rows;
      shown.forEach(function (m) {
        var isRemote = m.simulator_id != null;
        var li = _el("li", "viv-bs-list-row" + (m.current ? " current" : ""));
        li.style.cssText = "display:flex; align-items:center; gap:10px; padding:6px 2px";

        // Label — a bold primary line (repo@sha, or the workspace label) over a
        // muted meta line (branch · date · build#, or the path), so each source
        // in a long history is legible at a glance instead of one dense string.
        var labelWrap = _el("div", "viv-bs-list-label");
        labelWrap.style.cssText = "flex:1 1 auto; min-width:0";
        var primary = isRemote ? (m.repo + " @ " + _short(m.commit)) : (m.label || m.name || "workspace");
        var pEl = _el("div", "viv-bs-row-primary");
        pEl.style.cssText = "display:flex; align-items:center; gap:8px; min-width:0";
        var pText = _el("span", null, primary);
        pText.style.cssText = "font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis";
        pEl.appendChild(pText);
        // Status chip — which source the workspace is on, and which is newest.
        var chip = null;
        if (m.current || m.matchesWorkspace) {
          chip = _el("span", null, m.current ? "in workspace ✓" : "workspace commit");
          chip.style.cssText = "flex:0 0 auto; font-size:10px; font-weight:600; color:#1f7a44; "
            + "background:#e7f6ec; border:1px solid #b7e2c6; border-radius:10px; padding:1px 7px";
          chip.title = m.current
            ? "This build is the source loaded in this tab"
            : "A build of the commit your workspace is currently on";
        } else if (isRemote && m.simulator_id === latestId) {
          chip = _el("span", null, "latest");
          chip.style.cssText = "flex:0 0 auto; font-size:10px; font-weight:600; color:#2f57b5; "
            + "background:#eef3fd; border:1px solid #b7c6ea; border-radius:10px; padding:1px 7px";
          chip.title = "Newest build of " + (m.branch || "this branch");
        }
        if (chip) pEl.appendChild(chip);
        // ☁ cloud — this build is registered on the cloud, so it runs remotely
        // as-is. Every build in this (remote-scope) list is on the cloud by
        // definition: the list IS the cloud's build registry, so a commit that
        // isn't built yet simply won't appear (use "Build on cloud" to add it).
        // This is the "available on the cloud" answer, kept deliberately distinct
        // from ⚡ local copy below (which is only about whether YOUR machine has
        // downloaded a copy for instant browsing) — the two were conflated before.
        if (isRemote) {
          var clchip = _el("span", null, "☁ cloud");
          clchip.style.cssText = "flex:0 0 auto; font-size:10px; font-weight:600; color:#2563a8; "
            + "background:#e8f1fb; border:1px solid #b3cdec; border-radius:10px; padding:1px 7px";
          clchip.title = "Registered on the cloud — this build can be run remotely as-is. "
            + "Every build listed here is on the cloud; a commit that isn't built yet won't "
            + "appear. To put one there, pick its branch and use “Build on cloud”.";
          pEl.appendChild(clchip);
        }
        // Cached = this build's workspace is already downloaded locally, so
        // Open / Use this environment is instant. Shown alongside latest/workspace
        // chips (a build can be both). Absence means the first open downloads it.
        if (m.cached) {
          var cchip = _el("span", null, "⚡ local copy");
          cchip.style.cssText = "flex:0 0 auto; font-size:10px; font-weight:600; color:#8a5a00; "
            + "background:#fff4e0; border:1px solid #f0d6a0; border-radius:10px; padding:1px 7px";
          cchip.title = "This cloud build's workspace is already downloaded to YOUR machine "
            + "(the local build cache), so Open / Use this environment is instant — no re-download. "
            + "This is about the local copy on your computer, NOT whether the build runs on the cloud "
            + "(every registered build is runnable on the cloud regardless).";
          pEl.appendChild(cchip);
        }
        labelWrap.appendChild(pEl);
        var metaBits = [];
        if (isRemote) {
          if (m.branch) metaBits.push(m.branch);
          if (m.created_at) metaBits.push(String(m.created_at).slice(0, 10));
          metaBits.push("build #" + m.simulator_id);
        } else if (m.path) {
          metaBits.push(m.path);
        }
        if (metaBits.length) {
          var mEl = _el("div", "viv-bs-row-meta", metaBits.join("  ·  "));
          mEl.style.cssText = "font-size:11px; color:#93a1b5; white-space:nowrap; overflow:hidden; text-overflow:ellipsis";
          labelWrap.appendChild(mEl);
        }
        li.appendChild(labelWrap);

        // Per-row actions — the SAME two verbs as the top bar, scoped to THIS
        // row: "Switch here" re-points this tab in place; "Open ↗" spawns a new
        // tab. Every source in the history is thus directly actionable without
        // re-selecting it in the pickers above. The current source shows a badge
        // instead of Switch (you're already on it).
        // List = browse the catalog, so Open ↗ (new tab, non-destructive) is the
        // primary row action; Switch here (re-points THIS tab, downloads a remote
        // build's workspace) is secondary. The current source shows a badge.
        var acts = _el("div", "viv-bs-row-actions");
        acts.style.cssText = "flex:0 0 auto; display:flex; align-items:center; gap:6px";
        var op = _rowBtn("Open ↗", "Open this source in a NEW tab, leaving this one unchanged", "primary");
        op.addEventListener("click", function (e) { e.stopPropagation(); _openEntry(m); });
        if (m.current) {
          acts.appendChild(_rowTag("current ✓"));
          acts.appendChild(op);
        } else {
          var sw = _rowBtn(isRemote ? "Use this environment" : "Switch here",
            "Switch THIS tab to this source in place"
            + (isRemote ? " — downloads the cloud environment's workspace the first time (a few minutes; cached builds are instant). You don't need this to view results." : ""));
          sw.addEventListener("click", function (e) {
            e.stopPropagation();
            if (isRemote) _switchRemote(m.simulator_id, sw);
            else if (m.path) _switchLocal(m.path);
            else if (m.name) _openEntry(m);   // catalog workspace, no local path → new tab
          });
          acts.appendChild(op);
          acts.appendChild(sw);
        }
        if (state.scope === "local" && !m.current && m.path) {
          var x = _el("button", "viv-bs-forget", "✕"); x.title = "Forget this workspace";
          x.addEventListener("click", function (e) { e.stopPropagation(); _forget(m.path, li); });
          acts.appendChild(x);
        }
        li.appendChild(acts);
        list.appendChild(li);
      });
      // "no matches" only while actively filtering — never as idle noise when
      // there's simply nothing else to switch to.
      if (!shown.length && f) list.appendChild(_el("li", "viv-bs-list-empty", "no matches"));
      if (truncated) {
        var more = _el("li", "viv-bs-list-more");
        var moreBtn = _el("button", "viv-bs-toggle", "Show all " + total + " builds  ▾");
        moreBtn.title = "Showing the " + BUILD_LIST_LIMIT + " most recent — click to list every build";
        moreBtn.addEventListener("click", function () { state.showAllBuilds = true; _fillList(); });
        more.appendChild(moreBtn);
        list.appendChild(more);
      }
    }
    if (search) search.addEventListener("input", function () { state.filter = search.value; _fillList(); });
    if (list) _fillList();
  }

  function _selectRow(key, id, options, value, onChange, labelFn) {
    var row = _el("div", "viv-bs-row");
    row.appendChild(_el("label", "viv-bs-key", key));
    var sel = _el("select", "viv-bs-select"); sel.id = id;
    options.forEach(function (o) {
      var opt = _el("option", null, labelFn ? labelFn(o) : (o || "—")); opt.value = o;
      if (o === value) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.addEventListener("change", function () { onChange(sel.value); });
    row.appendChild(sel);
    return row;
  }

  // Published (snapshot) Source panel: a navigator across the sibling published
  // workspaces. No scope toggle, no push/build/PR, no live in-process switch —
  // "Switch" navigates to the chosen bundle. "Sync to local" is kept (it's the
  // round-trip: clone this exact repo@commit locally via `vivarium-dashboard sync`).
  // The reproducibility card for THIS published workspace: GitHub repo link,
  // commit sha (linked to the commit page), branch, pinned environment (uv.lock
  // hash), build time, and the one-liner to clone + reproduce it locally. Data
  // comes from __DASH_CONFIG__.provenance, injected by publish.py. No live
  // backend needed — this is the whole point of surfacing it in read-only mode.
  // Provenance (repo · branch · commit · env) for the published page. A
  // standalone bundle has it injected by publish.py as __DASH_CONFIG__.provenance;
  // the shared hub shell (vivaworkbench.org/app?ws=…) does NOT, so fall back to
  // state.provenance, loaded at runtime from the workspace's snapshot.json.
  function _provenance() {
    return state.provenance || (window.__DASH_CONFIG__ || {}).provenance || null;
  }

  async function _loadSnapshotProvenance() {
    if ((window.__DASH_CONFIG__ || {}).provenance || state.provenance) return;
    try {
      var ds = window.DataSource;
      var snap = (ds && ds.loadPublishedSnapshot) ? await ds.loadPublishedSnapshot() : null;
      // snapshot.json's `source` block is the same shape the provenance card reads
      // (repo_url · repo_slug · branch · commit · commit_url · lockfile).
      if (snap && snap.source) state.provenance = snap.source;
    } catch (e) { /* no snapshot.json → the provenance card simply omits */ }
  }

  function _renderProvenance(host) {
    var p = _provenance();
    if (!p || (!p.repo_url && !p.commit)) return;
    var card = _el("div", "viv-bs-provenance");

    if (p.repo_url) {
      var repoRow = _el("div", "viv-bs-row");
      repoRow.appendChild(_el("label", "viv-bs-key", "Repository"));
      var a = _el("a", "viv-bs-prov-repo");
      a.href = p.repo_url; a.target = "_blank"; a.rel = "noopener";
      a.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><use href="#viv-gh-mark"/></svg>';
      a.appendChild(document.createTextNode(p.repo_slug || p.repo_url));
      repoRow.appendChild(a);
      card.appendChild(repoRow);
    }
    if (p.branch) {
      var brRow = _el("div", "viv-bs-row");
      brRow.appendChild(_el("label", "viv-bs-key", "Branch"));
      // Link the branch to its GitHub tree when the repo is known, so the branch
      // being shown is one click away (user ask).
      var brVal;
      if (p.repo_url) {
        brVal = _el("a", "viv-bs-commit");
        brVal.href = p.repo_url + "/tree/" + p.branch;
        brVal.target = "_blank"; brVal.rel = "noopener";
        brVal.title = "View this branch on GitHub";
      } else {
        brVal = _el("span", "viv-bs-commit");
      }
      brVal.textContent = p.branch;
      brRow.appendChild(brVal);
      card.appendChild(brRow);
    }
    if (p.commit) {
      var cRow = _el("div", "viv-bs-row");
      cRow.appendChild(_el("label", "viv-bs-key", "Commit"));
      var cVal;
      if (p.commit_url) {
        cVal = _el("a", "viv-bs-commit"); cVal.href = p.commit_url;
        cVal.target = "_blank"; cVal.rel = "noopener";
        cVal.title = "View this commit on GitHub";
      } else {
        cVal = _el("span", "viv-bs-commit");
      }
      cVal.textContent = _short(p.commit);
      cRow.appendChild(cVal);
      card.appendChild(cRow);
    }
    if (p.lockfile) {
      var eRow = _el("div", "viv-bs-row");
      eRow.appendChild(_el("label", "viv-bs-key", "Environment"));
      var ev = _el("span", "viv-bs-prov-env", p.lockfile);
      ev.title = "Locked dependency set — reproduce with `uv sync` against this uv.lock";
      eRow.appendChild(ev);
      card.appendChild(eRow);
    }
    if (p.generated_at) {
      var gRow = _el("div", "viv-bs-row");
      gRow.appendChild(_el("label", "viv-bs-key", "Published"));
      gRow.appendChild(_el("span", "viv-bs-prov-env", p.generated_at));
      card.appendChild(gRow);
    }

    // The reproduce-locally command is no longer inlined here — it's surfaced as
    // the "Run on your computer" action row below (_renderRunLocal), matching the
    // live Source page. This card stays the reproducibility FACTS (repo/commit/env).
    host.appendChild(card);
  }

  // "Run on your computer" (snapshot): the round-trip. Recreate THIS exact
  // published version — repo@commit, pinned by its uv.lock — as a live local
  // workbench. Same action name, wording, and descriptive-row shape as the live
  // Source page, so the read-only site reads the same way. `vivarium-workbench
  // sync <published-url>` resolves the commit + locked environment from this
  // bundle's own manifest, so the reader needs nothing but the URL they're on.
  function _renderRunLocal(host) {
    var p = _provenance() || {};
    var dir = (window.location.origin + window.location.pathname).replace(/[^/]*$/, "").replace(/\/$/, "");
    var cmd = "vivarium-workbench sync " + dir;
    var lock = p.lockfile || "uv.lock";
    var pin = (p.repo_slug || p.commit)
      ? " (" + (p.repo_slug || "repo") + "@" + _short(p.commit || "") + ")" : "";

    host.appendChild(_el("div", "viv-bs-grouplabel", "Open & run"));
    host.appendChild(_el("div", "viv-bs-grouplead",
      "This page is read-only. To change, run, or build on this workspace, recreate it on your "
      + "own machine — the same repo at the same commit, pinned to the exact environment it was "
      + "published with. You get the full, writable workbench, not this snapshot."));

    // First-time prerequisite: the workbench CLI (a first-time visitor has nothing
    // installed yet, so the sync command alone wasn't enough to act on).
    var pre = _el("div", "viv-bs-runhint");
    pre.appendChild(_el("span", "viv-bs-runhint-label", "First time?"));
    pre.appendChild(document.createTextNode(" Install the workbench once (needs Python 3.11+):"));
    pre.appendChild(_el("code", "viv-bs-runhint-code", "uv tool install vivarium-workbench"));
    pre.appendChild(_el("span", "viv-bs-runhint-alt", "or: pipx install vivarium-workbench"));
    host.appendChild(pre);

    // The actual command, shown in full so the reader sees what they're about to run
    // (not hidden behind the copy prompt).
    var cmdView = _el("div", "viv-bs-runcmd");
    cmdView.appendChild(_el("code", "viv-bs-runcmd-code", cmd));
    host.appendChild(cmdView);

    var runBtn = _el("button", "viv-bs-action", "Copy command");
    runBtn.id = "viv-bs-sync-local";
    runBtn.title = "Clone this exact repo@commit and verify " + lock + " on your machine";
    runBtn.addEventListener("click", function () {
      window.prompt("Run this locally to sync your workbench to this published version:", cmd);
    });
    var listEl = _el("div", "viv-act-list");
    listEl.appendChild(_actRow("Run on your computer",
      "Syncs a local workbench to this exact published version" + pin + " — clones the repo at "
      + "this commit, restores its " + lock + " environment, and opens it, writable, in your browser.",
      runBtn));
    host.appendChild(listEl);
    host.appendChild(_el("div", "viv-bs-runnote",
      "No backend is needed to read this snapshot — syncing is only for running or editing it yourself."));
  }

  // The URL of this repo's branch manifest (workbench/branches.json), derived from
  // the bundle's own data base: strip a trailing /branch/<slug> so both the default
  // (…/workbench) and a branch bundle (…/workbench/branch/<slug>) resolve to the
  // same …/workbench/branches.json. Empty when there is no basePath to anchor on.
  function _branchManifestUrl() {
    var bp = (window.__DASH_CONFIG__ || {}).basePath || "";
    if (!bp) return "";
    var dataBase = (/^https?:\/\//.test(bp) ? bp : (window.location.origin + bp)).replace(/\/+$/, "");
    // The manifest always lives at …/workbench/branches.json. Both a subpath main
    // bundle (…/workbench) and a branch bundle (…/workbench/branch/<slug>) already
    // sit under /workbench — keep the prefix through /workbench. A hub/domain main
    // bundle is served at the site ROOT (no /workbench), so append it.
    var m = dataBase.match(/^(.*\/workbench)(?:\/branch\/[^/]+)?$/);
    var root = m ? m[1] : (dataBase + "/workbench");
    return root + "/branches.json";
  }

  // The Branch switcher (snapshot): when the repo has ≥2 published branch bundles,
  // offer a dropdown to jump between them (current branch selected). Fail-soft —
  // no basePath, a missing/offline manifest, or <2 branches renders nothing.
  function _renderBranchSwitcher(host) {
    var url = _branchManifestUrl();
    if (!url) return;
    window.fetch(url).then(function (r) { return (r && r.ok) ? r.json() : null; }).then(function (m) {
      var branches = (m && m.branches) || [];
      if (branches.length < 2) return;
      var cur = (_provenance() || {}).branch || "";
      var byUrl = {};
      branches.forEach(function (b) { byUrl[b.url] = b; });
      var options = branches.map(function (b) { return b.url; }).filter(Boolean);
      var curUrl = (branches.filter(function (b) { return b.branch === cur; })[0] || {}).url || "";
      host.appendChild(_el("div", "viv-bs-grouplabel", "Branch"));
      host.appendChild(_el("div", "viv-bs-grouplead",
        "This workspace has several published branches — switch between them."));
      var row = _selectRow("Published branch", "viv-bs-branch-switch", options, curUrl,
        function (v) { if (v) window.location.assign(v); },
        function (u) { var b = byUrl[u] || {}; return (b.branch || b.slug || "?") + (b.default ? " (default)" : ""); });
      host.appendChild(row);
    }).catch(function () { /* no manifest / offline → no switcher */ });
  }

  function _renderSnapshot() {
    var host = document.getElementById("viv-branch-source");
    if (!host) return;
    host.innerHTML = "";
    host.appendChild(_el("h3", "viv-bs-title", "Working on"));

    _renderProvenance(host);
    _renderBranchSwitcher(host);
    _renderRunLocal(host);
    // The "Other published workspaces" navigator + sibling list were removed:
    // the top-left workspace switcher already lists every published workspace, so
    // repeating it here was redundant. This page is now only "what you're looking
    // at" + how to get it — the provenance facts (with GitHub repo/branch/commit
    // links) and the "Run on your computer" sync command.
  }

  function _stopBuildsPoll() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }

  // While a Remote source is selected but the backend is unreachable, keep
  // re-checking in the background so a recovered tunnel clears the error and
  // populates the builds on its own — no manual page reload needed.
  function _ensureBuildsPoll() {
    if (pollTimer) return;
    pollTimer = setInterval(function () {
      if (state.scope !== "remote") { _stopBuildsPoll(); return; }
      _loadEntries().then(function () {
        if (!state.error) _stopBuildsPoll();
        _render();
      }).catch(function () {});
    }, 5000);
  }

  async function refresh() {
    var host = document.getElementById("viv-branch-source");
    if (!host) return;
    if (SNAP) { await _loadSnapshotProvenance(); _renderSnapshot(); return; }
    _stopBuildsPoll();
    // /api/workspaces is slow (git status across every workspace). Start it NOW,
    // before the features wait, so a slow features answer never delays it; it is
    // fetched ONCE and reused for both `current` and the local entries.
    var wsFetch = fetch("/api/workspaces").catch(function () { return null; });
    // Wait (briefly, bounded) for the declared features so a workbench without
    // `builds` never flashes the Cloud toggle; usually already settled. Only the
    // render is gated on this race, not the workspaces fetch above.
    await Promise.race([_featuresSettled(), new Promise(function (res) { setTimeout(res, FEATURES_WAIT_MS); })]);
    _dropCloudScope();
    _hideBuildHelp();
    // Paint the Source shell (title + Scope toggle + selectors) IMMEDIATELY so it
    // appears on the first visit even while the workspace/builds fetches are in
    // flight — those can take many seconds, and the panel previously stayed blank
    // until they finished. A second _render() below fills in the loaded entries.
    state.loading = true;
    _render();
    var r = await wsFetch;
    var wsData = (r && r.ok) ? await r.json().catch(function () { return {}; }) : {};
    state._wsData = wsData;
    var cur = wsData.current || null;
    var curPath = (cur && cur.path) || "";
    // A materialized remote build lives at .../build-cache/sim<id>-<commit>.
    var bm = curPath.match(/build-cache\/sim(\d+)-/);
    state.currentSimId = bm ? Number(bm[1]) : null;
    // The workspace's checked-out commit — lets us flag which remote build(s)
    // correspond to what's live in the workspace even when it's a LOCAL checkout
    // (no materialized-build id to match on). Short-sha compared, since builds
    // and git-status report shas at differing lengths. `current` carries only
    // {name, path}; the commit lives on the matching workspaces-list entry.
    var curEntry = (wsData.workspaces || []).filter(function (w) { return w.path === curPath; })[0] || null;
    state.currentCommit = (curEntry && curEntry.commit) ? String(curEntry.commit)
                        : ((cur && cur.commit) ? String(cur.commit) : null);
    // On first load, reflect the ACTIVE source's scope (so switching to a remote
    // build and reloading lands on Remote, not back on Local). Later refreshes
    // honor the user's explicit scope toggle.
    if (!state.inited) {
      state.inited = true;
      state.scope = (state.currentSimId != null && !_buildsOff()) ? "remote" : "local";
      state.repo = null; state.branch = null;
    }
    // `cur` (from /api/workspaces) carries only {name, path} — the DISPLAY name,
    // not the repo name — so seeding state.current.repo from cur.name made the
    // Repo selector's seed (repos.indexOf(seed)) miss whenever a workspace's
    // display name differs from its repo (biomodels→viva-biomodels,
    // lumenoid→viva-lumenoid, …), falling back to the alphabetically-first repo
    // (e.g. "3d-ecoli"). Seed from the matching workspaces-list entry (curEntry,
    // computed above) which carries the real repo name.
    state.current = cur ? { repo: (curEntry && curEntry.repo) || cur.name } : null;
    _dropCloudScope();
    await _loadEntries();
    state.loading = false;
    // The features arrived (known, without `builds`) while a Cloud load was in
    // flight: start over as Local rather than show remote builds.
    if (_dropCloudScope()) return refresh();
    // Seed the selectors from the active remote build so it shows as current.
    if (state.currentSimId != null) {
      var cb = state.entries.filter(function (e) { return e.simulator_id === state.currentSimId; })[0];
      if (cb) {
        if (state.repo == null) state.repo = cb.repo;
        if (state.branch == null) state.branch = cb.branch;
      }
    }
    _render();
    // Dynamic run-target: let the composite cards re-reflect their run badge for
    // the settled scope / selected build (composite-card.js listens for this).
    try { window.dispatchEvent(new Event('viv:envchange')); } catch (e) { /* older browsers */ }
  }

  window._renderBranchSource = refresh;

  // Dynamic run-target: expose the environment scope + the build a Cloud Run
  // should dispatch against, so the composite card + loom-embed can route a Run
  // to the cloud instead of running in-process. scope() is "local" | "remote".
  // runBuild() returns the resolved Cloud build (state.selected already defaults
  // to the branch's latest, carrying {simulator_id, repo_url, commit}), or null
  // when the scope is Cloud but no build is available (Q3 — block the Run).
  // Without `builds` (known) the scope is always Local: isCloud() is false even
  // when a Cloud scope is still held, and setScope("remote") is a no-op. While
  // the features are unknown the held scope stands, as before step P3 F3.
  window.VivEnv = {
    scope: function () { return _buildsOff() ? "local" : state.scope; },
    isCloud: function () { return state.scope === "remote" && !_buildsOff(); },
    runBuild: function () {
      if (state.scope !== "remote" || _buildsOff()) return null;
      var s = state.selected;
      if (s && s.simulator_id != null) return s;
      // Local checkout, no explicit build picked: if the workspace's checked-out
      // commit corresponds to a registered cloud build (matchesWorkspace, set in
      // _loadEntries by short-sha), dispatch the Run against it. This lets the
      // Cloud toggle route a Run remotely (no local git push) even when the active
      // source is an on-disk checkout rather than a materialized remote build —
      // otherwise runBuild() returned null here and the Run fell back to the stock
      // local/push path despite Cloud being active. Newest matching build wins.
      var m = (state.entries || []).filter(function (e) {
        return e.simulator_id != null && e.matchesWorkspace;
      }).sort(function (a, b) {
        return (Number(b.simulator_id) || 0) - (Number(a.simulator_id) || 0);
      })[0];
      return m || null;
    },
    // Programmatic scope setter so a per-run control on the composite card (the
    // run-target chip) can flip Local↔Cloud IN PLACE — without navigating to the
    // Source panel's segmented Environment toggle, the friction this removes.
    // Mirrors that toggle's click handler: reset the source selectors, then
    // refresh() (re-fetches builds for the new scope and fires viv:envchange so
    // every run-target badge re-reflects). No-op when already on `s`. When the
    // Source panel isn't mounted, still fire viv:envchange so the cards update.
    setScope: function (s) {
      if (s !== "local" && s !== "remote") return;
      if (s === "remote" && _buildsOff()) return;
      if (state.scope === s) return;
      state.scope = s;
      state.repo = null; state.branch = null; state.newBranch = ""; state.showAllBuilds = false;
      if (document.getElementById("viv-branch-source")) {
        refresh();
      } else {
        try { window.dispatchEvent(new Event('viv:envchange')); } catch (e) { /* older browsers */ }
      }
    }
  };
  if (!SNAP) {
    _featuresSettled().then(function () {
      if (!_buildsOff()) return;
      var changed = _dropCloudScope();
      _hideBuildHelp();
      // A refresh in flight re-checks the scope itself (above); otherwise
      // re-render the mounted panel without the Cloud controls.
      if (!state.loading && state.inited && document.getElementById("viv-branch-source")) refresh();
      if (changed) { try { window.dispatchEvent(new Event('viv:envchange')); } catch (e) { /* older browsers */ } }
    });
  }
  document.addEventListener("DOMContentLoaded", function () {
    if (document.getElementById("viv-branch-source")) refresh();
  });
})();
