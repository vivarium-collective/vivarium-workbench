// recent-runs.js — live "Recent runs" panel for the published read-only dashboard.
//
// ADDITIVE + FAIL-SOFT. When the published bundle is hosted as a claude.ai
// artifact that declares the runner's `db`, this subscribes to the runner's
// `requests/` collection (via DataSource.onRecentRuns) and shows a live panel on
// the workspace-home (Investigations) view that updates as visitors queue runs
// through the `vwb publish-runner` page. With no db / no recentRuns config the
// panel stays hidden and nothing changes. READ-ONLY: it never writes a request.
//
// The doc→row mapping is DataSource.recentRunRow (pure, unit-tested); this file
// is just the renderer. The run schema is reused verbatim from the runner page
// (templates/runner/db-schema.md) — no composite-specific observable names.
(function () {
  "use strict";
  var DS = window.DataSource;
  if (!DS || typeof DS.onRecentRuns !== "function" || typeof DS.recentRunsConfig !== "function") return;
  // Gate on the publish-injected config: a plain bundle never enables this.
  if (!DS.recentRunsConfig()) return;

  var panel = document.getElementById("recent-runs-panel");
  var body = document.getElementById("recent-runs-body");
  var count = document.getElementById("recent-runs-count");
  if (!panel || !body) return;

  function fmt(x, d) {
    if (typeof x !== "number" || !isFinite(x)) return "—";
    return x.toFixed(d == null ? 2 : d);
  }
  function when(ms) {
    if (typeof ms !== "number" || !isFinite(ms)) return "";
    try {
      return new Date(ms).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    } catch (e) { return ""; }
  }
  function paramText(p) {
    var keys = Object.keys(p || {});
    if (!keys.length) return "defaults";
    return keys.map(function (k) { return k + " = " + p[k]; }).join(", ");
  }

  function render(rows) {
    rows = rows || [];
    if (!rows.length) { panel.style.display = "none"; return; }
    panel.style.display = "";
    if (count) count.textContent = String(rows.length);
    body.textContent = "";
    rows.forEach(function (r) {
      var tr = document.createElement("tr");

      var c1 = document.createElement("td");
      var name = document.createElement("div"); name.className = "rr-name";
      name.textContent = r.short || r.composite || r.run_id || "run"; c1.appendChild(name);
      var sub = document.createElement("div"); sub.className = "rr-sub";
      sub.textContent = paramText(r.params) + (r.steps ? " · " + r.steps + " t" : ""); c1.appendChild(sub);
      tr.appendChild(c1);

      var c2 = document.createElement("td");
      var chip = document.createElement("span");
      chip.className = "rr-chip rr-" + (r.status || "unknown");
      chip.textContent = r.status || "?"; c2.appendChild(chip);
      if (r.error) { var er = document.createElement("div"); er.className = "rr-err"; er.textContent = r.error; c2.appendChild(er); }
      tr.appendChild(c2);

      var c3 = document.createElement("td"); c3.className = "rr-obs";
      (r.observables || []).forEach(function (o) {
        var line = document.createElement("div");
        var b = document.createElement("b"); b.textContent = o.name; line.appendChild(b);
        line.appendChild(document.createTextNode(
          ": max " + fmt(o.max) + (typeof o.t_at_max === "number" ? " @ " + fmt(o.t_at_max, 1) : "") + " · last " + fmt(o.last)));
        c3.appendChild(line);
      });
      tr.appendChild(c3);

      var c4 = document.createElement("td"); c4.className = "rr-when";
      c4.textContent = when(r.requested_at); tr.appendChild(c4);

      body.appendChild(tr);
    });
  }

  render([]);              // hidden until the first non-empty snapshot
  try { DS.onRecentRuns(render); } catch (e) { /* fail-soft: panel stays hidden */ }
})();
