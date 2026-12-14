// discovery-cycle.js — the dockable "Discovery cycle" panel (VivPanelDock), the
// same engine the Studies / Registry / Chat / Code panels use.
//
// A live, clickable map of the discovery engine's cycle for the LOADED
// investigation. It coordinates with the rest of the SPA: one click loads the
// investigation that's open in the workbench into the cycle and runs it. Pick a
// different cycle-runnable investigation from the menu, run one analytical cycle
// (instant, read-only) or advance continuously in a sandbox (never touches your
// real files), click any step to see what ran + its result inline, and re-run a
// single step. State lives in the panel instance + localStorage, and the panel
// stays mounted while you move around the SPA, so results persist.
//
// Backed by: /api/discovery-cycle-investigations (picker), /api/discovery-cycle/{slug}
// (run), /api/discovery-cycle/{slug}/step/{id} (re-run), /api/discovery-cycle/{slug}/advance
// (sandboxed). The X-VW-Session header is added transparently by session.js.
(function (global) {
  "use strict";

  var PANEL_ID = "viv-cycle-panel", BODY_ID = "viv-cycle-body", TOGGLE_ID = "viv-cycle-toggle";
  var K_SLUG = "viv.cycle.slug";

  var ctl = null, popoutWin = null, initDone = false, built = false;
  // panel state (persists while the panel is mounted)
  var S = { slug: "", title: "", steps: [], byId: {}, open: {}, busy: false, current: "", summary: null, applyReport: null, delta: null, gatesOpen: true, decideFor: null, detailsOpen: false, genOpen: {}, statusOpen: false, bucketOpen: { you: true, engine: true }, cyclic: lsGet("dcyc-cyclic", "1") !== "0" };
  // Frontier-item kind -> discovery-cycle stage. AUTHORITATIVE source is the engine: each
  // frontier item + next_action carries `stage` (discovery-engine #330, derived from its op via
  // _STAGE_BY_OP), so frontierByStage reads `it.stage` first. This map is the fallback for
  // payloads from an engine build that predates #330 — composed from the engine's op->stage
  // (33 kinds), NOT hand-guessed. One spine: keep in sync with discovery-engine, not the dashboard.
  var KIND_STAGE = {
    // Hypothesize (the generation seam)
    hypotheses_without_predictions: "Hypothesize", question_only: "Hypothesize",
    // Model
    anomaly: "Model", capability_gap: "Model", model_acquisition: "Model",
    model_disagreement: "Model", revision_proposed: "Model",
    // Experiment
    arms_need_author: "Experiment", coverage_gap: "Experiment", discriminable_without_study: "Experiment",
    narrative_gap: "Experiment", open_question: "Experiment", pending_gate: "Experiment",
    proposed_study: "Experiment", readiness_missing_declarations: "Experiment", unaddressed_criterion: "Experiment",
    // Evaluate
    divergence: "Evaluate", graded_run_without_finding: "Evaluate", open_challenge: "Evaluate",
    reproducibility_gap: "Evaluate", stale_validation: "Evaluate", validation_finding: "Evaluate",
    verdict_overreach: "Evaluate",
    // Synthesize
    open_decision: "Synthesize", pending_feedback: "Synthesize", study_edge_proposed: "Synthesize",
    viz_broken: "Synthesize", viz_duplicated: "Synthesize", viz_misplaced: "Synthesize",
    viz_missing: "Synthesize", viz_proposed: "Synthesize", viz_stale: "Synthesize", viz_untied: "Synthesize"
  };
  function frontierByStage() {
    var out = {}, fr = (S.summary && S.summary.frontier) || [];
    fr.forEach(function (it) { var st = it.stage || KIND_STAGE[it.kind]; if (st) out[st] = (out[st] || 0) + 1; });
    return out;
  }

  function el(id) { return document.getElementById(id); }
  // The rail launcher's own icon markup, reused as the dock panel's icon so the
  // phone bottom-bar tab matches the rail from one source (no copied SVG).
  function railIcon(toggleId) {
    var t = el(toggleId), i = t && t.querySelector(".viv-rail-link-icon");
    return i ? i.innerHTML : "";
  }
  function base() { return global.__BASE_PATH__ || ""; }
  function refreshViews() {
    try { if (typeof global._vivRefreshDiscoveryViews === "function") global._vivRefreshDiscoveryViews(S.slug); } catch (e) {}
  }
  function getJSON(path) {
    return fetch(base() + path, { headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json(); });
  }
  function postJSON(path, body) {
    // session.js adds X-VW-Session; same-origin Origin satisfies the CSRF guard.
    return fetch(base() + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify(body || {}),
    }).then(function (r) { return r.json(); });
  }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function lsGet(k, d) { try { var v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }

  // ---- CSS ----------------------------------------------------------------
  function injectStyle() {
    if (el("dcyc-style")) return;
    var css = [
      // Height chain so the graph scrolls inside the dock (these viv-cycle-*
      // classes carry no CSS otherwise; mirrors style.css's .viv-studies-* rules).
      "#viv-cycle-panel .viv-cycle-panel-inner{display:flex;flex-direction:column;height:100%;min-width:0;flex:1}",
      "#viv-cycle-body{flex:1;min-height:0;overflow:hidden;display:flex;flex-direction:column}",
      ".dcyc-wrap{display:flex;flex-direction:column;flex:1;min-height:0;font-size:13px}",
      ".dcyc-top{padding:10px 12px;border-bottom:1px solid var(--viv-border,#e5e7eb);display:flex;flex-direction:column;gap:8px;flex:none}",
      ".dcyc-current{font-size:12px;color:var(--viv-fg-muted,#667);display:flex;align-items:center;gap:8px;flex-wrap:wrap}",
      ".dcyc-current b{color:var(--viv-fg,#223)}",
      ".dcyc-controls{display:flex;align-items:center;gap:7px;flex-wrap:wrap}",
      ".dcyc-controls select{flex:1;min-width:120px;font:inherit;font-size:12.5px;padding:4px 7px;border-radius:7px;border:1px solid var(--viv-border,#ccd);background:var(--viv-bg,#fff);color:inherit}",
      ".dcyc-btn{font:inherit;font-size:12.5px;padding:5px 11px;border-radius:7px;border:1px solid var(--viv-border,#ccd);background:var(--viv-bg,#fff);color:inherit;cursor:pointer;white-space:nowrap}",
      ".dcyc-btn:disabled{opacity:.45;cursor:default}",
      ".dcyc-btn-primary{background:#2563eb;border-color:#2563eb;color:#fff}",
      ".dcyc-btn-sm{padding:3px 9px;font-size:12px}",
      ".dcyc-status{font-size:11.5px;color:var(--viv-fg-muted,#778);min-height:1em}",
      ".dcyc-graph{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden;padding:8px 10px 40px}",
      ".dcyc-banner{border-radius:9px;padding:9px 11px;margin:2px 0 8px;border:1px solid var(--viv-border,#e1e3ea)}",
      ".dcyc-bn-closed{background:rgba(22,163,74,.08);border-color:rgba(22,163,74,.35)}",
      ".dcyc-bn-open{background:rgba(37,99,235,.07);border-color:rgba(37,99,235,.3)}",
      ".dcyc-bn-applied{background:rgba(16,185,129,.1);border-color:rgba(16,185,129,.4)}",
      ".dcyc-bn-applied code{font-family:ui-monospace,Menlo,monospace}",
      ".dcyc-bn-h{font-weight:650;font-size:13px}",
      ".dcyc-bn-sub{font-size:11.5px;color:var(--viv-fg,#445);margin-top:3px}",
      ".dcyc-chip{display:inline-block;font-size:10px;padding:0 6px;border-radius:999px;border:1px solid var(--viv-border,#cdd);background:var(--viv-bg,#fff);vertical-align:1px}",
      ".dcyc-phase-h{font-size:10px;letter-spacing:.07em;text-transform:uppercase;color:var(--viv-fg-muted,#9aa3af);margin:10px 0 3px}",
      ".dcyc-node{border:1px solid var(--viv-border,#e1e3ea);border-radius:9px;margin-bottom:6px;background:var(--viv-bg,#fff);overflow:hidden}",
      ".dcyc-node.st-mut{border-style:dashed}",
      ".dcyc-nh{display:flex;align-items:center;gap:8px;padding:8px 10px;cursor:pointer;position:relative}",
      ".dcyc-nh:hover{background:var(--viv-bg-alt,#f7f8fa)}",
      ".dcyc-node.sel .dcyc-nh{background:rgba(37,99,235,.07)}",
      ".dcyc-dot{width:9px;height:9px;border-radius:50%;flex:none;background:#c9cdd6}",
      ".st-ok .dcyc-dot{background:#16a34a}.st-empty .dcyc-dot{background:#d1a019}",
      ".st-error .dcyc-dot{background:#dc2626}.st-idle .dcyc-dot{background:#94a3b8}",
      ".st-blocked .dcyc-dot{background:#b0b4bd}.st-pending .dcyc-dot{background:#cbd1da}",
      ".st-running .dcyc-dot{background:#2563eb;animation:dcycpulse 1s infinite}",
      "@keyframes dcycpulse{0%,100%{opacity:1}50%{opacity:.3}}",
      ".dcyc-nt{flex:1;min-width:0}",
      // cyclic (ring) view of the 6 stages — the clockwise cycle, replacing the linear strip.
      ".dcyc-ring{display:grid;grid-template-columns:1fr 1fr 1fr;gap:5px;margin:2px 0 7px}",
      ".dcyc-rc{position:relative;border:1px solid var(--viv-border,#e1e3ea);border-radius:9px;padding:7px 22px 8px 8px;background:var(--viv-bg,#fff);cursor:pointer;min-width:0;overflow:hidden}",
      ".dcyc-rc:hover{border-color:#2563eb}",
      ".dcyc-rc.sel{border-color:#2563eb;box-shadow:0 0 0 1px #2563eb}",
      ".dcyc-rc .rci{font-size:9px;color:var(--viv-fg-muted,#9aa3af);font-weight:700}",
      ".dcyc-rc .rcn{font-size:12px;font-weight:650;color:var(--viv-fg,#223);line-height:1.12;margin-top:1px}",
      ".dcyc-rc .rcd{position:absolute;top:7px;right:8px;width:8px;height:8px;border-radius:50%;background:#cbd1da}",
      ".dcyc-rc.now .rcd{background:#2563eb;animation:dcycpulse 1s infinite}",
      ".dcyc-rc.att .rcd{background:#dc2626}",
      ".dcyc-rc.done .rcd{background:#16a34a}",
      ".dcyc-rc .rcm{display:inline-block;margin-top:5px;font-size:9.5px;font-weight:700;color:#2563eb;background:rgba(37,99,235,.1);border-radius:999px;padding:0 6px}",
      ".dcyc-rc.idle{opacity:.68}",
      ".dcyc-ring-head{display:flex;align-items:center;gap:6px;margin-bottom:4px}",
      ".dcyc-ring-cap{font-size:11.5px;color:var(--viv-fg-muted,#778);flex:1}",
      ".dcyc-viewtoggle{font:inherit;font-size:11px;padding:2px 8px;border-radius:6px;border:1px solid var(--viv-border,#ccd);background:var(--viv-bg,#fff);color:inherit;cursor:pointer}",
      ".dcyc-viewtoggle:hover{border-color:#2563eb}",
      ".dcyc-nt .t{font-weight:600;font-size:12.5px}",
      ".dcyc-nt .fn{font-family:ui-monospace,Menlo,monospace;font-size:10.5px;color:var(--viv-fg-muted,#9aa3af)}",
      ".dcyc-nt .sum{font-size:11.5px;color:var(--viv-fg,#445);margin-top:2px}",
      ".dcyc-dur{font-size:10px;color:var(--viv-fg-muted,#aab);flex:none}",
      ".dcyc-caret{flex:none;color:var(--viv-fg-muted,#aab);transition:transform .12s}",
      ".dcyc-node.exp .dcyc-caret{transform:rotate(90deg)}",
      ".dcyc-detail{border-top:1px solid var(--viv-border,#eef);padding:9px 10px;background:var(--viv-bg-alt,#fafbfc)}",
      ".dcyc-detail .meta{font-size:11px;color:var(--viv-fg-muted,#778);margin-bottom:6px}",
      ".dcyc-detail .meta code{font-family:ui-monospace,Menlo,monospace}",
      ".dcyc-pre{font-family:ui-monospace,Menlo,monospace;font-size:11px;line-height:1.45;white-space:pre-wrap;word-break:break-word;background:var(--viv-bg,#fff);border:1px solid var(--viv-border,#e3e3ea);border-radius:7px;padding:8px;max-height:40vh;overflow:auto;margin-top:6px}",
      ".dcyc-note{font-size:11.5px;color:#b4690e;margin:5px 0}",
      ".dcyc-row-actions{display:flex;gap:6px;margin-bottom:4px}",
      ".empty-state{color:var(--viv-fg-muted,#9aa);font-size:12.5px;padding:14px}",
      ".dcyc-loading{display:flex;align-items:center;justify-content:center;gap:9px;color:var(--viv-fg-muted,#9aa);font-size:12.5px;padding:30px 14px}",
      ".dcyc-spin{width:15px;height:15px;border:2px solid var(--viv-border,#e1e3ea);border-top-color:var(--viv-accent,#6366f1);border-radius:50%;animation:dcyc-spin .7s linear infinite;display:inline-block;flex:none}",
      "@keyframes dcyc-spin{to{transform:rotate(360deg)}}",
      ".dcyc-empty-bucket .dcyc-ok{color:var(--viv-ok,#16a34a);font-weight:650}",
      ".dcyc-secnav{position:sticky;top:0;z-index:5;display:flex;gap:6px;padding:7px 1px 8px;margin:0 0 6px;background:var(--viv-bg,#fff);border-bottom:1px solid var(--viv-border,#eef1f5)}",
      ".dcyc-secnav-b{border:1px solid var(--viv-border,#e1e3ea);background:var(--viv-bg-alt,#f7f8fa);color:var(--viv-fg,#334);border-radius:999px;cursor:pointer;font-size:11px;font-weight:600;padding:3px 11px;letter-spacing:.02em;white-space:nowrap}",
      ".dcyc-secnav-b:hover{background:var(--viv-bg,#fff);border-color:var(--viv-fg-muted,#aab)}",
      ".dcyc-secnav-b .n{opacity:.6;font-weight:500}",
      "#dcyc-sec-steer,#dcyc-sec-next,#dcyc-sec-details{scroll-margin-top:50px}",
      // per-stage short description, shown muted in the node
      ".dcyc-nt .desc{font-size:11px;color:var(--viv-fg-muted,#8a93a0);margin-top:2px;line-height:1.35}",
      ".dcyc-detail .desc{font-size:12px;color:var(--viv-fg,#334);margin-bottom:6px;line-height:1.4}",
      ".dcyc-gate-note{font-size:11.5px;color:var(--viv-fg,#445);background:rgba(234,179,8,.08);border:1px solid rgba(234,179,8,.3);border-radius:7px;padding:6px 8px;margin:2px 0 6px}",
      ".dcyc-gate-note b{color:#8a5a00}",
      // gate / frontier inspector
      ".dcyc-gates{border:1px solid var(--viv-border,#e1e3ea);border-radius:9px;margin:2px 0 8px;overflow:hidden}",
      ".dcyc-gates-h{display:flex;align-items:center;gap:7px;padding:7px 10px;cursor:pointer;background:var(--viv-bg-alt,#f7f8fa);font-size:12px}",
      ".dcyc-gates-h:hover{background:var(--viv-bg-alt,#eef1f5)}",
      ".dcyc-gates-h .gt{font-weight:650}",
      ".dcyc-gates-h .gcount{color:var(--viv-fg-muted,#778);font-size:11px}",
      ".dcyc-gates-h .dcyc-caret{margin-left:auto}",
      ".dcyc-gates.exp .dcyc-caret{transform:rotate(90deg)}",
      ".dcyc-gates-body{padding:6px 8px 8px;display:flex;flex-direction:column;gap:5px}",
      ".dcyc-fitem{display:flex;align-items:flex-start;gap:8px;padding:6px 7px;border-radius:7px;border:1px solid var(--viv-border,#eceef3);background:var(--viv-bg,#fff)}",
      ".dcyc-fitem.blk{border-color:rgba(220,38,38,.35);background:rgba(220,38,38,.04)}",
      ".dcyc-fdot{width:8px;height:8px;border-radius:50%;flex:none;margin-top:4px;background:#94a3b8}",
      ".dcyc-fitem.blk .dcyc-fdot{background:#dc2626}",
      ".dcyc-fbody{flex:1;min-width:0}",
      ".dcyc-fkind{font-weight:600;font-size:11.5px}",
      ".dcyc-ftarget{font-size:11px;color:var(--viv-fg-muted,#778);margin-top:1px;word-break:break-word}",
      ".dcyc-fchips{margin-top:3px;display:flex;gap:5px;flex-wrap:wrap}",
      ".dcyc-fchip{font-size:10px;padding:0 6px;border-radius:999px;border:1px solid var(--viv-border,#cdd);background:var(--viv-bg,#fff);white-space:nowrap}",
      ".dcyc-fchip.op{border-color:#c7d2fe;background:rgba(37,99,235,.06);color:#1d4ed8}",
      ".dcyc-fchip.human{border-color:rgba(234,179,8,.5);background:rgba(234,179,8,.1);color:#8a5a00}",
      ".dcyc-fchip.run{border-color:rgba(22,163,74,.45);background:rgba(22,163,74,.08);color:#15803d}",
      ".dcyc-fchip.blkc{border-color:rgba(220,38,38,.45);background:rgba(220,38,38,.08);color:#b91c1c}",
      ".dcyc-gates-foot{font-size:11px;color:var(--viv-fg-muted,#889);padding:2px 2px 0}",
      ".dcyc-fgroup-h{font-size:10px;letter-spacing:.05em;text-transform:uppercase;color:var(--viv-fg-muted,#9aa3af);margin:7px 2px 3px}",
      ".dcyc-factions{margin-top:7px;display:flex;gap:6px;flex-wrap:wrap}",
      ".dcyc-flink{border-color:#c7d2fe;background:rgba(37,99,235,.05);color:#1d4ed8}",
      ".dcyc-decide{margin-top:8px;border-top:1px dashed var(--viv-border,#e3e6ec);padding-top:8px}",
      ".dcyc-decide-ta{width:100%;box-sizing:border-box;font:inherit;font-size:12px;min-height:58px;padding:6px 8px;border-radius:7px;border:1px solid var(--viv-border,#ccd);background:var(--viv-bg,#fff);color:inherit;resize:vertical}",
      ".dcyc-decide .dcyc-row-actions{margin-top:6px}",
      // simplified panel: one-line status + two action buckets + a Details disclosure
      ".dcyc-status{margin:2px 0 10px}",
      ".dcyc-statusline{display:flex;align-items:center;gap:7px;border-radius:9px;padding:7px 11px;border:1px solid var(--viv-border,#e1e3ea);font-weight:650;font-size:13px}",
      ".dcyc-statusline .dcyc-sl-head{flex:1;min-width:0}",
      ".dcyc-statusline-nav{cursor:pointer}",
      ".dcyc-statusline-nav:hover{filter:brightness(.98)}",
      ".dcyc-status-body{border:1px solid var(--viv-border,#e1e3ea);border-top:0;border-radius:0 0 9px 9px;margin-top:-3px;padding:4px 10px 9px;display:flex;flex-direction:column;gap:5px}",
      ".dcyc-bucket{border:1px solid var(--viv-border,#e1e3ea);border-radius:10px;margin:0 0 10px;overflow:hidden}",
      ".dcyc-bucket-h{display:flex;align-items:center;gap:8px;padding:8px 11px;font-weight:650;font-size:12px;letter-spacing:.02em;text-transform:uppercase;cursor:pointer}",
      ".dcyc-bucket.exp>.dcyc-bucket-h{border-bottom:1px solid var(--viv-border,#eceef3)}",
      ".dcyc-bucket-h .dcyc-caret{text-transform:none;font-weight:400}",
      ".dcyc-bucket-h .dcyc-bcount{margin-left:auto}",
      ".dcyc-bcount{margin-left:auto;font-size:11px;font-weight:650;background:var(--viv-bg,#fff);border:1px solid var(--viv-border,#dcdfe6);border-radius:999px;padding:0 7px;color:var(--viv-fg-muted,#667)}",
      ".dcyc-bucket>.dcyc-fitem{margin:0;border:0;border-radius:0;background:transparent;padding:9px 11px;border-bottom:1px solid var(--viv-border,#f0f1f5)}",
      ".dcyc-bucket>.dcyc-fitem.blk{background:rgba(220,38,38,.04)}",
      ".dcyc-bucket>.dcyc-fitem:last-child{border-bottom:0}",
      ".dcyc-grouprow:last-child{border-bottom:0}",
      ".dcyc-empty-bucket{padding:10px 11px;font-size:12px;color:var(--viv-fg-muted,#778)}",
      ".dcyc-bucket-foot{display:flex;align-items:center;gap:9px;padding:9px 11px;background:var(--viv-bg-alt,#f7f8fa)}",
      ".dcyc-note-inline{font-size:11px;color:var(--viv-fg-muted,#889)}",
      ".dcyc-grouprow{display:flex;align-items:center;gap:7px;padding:8px 11px;border-bottom:1px solid var(--viv-border,#f0f1f5);cursor:pointer;font-size:12.5px}",
      ".dcyc-grouprow:hover{background:var(--viv-bg-alt,#f7f8fa)}",
      ".dcyc-gcount{min-width:22px;text-align:center;font-weight:650;font-size:11px;background:var(--viv-bg-alt,#eef1f5);border-radius:6px;padding:1px 5px;color:var(--viv-fg,#334)}",
      ".dcyc-gtargets{list-style:none;margin:0;padding:2px 11px 9px 40px;font-size:11.5px;color:var(--viv-fg-muted,#667)}",
      ".dcyc-gtargets li{margin:3px 0}",
      ".dcyc-glabel{flex:1;min-width:0}",
      ".dcyc-gtone{color:var(--viv-fg-muted,#778);font-weight:400}",
      ".dcyc-gdesc{font-size:11px;color:var(--viv-fg-muted,#889);padding:0 11px 8px 40px;line-height:1.35}",
      ".dcyc-grouprow-nav .dcyc-go{color:#2563eb}",
      ".dcyc-gtarget-link{appearance:none;-webkit-appearance:none;background:none;border:0;padding:0;margin:0;font:inherit;font-size:11.5px;color:#2563eb;cursor:pointer;text-align:left}",
      ".dcyc-gtarget-link:hover{text-decoration:underline}",
      ".dcyc-details{border:1px solid var(--viv-border,#e1e3ea);border-radius:10px;margin:2px 0 8px;overflow:hidden}",
      ".dcyc-details-h{display:flex;align-items:center;gap:7px;padding:8px 11px;cursor:pointer;background:var(--viv-bg-alt,#f7f8fa);font-size:12px;font-weight:650}",
      ".dcyc-details-h:hover{background:var(--viv-bg-alt,#eef1f5)}",
      ".dcyc-details-h .dcyc-note-inline{font-weight:400;margin-left:4px}",
      ".dcyc-details-body{padding:6px 10px 10px}",
      ".dcyc-sub-h{font-size:10px;letter-spacing:.06em;text-transform:uppercase;color:var(--viv-fg-muted,#9aa3af);margin:12px 2px 4px}",
      ".dcyc-switch-link{font-size:11px;color:#2563eb;text-decoration:none;margin-left:4px}",
      ".dcyc-switch-link:hover{text-decoration:underline}",
      // ---- About link (top-right of the panel body) ----
      ".dcyc-abouthdr{display:flex;justify-content:flex-end;margin:-2px 0 0}",
      ".dcyc-about-link{font-size:11px;color:#2563eb;text-decoration:none;white-space:nowrap}",
      ".dcyc-about-link:hover{text-decoration:underline}",
      // ---- compact pass: tighter heights so more of the cycle fits a narrow panel.
      //      High-level point per row; click a row to reveal its detail. ----
      ".dcyc-top{padding:7px 10px 8px;gap:5px}",
      ".dcyc-current{font-size:11.5px}",
      ".dcyc-controls{gap:6px}",
      ".dcyc-btn{padding:4px 9px;font-size:12px}",
      ".dcyc-btn-sm{padding:2px 8px;font-size:11.5px}",
      ".dcyc-status{margin:1px 0 7px}",
      ".dcyc-statusline{padding:6px 10px;font-size:12.5px}",
      ".dcyc-bucket{margin:0 0 7px}",
      ".dcyc-bucket-h{padding:6px 10px}",
      ".dcyc-bucket>.dcyc-fitem{padding:6px 10px}",
      ".dcyc-grouprow{padding:5px 10px;font-size:12px}",
      ".dcyc-gcount{min-width:20px}",
      ".dcyc-gdesc{padding:0 10px 6px 38px}",
      ".dcyc-gtargets{padding:2px 10px 7px 38px}",
      ".dcyc-ftarget{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}",
      ".dcyc-bucket-foot{padding:7px 10px}",
      ".dcyc-details{margin:2px 0 6px}",
      ".dcyc-details-h{padding:6px 10px}",
      ".dcyc-factions{margin-top:5px}",
      // ---- redesign: state strip · who-icons · unified Next · steer ----
      ".dcyc-ic{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;display:block}",
      ".dcyc-strip-wrap{margin:9px 0 2px}",
      ".dcyc-strip{display:flex;align-items:center;gap:0}",
      ".dcyc-stage{flex:1;position:relative;height:12px;display:flex;align-items:center;cursor:pointer}",
      ".dcyc-stage .dcyc-seg{height:4px;width:100%;background:var(--viv-border,#e2e8f0);border-radius:2px}",
      ".dcyc-stage.done .dcyc-seg{background:#16a34a}",
      ".dcyc-stage.att .dcyc-seg{background:#dc2626}",
      ".dcyc-stage.now .dcyc-seg{background:#2563eb}",
      ".dcyc-stage .dcyc-pt{position:absolute;left:50%;transform:translateX(-50%);top:1px;width:10px;height:10px;border-radius:50%;background:var(--viv-bg,#fff);border:2px solid var(--viv-border,#cbd5e1)}",
      ".dcyc-stage.done .dcyc-pt{border-color:#16a34a;background:#16a34a}",
      ".dcyc-stage.att .dcyc-pt{border-color:#dc2626;background:#dc2626}",
      ".dcyc-stage.now .dcyc-pt{border-color:#2563eb;background:#2563eb;box-shadow:0 0 0 3px rgba(37,99,235,.18)}",
      ".dcyc-stage.sel .dcyc-pt{box-shadow:0 0 0 3px rgba(37,99,235,.25)}",
      ".dcyc-stage:hover .dcyc-pt{border-color:#2563eb}",
      ".dcyc-strip-now{margin-top:9px;font-size:11.5px;color:var(--viv-fg-muted,#667);display:flex;align-items:center;gap:6px;flex-wrap:wrap}",
      ".dcyc-strip-now b{color:var(--viv-fg,#223);font-weight:650}",
      ".dcyc-strip-sep{color:var(--viv-faint,#aab)}",
      ".dcyc-stage-pop{margin-top:8px;font-size:11.5px;color:var(--viv-fg-muted,#667);background:var(--viv-bg-alt,#f7f8fa);border:1px solid var(--viv-border,#e2e8f0);border-radius:9px;padding:0 9px 8px;line-height:1.4;max-height:42vh;overflow:auto;position:relative}",
      ".dcyc-stage-pop-h{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:8px;font-size:10px;letter-spacing:.05em;text-transform:uppercase;color:var(--viv-fg-muted,#9aa3af);margin:0 -9px 6px;padding:8px 9px;background:var(--viv-bg-alt,#f7f8fa);border-bottom:1px solid var(--viv-border,#eef1f5)}",
      ".dcyc-stage-pop-x{margin-left:auto;border:1px solid var(--viv-border,#e2e8f0);background:var(--viv-bg,#fff);border-radius:6px;cursor:pointer;font-size:14px;line-height:1;padding:1px 7px 2px;color:var(--viv-fg-muted,#778)}",
      ".dcyc-stage-pop-x:hover{color:var(--viv-fg,#223);border-color:var(--viv-fg-muted,#aab)}",
      ".dcyc-stage-pop .dcyc-node:last-child{margin-bottom:0}",
      ".dcyc-stage-pop b{color:var(--viv-fg,#223)}",
      ".dcyc-stage-pop .fn{font-family:ui-monospace,Menlo,monospace;font-size:10.5px;color:var(--viv-fg-muted,#9aa3af)}",
      ".dcyc-next{border:1px solid var(--viv-border,#e1e3ea);border-radius:11px;overflow:hidden;margin:0 0 8px}",
      ".dcyc-next-h{display:flex;align-items:center;gap:8px;padding:7px 11px;font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--viv-fg-muted,#94a3b8);border-bottom:1px solid var(--viv-border,#eef1f5)}",
      ".dcyc-next-h .n{margin-left:auto;font-weight:650;color:var(--viv-fg-muted,#778)}",
      ".dcyc-next>.dcyc-fitem{margin:0;border:0;border-bottom:1px solid var(--viv-border,#f0f1f5);border-radius:0;background:transparent;padding:6px 10px}",
      ".dcyc-next>.dcyc-fitem.blk{background:rgba(220,38,38,.04)}",
      ".dcyc-next>.dcyc-grouprow{border-bottom:1px solid var(--viv-border,#f0f1f5)}",
      ".dcyc-next>.dcyc-fitem:last-child,.dcyc-next>.dcyc-grouprow:last-child,.dcyc-next>.dcyc-bucket-foot{border-bottom:0}",
      ".dcyc-who{width:20px;flex:none;display:flex;align-items:center;justify-content:center;margin-top:1px}",
      ".dcyc-who-you{color:#b45309}",
      ".dcyc-who-engine{color:#15803d}",
      ".dcyc-next-sub{font-size:10px;letter-spacing:.05em;text-transform:uppercase;color:var(--viv-fg-muted,#9aa3af);padding:6px 11px 2px;background:var(--viv-bg-alt,#fafbfc)}",
      ".dcyc-fctx{font-size:11px;line-height:1.5;color:var(--viv-fg-muted,#64748b);margin:5px 0 3px;padding:6px 9px;border-left:2px solid var(--viv-accent,#6366f1);background:var(--viv-bg-alt,#fafbfc);border-radius:0 6px 6px 0;white-space:pre-wrap;max-height:150px;overflow:auto}",
      ".dcyc-fctx-l{display:block;font-size:9px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--viv-fg-muted,#94a3b8);margin-bottom:3px}",
      ".dcyc-steer{margin:0 0 8px;background:rgba(37,99,235,.05);border:1px solid rgba(37,99,235,.22);border-radius:11px;padding:10px 11px}",
      ".dcyc-steer-h{display:flex;align-items:center;gap:7px;font-size:12px;font-weight:650;color:var(--viv-fg,#223)}",
      ".dcyc-steer-h .dcyc-ic{color:#2563eb}",
      ".dcyc-steer-h .tag{margin-left:auto;font-size:10px;font-weight:600;color:#2563eb;background:var(--viv-bg,#fff);border:1px solid rgba(37,99,235,.3);border-radius:999px;padding:1px 7px}",
      ".dcyc-steer-in{display:flex;gap:7px;margin-top:8px}",
      ".dcyc-steer-in input{flex:1;min-width:0;font:inherit;font-size:12px;padding:6px 9px;border-radius:8px;border:1px solid var(--viv-border,#ccd);background:var(--viv-bg,#fff);color:inherit}",
      ".dcyc-steer-note{font-size:11px;color:var(--viv-fg-muted,#889);margin-top:6px;line-height:1.4}"
    ].join("\n");
    var st = document.createElement("style");
    st.id = "dcyc-style"; st.textContent = css;
    document.head.appendChild(st);
  }

  // ---- body construction --------------------------------------------------
  function buildBody() {
    if (built) return true;
    var body = el(BODY_ID);
    if (!body) return false;
    body.innerHTML =
      '<div class="dcyc-wrap">' +
      '  <div class="dcyc-top">' +
      '    <div class="dcyc-abouthdr">' +
      '      <a class="dcyc-about-link" href="https://vivarium-collective.github.io/discovery-engine/cycle-map.html" target="_blank" rel="noopener" title="About the discovery cycle — open the interactive cycle map"><svg class="dcyc-ic" viewBox="0 0 24 24" style="width:13px;height:13px;display:inline;vertical-align:-2px"><circle cx="12" cy="12" r="9"/><path d="M12 16v-4"/><path d="M12 8h.01"/></svg> About the cycle ↗</a>' +
      '    </div>' +
      '    <div class="dcyc-current" id="dcyc-current"></div>' +
      '    <div class="dcyc-controls">' +
      '      <select id="dcyc-inv"><option value="">Loading…</option></select>' +
      '      <button id="dcyc-run" class="dcyc-btn dcyc-btn-primary" disabled title="Re-derive the cycle from the current files — read-only, changes nothing">Analyze</button>' +
      '      <button id="dcyc-run-cont" class="dcyc-btn" disabled title="Do the queued work in a sandboxed copy — never touches your real files">Advance ▸</button>' +
      '      <button id="dcyc-apply" class="dcyc-btn" disabled title="Write the cycle\'s findings back to the real investigation + studies (verdicts, edges, cycle-state), committed to git">Apply ▸</button>' +
      '    </div>' +
      '    <div id="dcyc-strip" class="dcyc-strip-wrap" hidden></div>' +
      '    <div id="dcyc-status" class="dcyc-status"></div>' +
      '  </div>' +
      '  <div id="dcyc-graph" class="dcyc-graph"><p class="empty-state">Load an investigation to see its cycle.</p></div>' +
      '</div>';
    var sel = el("dcyc-inv");
    if (sel) sel.addEventListener("change", function () { onPick(sel.value, true, true); });
    var r = el("dcyc-run"); if (r) r.addEventListener("click", runCycle);
    var rc = el("dcyc-run-cont"); if (rc) rc.addEventListener("click", runContinuous);
    var ap = el("dcyc-apply"); if (ap) ap.addEventListener("click", applyCycle);
    built = true;
    return true;
  }

  function setStatus(m) { var s = el("dcyc-status"); if (s) s.textContent = m || ""; }

  // ---- coordination with the loaded investigation -------------------------
  function currentSlug() {
    try { return global._currentIsetSlug || ""; } catch (e) { return ""; }
  }
  function currentTitle(slug) {
    // prefer the SPA's loaded investigation data, fall back to the picker labels
    try {
      var d = global._currentIsetData || global._currentIset;
      if (d && (d.title || d.name)) return d.title || d.name;
    } catch (e) { /* ignore */ }
    var sel = el("dcyc-inv");
    if (sel) for (var i = 0; i < sel.options.length; i++)
      if (sel.options[i].value === slug) return sel.options[i].textContent;
    return slug;
  }

  function syncCurrent() {
    var box = el("dcyc-current");
    if (!box) return;
    if (isSnapshot()) { renderSnapshotNote(); return; }
    var cur = currentSlug();
    S.current = cur;
    // Prefer the investigation PICKED in the panel — that's the cycle in view.
    if (S.slug) {
      box.innerHTML = 'Cycle: <b>' + esc(currentTitle(S.slug)) + "</b> " +
        '<a href="#" id="dcyc-switch-link" class="dcyc-switch-link" title="Show this investigation (its graph) in the main window">show in main ▸</a>';
      var sl = el("dcyc-switch-link");
      if (sl) sl.addEventListener("click", function (ev) { ev.preventDefault(); switchToInvestigation(); });
      return;
    }
    if (!cur) { box.innerHTML = '<span>Pick an investigation to run its cycle.</span>'; return; }
    box.innerHTML = 'Open in workbench: <b>' + esc(currentTitle(cur)) + "</b> " +
      '<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" id="dcyc-load-current">Load into cycle ▸</button>';
    var b = el("dcyc-load-current");
    if (b) b.addEventListener("click", loadCurrent);
  }

  function loadCurrent() {
    var cur = currentSlug();
    if (!cur) { setStatus("No investigation is open in the workbench."); return; }
    var sel = el("dcyc-inv");
    if (sel && !Array.prototype.some.call(sel.options, function (o) { return o.value === cur; })) {
      // not in the runnable list (e.g. a study row) — add it so it's selectable
      var o = document.createElement("option");
      o.value = cur; o.textContent = currentTitle(cur);
      sel.appendChild(o);
    }
    if (sel) sel.value = cur;
    onPick(cur, false);
    runCycle();   // one click → load + run
  }

  // ---- read-only snapshot ------------------------------------------------
  // The cycle is interactive (it runs a live sandbox + writes back on Apply), so a
  // published static bundle has no backend to drive it. Rather than let the picker
  // 404 into "(failed to load)" with dead buttons, show an informative read-only note
  // naming the open investigation + how to run the cycle for real.
  function renderSnapshotNote() {
    var sel = el("dcyc-inv");
    if (sel) { sel.innerHTML = '<option value="">Live workbench only</option>'; sel.disabled = true; }
    ["dcyc-run", "dcyc-run-cont", "dcyc-apply"].forEach(function (id) {
      var b = el(id); if (b) b.disabled = true;
    });
    var sbx = el("dcyc-strip"); if (sbx) { sbx.hidden = true; sbx.innerHTML = ""; }
    var cur = currentSlug();
    var box = el("dcyc-current");
    if (box) box.innerHTML = cur
      ? 'Investigation: <b>' + esc(currentTitle(cur)) + "</b>"
      : "<span>Open an investigation to see which cycle would run.</span>";
    var g = el("dcyc-graph");
    if (g) g.innerHTML =
      '<div class="empty-state" style="text-align:left;line-height:1.5">' +
      "<p><b>The discovery cycle is interactive.</b></p>" +
      '<p class="muted">It runs the investigation\'s build → simulate → compare → score → steer ' +
      "loop in a live sandbox, proposes the next experiments, and (on Apply) writes verdicts and " +
      "edges back to the studies — so it works in the running workbench, not in this read-only snapshot.</p>" +
      '<p class="muted">Run the workbench locally on this workspace to load ' +
      (cur ? "“" + esc(currentTitle(cur)) + "”" : "an investigation") +
      " into the cycle and Run / Advance / Apply it.</p>" +
      '<p><a href="https://github.com/vivarium-collective/vivarium-workbench" target="_blank" rel="noopener">Get vivarium-workbench →</a></p>' +
      "</div>";
  }

  // ---- data ---------------------------------------------------------------
  function loadInvestigations() {
    var sel = el("dcyc-inv");
    if (!sel) return Promise.resolve();
    if (isSnapshot()) { renderSnapshotNote(); return Promise.resolve(); }
    return getJSON("/api/discovery-cycle-investigations").then(function (j) {
      var rows = (j && j.investigations) || [];
      if (!rows.length) {
        sel.innerHTML = '<option value="">(no cycle-runnable investigations)</option>';
      } else {
        sel.innerHTML = '<option value="">Choose an investigation…</option>' +
          rows.map(function (r) {
            return '<option value="' + esc(r.slug) + '">' + esc(r.title || r.slug) + "</option>";
          }).join("");
      }
      // restore: last-used slug, else the one open in the workbench
      var want = lsGet(K_SLUG, "") || currentSlug();
      if (want && Array.prototype.some.call(sel.options, function (o) { return o.value === want; })) {
        sel.value = want; onPick(want, false, true);
      } else {
        syncCurrent();
      }
    }).catch(function () {
      sel.innerHTML = '<option value="">(failed to load)</option>';
    });
  }

  // Show the panel's selected investigation in the MAIN window (its investigation
  // graph), so you can move freely between the graph and the cycle on the same
  // investigation without re-picking it in the switcher.
  function switchToInvestigation() {
    var slug = S.slug || (el("dcyc-inv") && el("dcyc-inv").value) || "";
    if (!slug) return;
    try {
      // Enter the investigation through the SAME canonical entry the rest of the
      // SPA uses — _showInvestigationWorkspace switches the main view INTO the
      // investigation workspace (hides the investigations list, sizes + renders
      // the detail + graph via _renderInvestigationDetailInto). Calling the
      // retired _openInvestigationDetail directly instead left the list chrome up
      // and painted into a hidden container — a mixed view with a blank graph.
      if (typeof window._showInvestigationWorkspace === "function") {
        window._showInvestigationWorkspace(slug);
        setStatus("Showing “" + currentTitle(slug) + "” in the main window.");
      } else if (typeof window._openInvestigationDetail === "function") {
        window._openInvestigationDetail(slug);
        setStatus("Showing “" + currentTitle(slug) + "” in the main window.");
      }
    } catch (e) { /* ignore */ }
  }

  function onPick(slug, resetView, autorun) {
    S.slug = slug || "";
    lsSet(K_SLUG, S.slug);
    el("dcyc-run").disabled = !S.slug;
    el("dcyc-run-cont").disabled = !S.slug;
    var ap = el("dcyc-apply"); if (ap) ap.disabled = true;   // re-enabled after a run
    S.applyReport = null; S.detailsOpen = false; S.genOpen = {};
    S.statusOpen = false; S.bucketOpen = { you: true, engine: true };
    setStatus("");
    syncCurrent();
    if (!S.slug) {
      S.steps = []; S.byId = {}; S.stageSel = null;
      var sb = el("dcyc-strip"); if (sb) { sb.hidden = true; sb.innerHTML = ""; }
      el("dcyc-graph").innerHTML = '<p class="empty-state">Pick an investigation to see its cycle.</p>';
      return;
    }
    if (autorun) {
      // Land straight in the analyzed view — the cycle projection is read-only and fast
      // (~0.1s), so a viewer who opens or switches investigations sees the real stages,
      // frontier and decisions immediately, not a bare "not analyzed yet" state they'd
      // have to know to click Analyze out of.
      S.steps = []; S.byId = {}; S.open = {}; S.stageSel = null;
      runCycle();
      return;
    }
    if (resetView || !S.steps.length) {
      S.steps = []; S.byId = {}; S.open = {};
      getJSON("/api/discovery-cycle-steps").then(function (j) {
        if (!j || j.available === false) {
          el("dcyc-graph").innerHTML = '<p class="empty-state">The discovery engine is not available in this workspace.</p>';
          el("dcyc-run").disabled = true; el("dcyc-run-cont").disabled = true;
          return;
        }
        setTrace({ steps: (j.steps || []).map(function (s) {
          return Object.assign({}, s, { status: "pending", summary: "not run yet", duration_ms: null });
        }) });
      });
    }
  }

  function setTrace(trace) {
    S.steps = (trace && trace.steps) || [];
    if (trace && "summary" in trace) S.summary = trace.summary || null;
    S.byId = {};
    S.steps.forEach(function (s) { S.byId[s.id] = s; });
    renderGraph();
    loadDelta();
    loadEngineActivity();
    loadGenRequests();
  }


  // "What changed this cycle": the engine's discovery_delta vs the persisted
  // evaluation snapshot (GET /api/discovery-delta/{slug}). Live-only.
  function isSnapshot() { return ((global.__DASH_CONFIG__ || {}).mode) === "snapshot"; }
  function loadDelta() {
    if (isSnapshot() || !S.slug) { S.delta = null; return; }
    var slug = S.slug;
    getJSON("/api/discovery-delta/" + encodeURIComponent(slug)).then(function (d) {
      if (slug !== S.slug) return;
      S.delta = d && d.available ? d : null;
      renderGraph();
    }).catch(function () { /* optional surface */ });
  }
  function deltaHtml() {
    var d = S.delta;
    if (!d) return "";
    var p = d.proposals || {};
    var n = function (a) { return (a || []).length; };
    if (d.unchanged) {
      return '<div class="dcyc-banner dcyc-bn-open"><div class="dcyc-bn-h">What changed this cycle</div>' +
        '<div class="dcyc-bn-sub">' + (d.first_cycle ? "No prior snapshot yet (first cycle) — no change to report." : "No change since last cycle.") + "</div></div>";
    }
    var chips = [
      n(d.added_or_qualified) + " added/qualified", n(d.gated) + " gated",
      n(p.evaluated) + " proposals evaluated", n(d.regressions) + " regressions"
    ].map(function (t) { return '<span class="dcyc-chip">' + esc(t) + "</span>"; }).join(" ");
    var names = (d.changed || []).map(function (c) {
      return esc(c.study) + ": " + esc(c.from) + " → " + esc(c.to);
    }).concat((d.new_model_versions || []).map(function (m) { return "new model " + esc(m); }));
    return '<div class="dcyc-banner dcyc-bn-open"><div class="dcyc-bn-h">What changed this cycle</div>' +
      '<div class="dcyc-bn-sub">' + chips + "</div>" +
      (names.length ? '<div class="dcyc-bn-sub">' + names.join(" · ") + "</div>" : "") + "</div>";
  }
  document.addEventListener("viv:discovery-changed", function () { if (S.slug) { loadDelta(); loadEngineActivity(); } });

  // Engine closed-loop HISTORY (GET /api/engine-activity/{slug}) — the decision
  // trail (why each gated op ran) + the discovery pipeline (candidate→promoted).
  // Complements the frontier inspector (what's next) with what the engine DID /
  // FOUND. Live-only; an optional surface (never blocks the panel).
  function loadEngineActivity() {
    if (isSnapshot() || !S.slug) { S.engineActivity = null; return; }
    var slug = S.slug;
    getJSON("/api/engine-activity/" + encodeURIComponent(slug)).then(function (d) {
      if (slug !== S.slug) return;
      S.engineActivity = d && d.available ? d : null;
      renderGraph();
    }).catch(function () { /* optional surface */ });
  }
  function engineActivityHtml() {
    var a = S.engineActivity;
    if (!a) return "";
    var decs = a.decisions || [], discs = a.discoveries || [];
    if (!decs.length && !discs.length) return "";
    var html = "";
    if (decs.length) {
      var rows = decs.slice(0, 12).map(function (r) {
        var head = esc(r.consequence || r.target || "decision");
        var tgt = r.target ? ' <span class="dcyc-gtone">· ' + esc(r.target) + "</span>" : "";
        var why = r.rationale ? '<div class="dcyc-ftarget">' + esc(r.rationale) + "</div>" : "";
        return '<div class="dcyc-fitem"><div class="dcyc-fbody"><div class="dcyc-fkind">' +
          head + tgt + "</div>" + why + "</div></div>";
      }).join("");
      var more = a.decisions_total > 12 ? ' <span class="dcyc-gtone">(' + a.decisions_total + " total)</span>" : "";
      html += '<div class="dcyc-sub-h">Engine decisions' + more + "</div>" + rows;
    }
    if (discs.length) {
      var c = a.discovery_counts || {};
      var chips = ["promoted", "candidate", "held"].filter(function (k) { return c[k]; }).map(function (k) {
        return '<span class="dcyc-fchip ' + (k === "promoted" ? "run" : "") + '">' + c[k] + " " + k + "</span>";
      }).join(" ");
      var items = discs.slice(0, 10).map(function (d) {
        var ph = d.phase ? '<span class="dcyc-fchip ' + (d.phase === "promoted" ? "run" : "") + '">' + esc(d.phase) + "</span>" : "";
        return '<div class="dcyc-fitem"><div class="dcyc-fbody"><div class="dcyc-fkind">' +
          esc(d.label || d.id || "discovery") + '</div><div class="dcyc-fchips">' + ph + "</div></div></div>";
      }).join("");
      html += '<div class="dcyc-sub-h">Discoveries ' + chips + "</div>" + items;
    }
    return html;
  }

  // Viz-appropriateness: census line + the opt-in toggle for the `viz_untied` rollout flag.
  function vizApprHtml() {
    var m = S.summary;
    if (!m || m.viz_untied_enabled == null) return "";
    var va = m.viz_appropriateness || {};
    var parts = [];
    if (va.misplaced) parts.push(va.misplaced + " misplaced");
    if (va.duplicated) parts.push(va.duplicated + " duplicated");
    if (va.untied_surfaced && va.untied) parts.push(va.untied + " untied");
    var census = parts.length ? parts.join(" · ") : "no issues";
    var na = va.not_assessed ? " · " + va.not_assessed + " not assessed" : "";
    return '<div class="dcyc-bn-sub" id="dcyc-viz-appr">Figure appropriateness: ' + esc(census + na) +
      ' <label title="Surface figures that are not tied to any observable (rollout flag cycle_flags.viz_untied)">' +
      '<input type="checkbox" id="dcyc-untied-toggle"' + (m.viz_untied_enabled ? " checked" : "") +
      "> flag untied figures</label></div>";
  }

  function toggleUntied(enabled) {
    if (!S.slug || S.busy) return;
    S.busy = true; setStatus((enabled ? "Enabling" : "Disabling") + " untied-figure flagging…");
    postJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/toggle-untied", { enabled: !!enabled })
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after);
        setStatus(j.ok ? ("Untied-figure flagging " + (j.enabled ? "on." : "off.")) : (j.detail || "Toggle failed."));
      }).catch(function () { setStatus("Toggle request failed."); })
      .finally(function () { S.busy = false; });
  }

  // Items the engine is tracking but that don't block closure and aren't a move to
  // make now — a secondary, collapsed disclosure (the open/closed standing itself is
  // shown on the cycle strip above, so it isn't repeated here).
  function statusLineHtml(tracked) {
    var hasTracked = !!(tracked && tracked.length);
    if (!hasTracked) return "";
    var open = !!S.statusOpen;
    var body = open
      ? ('<div class="dcyc-status-body">' +
         tracked.map(function (it) { return fitemHtml(it); }).join("") + "</div>")
      : "";
    return '<div class="dcyc-status' + (open ? " exp" : "") + '">' +
      '<div class="dcyc-statusline dcyc-statusline-nav" id="dcyc-status-h">' +
      '<span class="dcyc-sl-head">Tracked · non-blocking</span>' +
      '<span class="dcyc-bcount">' + tracked.length + "</span>" +
      '<span class="dcyc-caret">' + (open ? "▾" : "▸") + "</span></div>" + body + "</div>";
  }

  // ---- the two action buckets --------------------------------------------
  // The frontier + the typed generation requests are one question — "what now?" —
  // so we show ONE prioritized to-do split into "Needs you" (human decisions /
  // reviews) and "The engine can do these" (auto / runnable), instead of three
  // parallel lists. Each actionable frontier item is rendered by the same
  // fitemHtml used before (all its buttons + inline forms are preserved); the
  // generation requests are grouped by kind so the repetitive ones collapse.

  // who-badge icons: a human outline (needs you) vs a processor outline (the engine).
  var WHO_SVG = {
    you: '<svg class="dcyc-ic" viewBox="0 0 24 24"><circle cx="12" cy="8" r="3.2"/><path d="M5.5 19a6.5 6.5 0 0 1 13 0"/></svg>',
    engine: '<svg class="dcyc-ic" viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="1.5"/><path d="M10 3v2M14 3v2M10 19v2M14 19v2M3 10h2M3 14h2M19 10h2M19 14h2"/></svg>',
  };
  function whoBadge(who) {
    if (who !== "you" && who !== "engine") return "";  // ignore stray args (e.g. a map index)
    return '<span class="dcyc-who dcyc-who-' + who + '" title="' +
      (who === "you" ? "Needs you" : "The engine can do this") + '">' + WHO_SVG[who] + "</span>";
  }

  var KIND_LABELS = {
    author_tests: "author behaviour tests",
    interpret_finding: "write the claim line",
    resolve_decision: "resolve a decision",
    author_viz: "author a figure",
    propose_viz: "propose a figure",
    build_model: "build a model mechanism",
    seed: "seed a follow-up study",
    // Engine generation-kind + frontier-kind vocabulary (keep in sync with
    // discovery_engine.phases.generation.KINDS + projection.engine._PRIORITY).
    propose_study: "propose a study",
    acquire_model: "acquire / build a model",
    explain: "write the explanation",
    visualize: "render a figure",
    hypothesize: "author a hypothesis",
    critique: "author a critique",
    coverage_gap: "probe an unasked dimension",
  };
  function kindLabel(k) { return KIND_LABELS[k] || String(k == null ? "" : k).replace(/_/g, " "); }

  // Generation-request kinds whose `target` is a study slug (so it can be opened
  // directly), and which tab of that study to land on. resolve_decision's target
  // is free-text decision prose, not a slug — it navigates to the investigation.
  var KIND_STUDY_TAB = {
    author_tests: "tests",
    interpret_finding: "overview",
    critique: "conclusions",
    explain: "overview",
    hypothesize: "overview",
    acquire_model: "model",
    visualize: "visualizations",
    author_viz: "visualizations",
    propose_viz: "visualizations",
    seed: "overview",
    build_model: "overview",
  };
  function studyTabFor(kind) { return KIND_STUDY_TAB[kind] || "overview"; }
  function isStudyKind(kind) { return Object.prototype.hasOwnProperty.call(KIND_STUDY_TAB, kind); }
  // Where a generation-request row navigates, decided by the target's SHAPE (robust
  // to new kinds): a clean slug → that study; "investigation" → the investigation;
  // a free-text decision (resolve_decision, or any prose target) → the Decisions tab.
  function isSlug(s) { return /^[a-z0-9][a-z0-9_-]*$/.test(s || ""); }
  // A claim/finding target is "claim:<study-slug>" — strip the prefix to its study.
  function claimToStudy(t) { return String(t == null ? "" : t).replace(/^claim:/, ""); }
  function targetNav(kind, t) {
    if (kind === "resolve_decision") return { decide: true };
    var slug = claimToStudy(t);
    if (slug === "investigation") return { inv: true };
    if (isSlug(slug)) return { study: slug, tab: studyTabFor(kind) };
    return { decide: true };
  }

  // One line saying what the act does, so a row isn't just a jargon label.
  var KIND_DESC = {
    author_tests: "Generate the behaviour tests that check each study's claim against its runs.",
    interpret_finding: "Write the one-line claim that states what each study found.",
    resolve_decision: "A choice the cycle is waiting on — open it to decide.",
    author_viz: "Author the figure each study still needs.",
    propose_viz: "Propose a figure for each study.",
    seed: "Seed a follow-up study the cycle proposed.",
    build_model: "Build the model mechanism each study needs.",
  };

  // Which bucket a frontier item belongs in: a human action, engine-runnable, or
  // just tracked (no action — informational, shown in Details).
  function bucketOf(it) {
    // Runnable, non-human work the engine can do (render a figure, build a gap) is
    // the engine's — even when it also offers a manual Build button.
    if ((it.buildable || it.buildable_gap) && !it.human && !it.decision && !it.resolvable) return "engine";
    if (it.decision || it.acceptable || it.acceptable_gap || it.declarable || it.resolvable || it.human) return "you";
    if (it.buildable || it.buildable_gap) return "engine";
    return "tracked";
  }
  function partitionFrontier() {
    var fr = (S.summary && S.summary.frontier) || [];
    var out = { you: [], engine: [], tracked: [] };
    fr.forEach(function (it) { out[bucketOf(it)].push(it); });
    ["you", "engine", "tracked"].forEach(function (k) {
      out[k].sort(function (a, b) { return (b.priority || 0) - (a.priority || 0); });
    });
    return out;
  }
  function genReqs(gate) {
    return (((S.genRequests && S.genRequests.requests) || [])
      .filter(function (r) { return r.gate === gate; }));
  }
  function groupReqs(reqs) {
    var by = {};
    reqs.forEach(function (r) { (by[r.kind || "other"] || (by[r.kind || "other"] = [])).push(r.target); });
    return Object.keys(by).map(function (k) {
      return { kind: k, label: kindLabel(k), count: by[k].length, targets: by[k] };
    }).sort(function (a, b) { return b.count - a.count; });
  }
  // A grouped generation-request row: "9 · write the claim line" + a line saying
  // what it does, with each target a link that jumps to that study (or, for a
  // decision, to the investigation's Decisions tab). A single-target group is one
  // clickable row that navigates straight there.
  function genTargetLink(kind, t) {
    var nav = targetNav(kind, t);
    if (nav.inv) return '<button class="dcyc-gtarget-link" data-geninv="1">' + esc(t) + " ▸</button>";
    if (nav.study) {
      return '<button class="dcyc-gtarget-link" data-genstudy="' + esc(nav.study) +
        '" data-gentab="' + esc(nav.tab) + '">' + esc(t) + " ▸</button>";
    }
    return '<button class="dcyc-gtarget-link" data-gendecide="' + esc(t) + '">' +
      esc(String(t).slice(0, 90)) + (String(t).length > 90 ? "…" : "") + " ▸</button>";
  }
  function genGroupHtml(gp, gate, who) {
    var key = gate + ":" + gp.kind;
    var desc = KIND_DESC[gp.kind];
    var descLine = desc ? '<div class="dcyc-gdesc">' + esc(desc) + "</div>" : "";
    var badge = whoBadge(who);
    // single target → the whole row navigates straight to it
    if (gp.count === 1) {
      var t0 = gp.targets[0];
      var nv = targetNav(gp.kind, t0);
      var nav = nv.inv ? 'data-geninv="1"'
        : (nv.study ? ('data-genstudy="' + esc(nv.study) + '" data-gentab="' + esc(nv.tab) + '"')
          : ('data-gendecide="' + esc(t0) + '"'));
      var tone = nv.decide
        ? esc(String(t0).slice(0, 64)) + (String(t0).length > 64 ? "…" : "")
        : esc(t0);
      return '<div class="dcyc-grouprow dcyc-grouprow-nav" ' + nav +
        (desc ? ' title="' + esc(desc) + '"' : "") + '>' + badge +
        '<span class="dcyc-gcount">1</span>' +
        '<span class="dcyc-glabel">' + esc(gp.label) + '<span class="dcyc-gtone"> · ' + tone + "</span></span>" +
        '<span class="dcyc-caret dcyc-go">▸</span></div>';
    }
    var open = !!(S.genOpen && S.genOpen[key]);
    var head = '<div class="dcyc-grouprow" data-gengroup="' + esc(key) + '"' +
      (desc ? ' title="' + esc(desc) + '"' : "") + '>' + badge +
      '<span class="dcyc-gcount">' + gp.count + "</span>" +
      '<span class="dcyc-glabel">' + esc(gp.label) + "</span>" +
      '<span class="dcyc-caret">' + (open ? "▾" : "▸") + "</span></div>";
    var list = open
      ? '<ul class="dcyc-gtargets">' + gp.targets.map(function (t) {
          return "<li>" + genTargetLink(gp.kind, t) + "</li>";
        }).join("") + "</ul>"
      : "";
    // description only when the group is expanded — keeps each row one line tall
    return head + (open ? (descLine + list) : "");
  }

  // One ranked "Next" list — the human to-dos and the engine's auto moves in a
  // single surface, each row carrying a who-badge (you / engine) instead of living
  // in two separate boxes. You-rows lead (they gate progress); the engine's rows
  // follow with the inline Advance that runs them in a sandbox.
  function nextHtml(P, reviewReqs, autoReqs) {
    var youRows = P.you.map(function (it) { return fitemHtml(it, "you"); }).join("") +
      groupReqs(reviewReqs).map(function (gp) { return genGroupHtml(gp, "review", "you"); }).join("");
    var engRows = P.engine.map(function (it) { return fitemHtml(it, "engine"); }).join("") +
      groupReqs(autoReqs).map(function (gp) { return genGroupHtml(gp, "auto", "engine"); }).join("");
    var total = P.you.length + reviewReqs.length + P.engine.length + autoReqs.length;
    if (!youRows && !engRows) {
      if (!S.summary) return "";
      // Closed vs merely-quiet read very differently to a viewer: a closed cycle is a
      // finished result, not an empty panel. Say which.
      var msg = S.summary.closed
        ? '<span class="dcyc-ok">✓ Cycle closed.</span> Every claim is settled and nothing is on the frontier — this investigation is complete.'
        : "Nothing actionable on the frontier right now — the investigation is up to date. Run <b>Advance</b> or edit a study to open new moves.";
      return '<div class="dcyc-next"><div class="dcyc-next-h">Next <span class="n">0</span></div>' +
        '<div class="dcyc-empty-bucket">' + msg + "</div></div>";
    }
    var foot = engRows
      ? ('<div class="dcyc-bucket-foot"><button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-adv="1">Advance ▸</button>' +
         '<span class="dcyc-note-inline">runs the engine\'s moves in a sandbox — never touches your files</span></div>')
      : "";
    return '<div class="dcyc-next"><div class="dcyc-next-h">Next ' +
      '<span class="n">' + total + " move" + (total === 1 ? "" : "s") + "</span></div>" +
      youRows + engRows + foot + "</div>";
  }

  // (The per-phase step trace now lives in the cycle strip — click a stage to see
  // what runs there. It is no longer duplicated in Details.)

  // Everything the buckets don't need up front: what changed, the raw generation
  // requests (scores + autonomy presets), tracked/non-actionable frontier items,
  // the figure-appropriateness toggle, and the full step trace. Collapsed by default.
  function detailsHtml() {
    var hasAny = (S.delta || S.engineActivity || S.genRequests || S.steps.length ||
      (S.summary && S.summary.viz_untied_enabled != null));
    if (!hasAny) return "";
    var open = !!S.detailsOpen;
    var inner = open ? (
      deltaHtml() +
      engineActivityHtml() +
      requestsHtml() +
      (S.summary && S.summary.viz_untied_enabled != null ? ('<div class="dcyc-sub-h">Figures</div>' + vizApprHtml()) : "")
    ) : "";
    return '<div class="dcyc-details' + (open ? " exp" : "") + '">' +
      '<div class="dcyc-details-h" id="dcyc-details-h"><span class="dcyc-caret">' + (open ? "▾" : "▸") +
      '</span> Details <span class="dcyc-note-inline">what changed · scores · gates</span></div>' +
      (open ? ('<div class="dcyc-details-body">' + inner + "</div>") : "") + "</div>";
  }

  // The gate inspector: every open item on the engine's frontier, split into the
  // gates that BLOCK closure vs the ones merely tracked, each showing what it is,
  // what it's waiting on, which studies it points at (jump-in links), and — for
  // decisions — the controls to decide it here or let the AI steer it.
  function fitemHtml(it, who) {
    // The engine's op/consequence/human/runnable chips are omitted — the bucket
    // ("Needs you" vs "The engine can do these") already says which, and a
    // blocking item keeps its red border, so the chips were just noise.
    // jump-in links to the studies this gate points at
    var links = (it.studies || []).map(function (s) {
      return '<button class="dcyc-btn dcyc-btn-sm dcyc-flink" data-study="' + esc(s.slug) +
        '" data-tab="' + esc(s.tab || "overview") + '" title="Open ' + esc(s.slug) +
        " · " + esc(s.tab || "overview") + '">Open ' + esc(s.label) + " ▸</button>";
    }).join("");
    // decide / resolve / AI-steer controls
    var acts = [];
    if (it.decision) {
      acts.push('<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-decide="' +
        esc(it.target) + '" data-kind="' + esc(it.kind) + '">Decide…</button>');
      acts.push('<button class="dcyc-btn dcyc-btn-sm" data-steer="' + esc(it.target) +
        '" title="Steer this decision with the AI assistant (opens the chat)">AI steer</button>');
    } else if (it.resolvable && !/^viz_/.test(it.kind || "")) {
      acts.push('<button class="dcyc-btn dcyc-btn-sm" data-decide="' + esc(it.target) +
        '" data-kind="' + esc(it.kind) + '">Resolve…</button>');
    }
    if (it.buildable) {
      acts.push('<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-build="' +
        esc(it.target) + '" title="Render this figure now (in-process)">Build ▸</button>');
    } else if (it.declarable) {
      acts.push('<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-fix="' +
        esc(it.target) + '" title="Declare an address / render recipe for this figure">Apply fix ▸</button>');
    }
    if (it.acceptable) {
      acts.push('<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-vp-accept="' +
        esc(it.target) + '" title="Declare this visualization (rationale required)">Accept ▸</button>');
      acts.push('<button class="dcyc-btn dcyc-btn-sm" data-vp-reject="' +
        esc(it.target) + '" title="Reject this proposal (terminal; rationale required)">Reject ▸</button>');
    }
    if (it.acceptable_gap) {
      acts.push('<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-cg-accept="' +
        esc(it.target) + '" title="Accept this capability gap — authorizes a build (rationale required)">Accept ▸</button>');
      acts.push('<button class="dcyc-btn dcyc-btn-sm" data-cg-reject="' +
        esc(it.target) + '" title="Reject this gap (terminal; rationale required)">Reject ▸</button>');
    }
    if (it.buildable_gap) {
      acts.push('<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-cg-build="' +
        esc(it.target) + '" title="Build this mechanism via the workspace build hook">' +
        (it.gap_status === "failed" ? "Retry build ▸" : "Build ▸") + "</button>");
    }
    var desc = it.rationale || it.target || "";
    var form = (S.decideFor === it.target) ? decideFormHtml(it)
      : ((S.fixFor === it.target && it.declarable) ? fixFormHtml(it)
      : ((S.vpFor && S.vpFor.id === it.target && it.acceptable) ? vpFormHtml(it)
      : ((S.cgFor && S.cgFor.id === it.target && it.acceptable_gap) ? cgFormHtml(it) : "")));
    var actionRow = (links || acts.length)
      ? ('<div class="dcyc-factions">' + links + acts.join("") + "</div>") : "";
    return '<div class="dcyc-fitem' + (it.blocking ? " blk" : "") + '">' +
      (who ? whoBadge(who) : '<span class="dcyc-fdot"></span>') +
      '<div class="dcyc-fbody">' +
      '<div class="dcyc-fkind">' + esc(it.kind_label || it.kind || "") + "</div>" +
      (desc ? '<div class="dcyc-ftarget">' + esc(desc) + "</div>" : "") +
      // the authored grounding/evidence behind this item, exposed inline so you can see
      // what it's based on without leaving the panel; study links (above, in actionRow)
      // jump into the study it cites.
      (it.context ? '<div class="dcyc-fctx"><span class="dcyc-fctx-l">grounding</span>' +
        esc(it.context) + "</div>" : "") +
      actionRow + form +
      "</div></div>";
  }

  function fixFormHtml(it) {
    var fx = it.derivable_fix || {};
    return '<div class="dcyc-decide">' +
      '<input class="dcyc-fix-addr" id="dcyc-fix-addr" placeholder="address, e.g. html:viz/name.html" value="' +
      esc(fx.address || "") + '" style="width:100%;margin-bottom:4px">' +
      '<input class="dcyc-fix-render" id="dcyc-fix-render" placeholder="render command (optional), e.g. python viz.py {chart}" ' +
      'value="' + esc(fx.render || "") + '" style="width:100%;margin-bottom:4px">' +
      '<textarea class="dcyc-decide-ta" id="dcyc-fix-why" placeholder="Why this fix (required)"></textarea>' +
      '<div class="dcyc-row-actions">' +
      '<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-fix-save="' + esc(it.target) + '">Apply</button>' +
      '<button class="dcyc-btn dcyc-btn-sm" data-fix-cancel="1">Cancel</button>' +
      "</div></div>";
  }

  function vpFormHtml(it) {
    var accept = S.vpFor.mode === "accept";
    var sug = it.suggested || {};
    var addr = accept
      ? ('<input class="dcyc-fix-addr" id="dcyc-vp-addr" placeholder="' +
         (it.needs_author ? "address (required — no catalog class matches), e.g. local:MyViz"
                          : "address (optional — defaults to the suggested one)") +
         '" value="' + esc(sug.address || "") + '" style="width:100%;margin-bottom:4px">')
      : "";
    return '<div class="dcyc-decide">' + addr +
      '<textarea class="dcyc-decide-ta" id="dcyc-vp-why" placeholder="' +
      (accept ? "Why accept this visualization (required)" : "Why reject this proposal (required)") +
      '"></textarea><div class="dcyc-row-actions">' +
      '<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-vp-save="' + esc(it.target) + '">' +
      (accept ? "Accept" : "Reject") + '</button>' +
      '<button class="dcyc-btn dcyc-btn-sm" data-vp-cancel="1">Cancel</button></div></div>';
  }

  function cgFormHtml(it) {
    var accept = S.cgFor.mode === "accept";
    return '<div class="dcyc-decide">' +
      '<textarea class="dcyc-decide-ta" id="dcyc-cg-why" placeholder="' +
      (accept ? "Why accept this capability gap / authorize building the mechanism (required)"
              : "Why reject this gap (required)") +
      '"></textarea><div class="dcyc-row-actions">' +
      '<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-cg-save="' + esc(it.target) + '">' +
      (accept ? "Accept" : "Reject") + '</button>' +
      '<button class="dcyc-btn dcyc-btn-sm" data-cg-cancel="1">Cancel</button></div></div>';
  }

  function submitVizProposal(id) {
    var mode = S.vpFor && S.vpFor.mode;
    var why = el("dcyc-vp-why"), addr = el("dcyc-vp-addr");
    var rationale = why ? why.value.trim() : "";
    if (!rationale) { setStatus("Enter a rationale."); if (why) why.focus(); return; }
    if (!S.slug || S.busy) return;
    var body = { proposal: id, rationale: rationale };
    if (mode === "accept" && addr && addr.value.trim()) body.address = addr.value.trim();
    S.busy = true; setStatus((mode === "accept" ? "Accepting " : "Rejecting ") + id + "…");
    postJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/" + mode + "-viz-proposal", body)
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (!j.ok) { setStatus(j.detail || "Could not record the decision."); return; }
        S.vpFor = null;
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after);
        var c = j.commit || {};
        setStatus((mode === "accept" ? "Accepted" : "Rejected") + (c.committed ? (" · committed " + c.sha) : "") + ".");
        refreshViews();
      }).catch(function () { setStatus("Request failed."); })
      .finally(function () { S.busy = false; });
  }

  function buildViz(target) {
    if (!S.slug || S.busy) return;
    S.busy = true; setStatus("Rendering " + target + "…");
    postJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/build-viz", { target: target })
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after);
        setStatus(j.ok ? ("Rendered " + target + ".") : ("Build failed: " + (j.detail || "unknown")));
        if (j.ok) refreshViews();
      }).catch(function () { setStatus("Build request failed."); })
      .finally(function () { S.busy = false; });
  }

  function submitCapabilityGap(id) {
    var mode = S.cgFor && S.cgFor.mode;
    var why = el("dcyc-cg-why");
    var rationale = why ? why.value.trim() : "";
    if (!rationale) { setStatus("Enter a rationale."); if (why) why.focus(); return; }
    if (!S.slug || S.busy) return;
    S.busy = true; setStatus((mode === "accept" ? "Accepting " : "Rejecting ") + id + "…");
    postJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/" + mode + "-capability-gap",
      { gap: id, rationale: rationale })
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (!j.ok) { setStatus(j.detail || "Could not record the decision."); return; }
        S.cgFor = null;
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after);
        var c = j.commit || {};
        setStatus((mode === "accept" ? "Accepted — build it next" : "Rejected") +
          (c.committed ? (" · committed " + c.sha) : "") + ".");
        refreshViews();
      }).catch(function () { setStatus("Request failed."); })
      .finally(function () { S.busy = false; });
  }

  function buildCapabilityGap(target) {
    if (!S.slug || S.busy) return;
    S.busy = true; setStatus("Building " + target + "…");
    postJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/build-capability-gap", { gap: target })
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (!j.ok) { setStatus(j.detail || "Build could not start."); return; }
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after);
        setStatus(j.built ? ("Built " + target + " — closes on coverage next cycle.")
          : ("Build outcome: " + (j.status || "needs author") + " — a human must author the mechanism."));
        refreshViews();
      }).catch(function () { setStatus("Build request failed."); })
      .finally(function () { S.busy = false; });
  }

  function submitFix(target) {
    var why = el("dcyc-fix-why"), addr = el("dcyc-fix-addr"), rend = el("dcyc-fix-render");
    var rationale = why ? why.value.trim() : "";
    var declare = {};
    if (addr && addr.value.trim()) declare.address = addr.value.trim();
    if (rend && rend.value.trim()) declare.render = rend.value.trim();
    if (!declare.address && !declare.render) { setStatus("Enter an address or a render command."); return; }
    if (!rationale) { setStatus("Enter a rationale for the fix."); if (why) why.focus(); return; }
    if (!S.slug || S.busy) return;
    S.busy = true; setStatus("Applying fix…");
    postJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/declare-viz",
      { target: target, declare: declare, rationale: rationale })
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (!j.ok) { setStatus(j.detail || "Could not apply the fix."); return; }
        S.fixFor = null;
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after);
        var c = j.commit || {};
        setStatus("Fix applied" + (c.committed ? (" · committed " + c.sha) : "") + ".");
        refreshViews();
      }).catch(function () { setStatus("Declare request failed."); })
      .finally(function () { S.busy = false; });
  }

  function decideFormHtml(it) {
    var ph = it.decision
      ? "Your decision + why — e.g. “Syntrophy is primary (strongest energetic coupling); test commensalism as the main alternative.”"
      : "Why this item is resolved…";
    return '<div class="dcyc-decide">' +
      '<textarea class="dcyc-decide-ta" id="dcyc-decide-ta" placeholder="' + esc(ph) + '"></textarea>' +
      '<div class="dcyc-row-actions">' +
      '<button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-decide-save="' + esc(it.target) +
      '" data-kind="' + esc(it.kind) + '">Record decision</button>' +
      '<button class="dcyc-btn dcyc-btn-sm" data-decide-cancel="1">Cancel</button>' +
      "</div></div>";
  }

  // Typed GenerationRequests the frontier emits (AI-drivable cycle, Phase 1):
  // GET /api/generation-requests/{slug}. Live-only, read-only projection — the
  // engine emits typed generative acts (each gated auto|review) a filler fills.
  function loadGenRequests() {
    if (isSnapshot() || !S.slug) { S.genRequests = null; return; }
    var slug = S.slug;
    getJSON("/api/generation-requests/" + encodeURIComponent(slug)).then(function (d) {
      if (slug !== S.slug) return;
      S.genRequests = (d && d.total != null) ? d : null;
      renderGraph();
    }).catch(function () { /* optional surface */ });
  }
  function requestsHtml() {
    var d = S.genRequests;
    if (!d || !d.total) return "";
    var g = d.by_gate || {};
    var rows = (d.requests || []).map(function (r) {
      var v = (r.value && r.value.score != null) ? " · value " + r.value.score : "";
      var col = r.gate === "auto" ? "#2e7d32" : "#b26a00";
      var gate = '<span style="font-size:11px;font-weight:600;color:' + col + '">[' + esc(r.gate) + "]</span>";
      // The /viva-* skill a filler triggers for this request (engine stamp).
      var skill = r.skill ? ' <span style="font-size:11px;color:#2563eb" title="skill a filler triggers">→ ' + esc(r.skill) + "</span>" : "";
      return '<li style="margin:3px 0">' + gate + ' <code>' + esc(r.kind) + "</code>" + skill + " " + esc(r.target) + v +
        (r.rationale ? '<div style="font-size:12px;opacity:.75;margin-left:16px">' + esc(r.rationale) + "</div>" : "") +
        "</li>";
    }).join("");
    var cur = (d.gates && d.gates.default) || "per-kind";
    var presets = ["all_gated", "propose_review", "free_run"].map(function (name) {
      var on = (d.gates && d.gates.default === name);
      return '<button data-genpreset="' + name + '" style="font-size:11px;margin-right:4px;padding:1px 6px;' +
        (on ? "font-weight:600;" : "") + '">' + esc(name.replace(/_/g, " ")) + "</button>";
    }).join("");
    return '<div class="dcyc-banner dcyc-bn-open"><div class="dcyc-bn-h">Generation requests · ' + d.total +
      ' <span class="dcyc-bn-sub">' + (g.review || 0) + " review · " + (g.auto || 0) + " auto</span></div>" +
      '<div class="dcyc-bn-sub" style="margin:4px 0">Autonomy (' + esc(cur) + "): " + presets + "</div>" +
      '<ul style="list-style:none;padding-left:4px;margin:6px 0 0">' + rows + "</ul></div>";
  }


  // ---- gate-item actions --------------------------------------------------
  function openStudyLink(slug, tab) {
    if (!slug) return;
    try {
      if (typeof global._openStudyEmbeddedNewTab === "function") {
        // Pass tab through as-is (undefined when this isn't a deep-link): a bare
        // study-open should PRESERVE the currently-open study tab, not force
        // "overview". _openStudyEmbeddedNewTab/StudyPanel.open restore the active tab.
        global._openStudyEmbeddedNewTab(slug, tab || undefined);
        setStatus("Opened " + slug + ".");
      } else if (typeof global._openStudyEmbedded === "function") {
        global._openStudyEmbedded(slug);
      } else {
        setStatus("Can't open a study from here (no live workbench).");
      }
    } catch (e) { setStatus("Couldn't open the study."); }
  }

  // A generation-request decision isn't an inline frontier item here — navigate to
  // the investigation's Decisions tab (in the main window), where it's resolved.
  function openDecision() {
    if (!S.slug) return;
    try {
      if (typeof global._openInvestigationDetail === "function") global._openInvestigationDetail(S.slug);
      if (typeof global._aigOpenDecisionsTab === "function") {
        setTimeout(function () { try { global._aigOpenDecisionsTab(); } catch (e) { /* ignore */ } }, 120);
        setStatus("Opened the Decisions tab for “" + currentTitle(S.slug) + "”.");
      } else {
        setStatus("Showing “" + currentTitle(S.slug) + "” in the main window — see its Decisions tab.");
      }
    } catch (e) { setStatus("Couldn't open the decision."); }
  }

  function submitDecision(target, kind) {
    var ta = el("dcyc-decide-ta");
    var rationale = ta ? ta.value.trim() : "";
    if (!rationale) { setStatus("Enter your decision + rationale first."); if (ta) ta.focus(); return; }
    if (!S.slug || S.busy) return;
    S.busy = true; setStatus("Recording decision…");
    postJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/resolve",
      { kind: kind, target: target, rationale: rationale })
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (!j.ok) { setStatus(j.detail || "Could not record the decision."); return; }
        S.decideFor = null;
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after);
        var c = j.commit || {};
        setStatus("Decision recorded" + (c.committed ? (" · committed " + c.sha) : "") + ".");
        refreshViews();
      }).catch(function () { setStatus("Resolve request failed."); })
      .finally(function () { S.busy = false; });
  }

  function findFrontierItem(target) {
    var fr = (S.summary && S.summary.frontier) || [];
    for (var i = 0; i < fr.length; i++) if (fr[i].target === target) return fr[i];
    return null;
  }

  // The built-in AI assistant is "ready" when the chat extra is installed, a
  // provider+model is selected, and that provider is configured (mirrors chat.js).
  function aiReady(st) {
    return !!(st && st.available && st.selected &&
      (st.providers || []).some(function (p) {
        return st.selected && p.id === st.selected.provider && p.configured;
      }));
  }

  function decisionPrompt(it) {
    var slug = S.slug, title = currentTitle(slug) || slug;
    var studyList = (it.studies || []);
    var studies = studyList.map(function (s) { return s.label + " (" + s.slug + ")"; }).join(", ");
    var firstStudy = studyList[0] ? studyList[0].label : "";
    var L = [
      'You are helping steer an open decision in the discovery cycle for the investigation "' +
        title + '" (' + slug + ").",
      "This is a human-only decision: give me your recommendation, then record it.",
      "",
      "Decision: " + (it.target || ""),
    ];
    if (it.context) L.push("Why it's open: " + it.context);
    if (studies) L.push("Involved study: " + studies);
    L.push("");
    L.push("First review this investigation" +
      (firstStudy ? (" and study " + firstStudy) : "") +
      " — the hypotheses, evidence, and current verdicts — with your workspace tools. Then:");
    L.push("1. Recommend the primary choice and the competing alternatives to run head-to-head, " +
      "named as the study's own hypotheses where possible, with a 1-2 sentence rationale grounded in the evidence.");
    L.push("2. Record it: call the discovery-cycle resolve operation " +
      "(POST /api/discovery-cycle/" + slug + "/resolve) with kind=\"open_decision\", " +
      "target set to the exact decision text above, and rationale = your choice + why. " +
      "(I'll be asked to approve the write.)");
    L.push("3. Tell me what you recorded.");
    return L.join("\n");
  }

  // "AI steer" routes to the built-in chat assistant: if it's set up, seed it with
  // the decision (the assistant can record it via the workbench API tools); if not,
  // open the chat so the user can configure it (claude-code needs no API key).
  function steerDecision(target) {
    if (!S.slug) return;
    var it = findFrontierItem(target) || { target: target, studies: [] };
    setStatus("Opening the AI assistant…");
    getJSON("/api/ai/status").then(function (st) {
      if (!aiReady(st)) {
        if (typeof global._openAiPanel === "function") global._openAiPanel();
        var why = (st && st.available)
          ? "pick a provider in the chat (claude-code needs no key)"
          : "install the chat extra + pick a provider (claude-code needs no key)";
        setStatus("AI assistant isn't set up yet — " + why + ", then try AI steer again.");
        return;
      }
      if (typeof global._aiSeedPrompt === "function") {
        global._aiSeedPrompt(decisionPrompt(it));
        setStatus("Decision sent to the AI assistant — review and send it in the chat.");
      } else if (typeof global._openAiPanel === "function") {
        global._openAiPanel();
        setStatus("Opened the AI assistant.");
      }
    }).catch(function () {
      if (typeof global._openAiPanel === "function") global._openAiPanel();
      setStatus("Opened the AI assistant for setup.");
    });
  }

  // ---- cycle strip (where are we) ----------------------------------------
  // A compact progress track of the cycle's phases, derived from the step trace:
  // done (ran) green, needs-attention (errored/blocked) red, not-yet-run grey.
  // Click a phase to see what ran in it. The "high-level point" of the panel.
  // The 6 public discovery-cycle stages, in cycle order. cycle_trace.py tags each
  // step with its stage via `phase`; the operational steps become sub-items under
  // the stage (one spine — see discovery-engine cycle-spec.json). Hypothesize has no
  // projection step (it is the emit/fill/apply generation seam = the NEXT moves).
  var STAGE_ORDER = ["Question", "Hypothesize", "Model", "Experiment", "Evaluate", "Synthesize"];
  function stripPhases() {
    var seen = {};
    S.steps.forEach(function (s) {
      var p = s.phase || s.label || s.id;
      if (!seen[p]) { seen[p] = { name: p, steps: [] }; }
      seen[p].steps.push(s);
    });
    // order by the canonical stage order; any phase not in the list keeps document order after.
    var order = [];
    STAGE_ORDER.forEach(function (name) { if (seen[name]) { order.push(seen[name]); delete seen[name]; } });
    Object.keys(seen).forEach(function (name) { order.push(seen[name]); });
    return order;
  }
  function phaseClass(ph) {
    var has = function (st) { return ph.steps.some(function (s) { return s.status === st; }); };
    if (has("running")) return "now";
    if (has("error") || has("blocked")) return "att";
    if (ph.steps.every(function (s) { return s.status === "pending"; })) return "pending";
    if (has("ok") || has("empty") || has("idle")) return "done";
    return "pending";
  }
  // The stage's trace, inline: the real step cards (what ran here, its description,
  // status, and — once a cycle has run — the result + re-run). This is the former
  // "Cycle trace" (previously buried in Details), surfaced by clicking a stage.
  function stagePopHtml(name, phases) {
    var ph = null;
    phases.forEach(function (p) { if (p.name === name) ph = p; });
    if (!ph) return "";
    return '<div class="dcyc-stage-pop"><div class="dcyc-stage-pop-h">' + esc(name) +
      ' — what runs here<button class="dcyc-stage-pop-x" id="dcyc-pop-x" ' +
      'title="Close this stage detail (or click the stage again)">×</button></div>' +
      ph.steps.map(nodeHtml).join("") + "</div>";
  }
  function renderStrip() {
    var box = el("dcyc-strip");
    if (!box) return;
    var phases = stripPhases();
    if (!phases.length) { box.hidden = true; box.innerHTML = ""; return; }
    box.hidden = false;
    var analyzed = phases.some(function (ph) {
      return ph.steps.some(function (s) { return s.status !== "pending"; });
    });
    var m = S.summary || {};
    function capHtml(attName) {
      if (!analyzed) return "Not analyzed yet — run <b>Analyze</b> to project the cycle.";
      return "Status: " + (m.closed ? "<b>Closed</b>" : "<b>Open</b>") +
        (m.frontier_size != null ? '<span class="dcyc-strip-sep">·</span>' + m.frontier_size + " on the frontier" : "") +
        (attName ? '<span class="dcyc-strip-sep">·</span><span style="color:#dc2626">attention at ' + esc(attName) + "</span>" : "");
    }
    var toggle = '<button class="dcyc-viewtoggle" id="dcyc-viewtoggle" title="Switch view">' + (S.cyclic ? "list" : "cycle") + "</button>";
    // the stage drill-in ("what runs here") is reused in BOTH views; Hypothesize has no
    // projection step, so note it runs as the generation seam (the NEXT moves below).
    var popover = S.stageSel ? (stagePopHtml(S.stageSel, phases) ||
      '<div class="dcyc-stage-pop"><div class="dcyc-stage-pop-h">' + esc(S.stageSel) +
      ' — generation seam<button class="dcyc-stage-pop-x" id="dcyc-pop-x" title="Close this stage detail">×</button></div>' +
      '<div class="dcyc-node" style="padding:8px 10px;color:var(--viv-fg-muted,#778);font-size:12px">No projection step — this stage runs as emit → fill → apply (the NEXT moves below).</div></div>') : "";

    if (S.cyclic) {
      var byName = {}; phases.forEach(function (p) { byName[p.name] = p; });
      var moves = frontierByStage();
      // 3 top / 3 bottom, read clockwise: Q→H→M (top) ↓ Ex (bottom-right) ←Ev←Sy (bottom) ↑ Q
      var VIS = ["Question", "Hypothesize", "Model", "Synthesize", "Evaluate", "Experiment"];
      var attName = null;
      var cards = VIS.map(function (name) {
        var ph = byName[name];
        var cls = ph ? phaseClass(ph) : (moves[name] ? "now" : "idle");
        if (cls === "att") attName = name;
        var mv = moves[name] || 0, sel = (S.stageSel === name) ? " sel" : "";
        var idx = STAGE_ORDER.indexOf(name) + 1;
        return '<div class="dcyc-rc ' + cls + sel + '" data-stage="' + esc(name) + '" title="' + esc(name) + '">' +
          '<span class="rcd"></span><div class="rci">' + idx + '</div><div class="rcn">' + esc(name) + '</div>' +
          (mv ? '<span class="rcm">' + mv + ' next</span>' : '') + '</div>';
      }).join("");
      box.innerHTML = '<div class="dcyc-ring-head"><span class="dcyc-ring-cap">' + capHtml(attName) + '</span>' + toggle + '</div>' +
        '<div class="dcyc-ring">' + cards + '</div>' + popover;
    } else {
      var firstAtt = -1;
      var segs = phases.map(function (ph, i) {
        var c = phaseClass(ph);
        if (c === "att" && firstAtt < 0) firstAtt = i;
        var sel = (S.stageSel === ph.name) ? " sel" : "";
        return '<div class="dcyc-stage ' + c + sel + '" data-stage="' + esc(ph.name) + '" title="' +
          esc(ph.name) + '"><span class="dcyc-seg"></span><span class="dcyc-pt"></span></div>';
      }).join("");
      box.innerHTML = '<div class="dcyc-ring-head"><span class="dcyc-ring-cap">' + capHtml(firstAtt >= 0 ? phases[firstAtt].name : null) + '</span>' + toggle + '</div>' +
        '<div class="dcyc-strip">' + segs + "</div>" + popover;
    }
    var tg = el("dcyc-viewtoggle");
    if (tg) tg.addEventListener("click", function () { S.cyclic = !S.cyclic; lsSet("dcyc-cyclic", S.cyclic ? "1" : "0"); renderStrip(); });
    Array.prototype.forEach.call(box.querySelectorAll("[data-stage]"), function (b) {
      b.addEventListener("click", function () {
        var n = b.getAttribute("data-stage");
        S.stageSel = (S.stageSel === n) ? null : n;
        renderStrip();
      });
    });
    var popX = el("dcyc-pop-x");
    if (popX) popX.addEventListener("click", function (ev) {
      ev.stopPropagation(); S.stageSel = null; renderStrip();
    });
    // trace step cards inside the stage popover: expand / re-run / advance
    Array.prototype.forEach.call(box.querySelectorAll(".dcyc-nh"), function (h) {
      h.addEventListener("click", function () { toggleNode(h.getAttribute("data-id")); });
    });
    Array.prototype.forEach.call(box.querySelectorAll("[data-rerun]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); rerunStep(b.getAttribute("data-rerun")); });
    });
    Array.prototype.forEach.call(box.querySelectorAll("[data-adv]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); runContinuous(); });
    });
  }

  // ---- steer the engine (free-text goal → the AI assistant / drive-engine) -
  function steerHtml() {
    if (isSnapshot() || !S.slug) return "";
    return '<div class="dcyc-steer">' +
      '<div class="dcyc-steer-h"><svg class="dcyc-ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="7"/>' +
      '<path d="M12 2v3M12 19v3M2 12h3M19 12h3"/><circle cx="12" cy="12" r="1.4"/></svg> ' +
      'Steer the engine <span class="tag">goal</span></div>' +
      '<div class="dcyc-steer-in"><input id="dcyc-steer-in" placeholder="e.g. develop the vent-chemistry thread…" value="' +
      esc(S.steerGoal || "") + '">' +
      '<button class="dcyc-btn dcyc-btn-primary dcyc-btn-sm" id="dcyc-steer-go">Go ▸</button></div>' +
      '<div class="dcyc-steer-note">Hands a free-text goal to the AI assistant to drive the cycle ' +
      "(<code>/viva:discover</code>) — floats on-goal work first, while the frontier stays derived from the evidence.</div>" +
      "</div>";
  }
  function steerEngine(goal) {
    goal = (goal || "").trim();
    if (!S.slug) { setStatus("Pick an investigation first."); return; }
    if (!goal) { var i = el("dcyc-steer-in"); if (i) i.focus(); return; }
    S.steerGoal = goal;
    setStatus("Opening the AI assistant to steer the cycle…");
    getJSON("/api/ai/status").then(function (st) {
      if (!aiReady(st)) {
        if (typeof global._openAiPanel === "function") global._openAiPanel();
        setStatus("AI assistant isn't set up yet — pick a provider in the chat (claude-code needs no key), then Steer again.");
        return;
      }
      var prompt = "/viva:discover " + S.slug + " " + goal;
      if (typeof global._aiSeedPrompt === "function") {
        global._aiSeedPrompt(prompt);
        setStatus("Steering goal sent to the AI assistant — review and run it in the chat.");
      } else if (typeof global._openAiPanel === "function") {
        global._openAiPanel();
        setStatus("Opened the AI assistant.");
      }
    }).catch(function () { setStatus("Could not reach the AI assistant."); });
  }

  // ---- render -------------------------------------------------------------
  // A sticky jump-nav so the sections (Steer / Next / Details) are one click apart and
  // never block each other — Steer especially, which otherwise sits below a long Next list.
  function sectionNavHtml(nextTotal) {
    if (isSnapshot() || !S.slug || !S.summary) return "";
    var tabs = [
      '<button class="dcyc-secnav-b" data-jump="dcyc-sec-steer" title="Steer the engine toward a goal">Steer</button>',
      '<button class="dcyc-secnav-b" data-jump="dcyc-sec-next">Next' +
        (nextTotal ? ' <span class="n">' + nextTotal + "</span>" : "") + "</button>",
    ];
    var hasDetails = (S.delta || S.engineActivity || S.genRequests || S.steps.length ||
      (S.summary && S.summary.viz_untied_enabled != null));
    if (hasDetails) tabs.push('<button class="dcyc-secnav-b" data-jump="dcyc-sec-details">Details</button>');
    return '<div class="dcyc-secnav">' + tabs.join("") + "</div>";
  }

  function renderGraph() {
    var g = el("dcyc-graph");
    if (!g) return;
    if (!S.steps.length && !S.summary) {
      // While the cycle is being projected (auto-run on open, or a manual Analyze) show a
      // spinner, not a bare "nothing here" line — so the panel never looks broken or empty
      // during the brief load.
      g.innerHTML = S.busy
        ? '<div class="dcyc-loading"><span class="dcyc-spin"></span>Analyzing the cycle…</div>'
        : (S.slug ? '<p class="empty-state">Press <b>Analyze</b> to project this investigation\'s cycle.</p>'
                  : '<p class="empty-state">Pick an investigation to see its cycle.</p>');
      return;
    }
    var P = partitionFrontier();
    var reviewR = genReqs("review"), autoR = genReqs("auto");
    var nextTotal = P.you.length + reviewR.length + P.engine.length + autoR.length;
    // Steer sits ABOVE Next now (it was buried below a long Next list), and each section is
    // an anchor the sticky section-nav can jump to.
    g.innerHTML = applyReportHtml() + sectionNavHtml(nextTotal) +
      '<div id="dcyc-sec-steer">' + steerHtml() + "</div>" +
      '<div id="dcyc-sec-next">' + nextHtml(P, reviewR, autoR) + "</div>" +
      statusLineHtml(P.tracked) +
      '<div id="dcyc-sec-details">' + detailsHtml() + "</div>";
    renderStrip();
    Array.prototype.forEach.call(g.querySelectorAll("[data-jump]"), function (b) {
      b.addEventListener("click", function () {
        var t = el(b.getAttribute("data-jump"));
        if (t) t.scrollIntoView({ behavior: "smooth", block: "start" });
        if (b.getAttribute("data-jump") === "dcyc-sec-steer") {
          var si = el("dcyc-steer-in");
          if (si) setTimeout(function () { try { si.focus(); } catch (e) { /* noop */ } }, 320);
        }
      });
    });
    var dm = el("dcyc-apply-dismiss");
    if (dm) dm.addEventListener("click", function () { S.applyReport = null; renderGraph(); });
    var sh = el("dcyc-status-h");
    if (sh) sh.addEventListener("click", function () { S.statusOpen = !S.statusOpen; renderGraph(); });
    var sgo = el("dcyc-steer-go"), sin = el("dcyc-steer-in");
    if (sgo) sgo.addEventListener("click", function () { steerEngine(sin ? sin.value : ""); });
    if (sin) sin.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); steerEngine(sin.value); } });
    var dh = el("dcyc-details-h");
    if (dh) dh.addEventListener("click", function () { S.detailsOpen = !S.detailsOpen; renderGraph(); });
    Array.prototype.forEach.call(g.querySelectorAll("[data-gengroup]"), function (b) {
      b.addEventListener("click", function () {
        var k = b.getAttribute("data-gengroup"); S.genOpen = S.genOpen || {};
        S.genOpen[k] = !S.genOpen[k]; renderGraph();
      });
    });
    // grouped generation-request targets: jump to the study, or to the decision
    Array.prototype.forEach.call(g.querySelectorAll("[data-genstudy]"), function (b) {
      b.addEventListener("click", function (ev) {
        ev.stopPropagation(); openStudyLink(b.getAttribute("data-genstudy"), b.getAttribute("data-gentab"));
      });
    });
    Array.prototype.forEach.call(g.querySelectorAll("[data-gendecide]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); openDecision(); });
    });
    Array.prototype.forEach.call(g.querySelectorAll("[data-geninv]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); switchToInvestigation(); });
    });
    // generation-request autonomy presets: persist discovery.gates, then re-emit
    Array.prototype.forEach.call(g.querySelectorAll("[data-genpreset]"), function (b) {
      b.addEventListener("click", function () {
        if (!S.slug) return;
        postJSON("/api/generation-gates/" + encodeURIComponent(S.slug), { preset: b.getAttribute("data-genpreset") })
          .then(function () { loadGenRequests(); })
          .catch(function () { /* optional surface */ });
      });
    });
    // gate-item actions: jump to a study, open the decide form, record / AI-steer
    Array.prototype.forEach.call(g.querySelectorAll("[data-study]"), function (b) {
      b.addEventListener("click", function (ev) {
        ev.stopPropagation(); openStudyLink(b.getAttribute("data-study"), b.getAttribute("data-tab"));
      });
    });
    Array.prototype.forEach.call(g.querySelectorAll("[data-decide]"), function (b) {
      b.addEventListener("click", function (ev) {
        ev.stopPropagation(); S.decideFor = b.getAttribute("data-decide"); renderGraph();
        var ta = el("dcyc-decide-ta"); if (ta) ta.focus();
      });
    });
    var ut = g.querySelector("#dcyc-untied-toggle");
    if (ut) ut.addEventListener("change", function () { toggleUntied(ut.checked); });
    Array.prototype.forEach.call(g.querySelectorAll("[data-build]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); buildViz(b.getAttribute("data-build")); });
    });
    Array.prototype.forEach.call(g.querySelectorAll("[data-fix]"), function (b) {
      b.addEventListener("click", function (ev) {
        ev.stopPropagation(); S.fixFor = b.getAttribute("data-fix"); S.decideFor = null; renderGraph();
        var a = el("dcyc-fix-why"); if (a) a.focus();
      });
    });
    ["accept", "reject"].forEach(function (mode) {
      Array.prototype.forEach.call(g.querySelectorAll("[data-vp-" + mode + "]"), function (b) {
        b.addEventListener("click", function (ev) {
          ev.stopPropagation(); S.vpFor = { id: b.getAttribute("data-vp-" + mode), mode: mode };
          S.fixFor = null; S.decideFor = null; renderGraph();
          var a = el("dcyc-vp-why"); if (a) a.focus();
        });
      });
    });
    var vcl = g.querySelector("[data-vp-cancel]");
    if (vcl) vcl.addEventListener("click", function (ev) { ev.stopPropagation(); S.vpFor = null; renderGraph(); });
    var vsv = g.querySelector("[data-vp-save]");
    if (vsv) vsv.addEventListener("click", function (ev) { ev.stopPropagation(); submitVizProposal(vsv.getAttribute("data-vp-save")); });
    ["accept", "reject"].forEach(function (mode) {
      Array.prototype.forEach.call(g.querySelectorAll("[data-cg-" + mode + "]"), function (b) {
        b.addEventListener("click", function (ev) {
          ev.stopPropagation(); S.cgFor = { id: b.getAttribute("data-cg-" + mode), mode: mode };
          S.vpFor = null; S.fixFor = null; S.decideFor = null; renderGraph();
          var a = el("dcyc-cg-why"); if (a) a.focus();
        });
      });
    });
    var ccl = g.querySelector("[data-cg-cancel]");
    if (ccl) ccl.addEventListener("click", function (ev) { ev.stopPropagation(); S.cgFor = null; renderGraph(); });
    var csv = g.querySelector("[data-cg-save]");
    if (csv) csv.addEventListener("click", function (ev) { ev.stopPropagation(); submitCapabilityGap(csv.getAttribute("data-cg-save")); });
    Array.prototype.forEach.call(g.querySelectorAll("[data-cg-build]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); buildCapabilityGap(b.getAttribute("data-cg-build")); });
    });
    var fcl = g.querySelector("[data-fix-cancel]");
    if (fcl) fcl.addEventListener("click", function (ev) { ev.stopPropagation(); S.fixFor = null; renderGraph(); });
    var fsv = g.querySelector("[data-fix-save]");
    if (fsv) fsv.addEventListener("click", function (ev) { ev.stopPropagation(); submitFix(fsv.getAttribute("data-fix-save")); });
    var dcl = g.querySelector("[data-decide-cancel]");
    if (dcl) dcl.addEventListener("click", function (ev) { ev.stopPropagation(); S.decideFor = null; renderGraph(); });
    var dsv = g.querySelector("[data-decide-save]");
    if (dsv) dsv.addEventListener("click", function (ev) {
      ev.stopPropagation(); submitDecision(dsv.getAttribute("data-decide-save"), dsv.getAttribute("data-kind"));
    });
    Array.prototype.forEach.call(g.querySelectorAll("[data-steer]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); steerDecision(b.getAttribute("data-steer")); });
    });
    Array.prototype.forEach.call(g.querySelectorAll(".dcyc-nh"), function (h) {
      h.addEventListener("click", function () { toggleNode(h.getAttribute("data-id")); });
    });
    Array.prototype.forEach.call(g.querySelectorAll("[data-rerun]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); rerunStep(b.getAttribute("data-rerun")); });
    });
    Array.prototype.forEach.call(g.querySelectorAll("[data-adv]"), function (b) {
      b.addEventListener("click", function (ev) { ev.stopPropagation(); runContinuous(); });
    });
  }

  function nodeHtml(s) {
    var st = s.status || "pending";
    var exp = !!S.open[s.id];
    var cls = "dcyc-node st-" + st + (s.kind === "mutating" ? " st-mut" : "") + (exp ? " exp sel" : "");
    var dur = (s.duration_ms != null && st !== "pending" && st !== "idle" && st !== "blocked")
      ? '<span class="dcyc-dur">' + s.duration_ms + " ms</span>" : "";
    var head =
      '<div class="dcyc-nh" data-id="' + esc(s.id) + '">' +
      '<span class="dcyc-dot"></span>' +
      '<span class="dcyc-nt"><span class="t">' + esc(s.label) + "</span>" +
      '<span class="fn"> · ' + esc(s.module) + "." + esc(s.func) + "</span>" +
      (s.desc ? '<div class="desc">' + esc(s.desc) + "</div>" : "") +
      '<div class="sum">' + esc(s.summary || "") + "</div></span>" +
      dur + '<span class="dcyc-caret">▸</span></div>';
    return '<div class="' + cls + '">' + head + (exp ? detailHtml(s) : "") + "</div>";
  }

  function detailHtml(s) {
    var deps = (s.depends_on || []).length ? (s.depends_on || []).join(", ") : "none";
    var desc = s.desc ? '<div class="desc">' + esc(s.desc) + "</div>" : "";
    var meta = '<div class="meta"><code>' + esc(s.module) + "." + esc(s.func) +
      "</code> · " + esc(s.kind) + " · depends on " + esc(deps) + "</div>";
    var gate = s.gate ? '<div class="dcyc-gate-note"><b>Gate:</b> ' + esc(s.gate) + "</div>" : "";
    if (s.kind === "mutating") {
      return '<div class="dcyc-detail">' + desc + meta + gate +
        '<p class="dcyc-note">Runs real study runs + writes results — only via Advance, ' +
        "against a sandboxed copy, so your real investigation is never touched.</p>" +
        '<div class="dcyc-row-actions"><button class="dcyc-btn dcyc-btn-sm dcyc-btn-primary" data-adv="1">Advance ▸ (sandbox)</button></div></div>';
    }
    var actions = (s.status === "pending" || s.status === "blocked") ? "" :
      '<div class="dcyc-row-actions"><button class="dcyc-btn dcyc-btn-sm" data-rerun="' + esc(s.id) + '">Re-run this step</button></div>';
    var result = ("result" in s) ? jsonBlock(s.result)
      : (s.status === "blocked" ? '<p class="dcyc-note">' + esc(s.error || s.summary) + "</p>"
        : '<p class="empty-state">Run the cycle to populate this step.</p>');
    return '<div class="dcyc-detail">' + desc + meta + gate + actions + result + "</div>";
  }

  function jsonBlock(obj) {
    var txt;
    try { txt = JSON.stringify(obj, null, 2); } catch (e) { txt = String(obj); }
    if (txt == null) txt = "null";
    var CAP = 20000, trunc = txt.length > CAP;
    if (trunc) txt = txt.slice(0, CAP) + "\n… (" + (txt.length - CAP) + " more chars)";
    return '<pre class="dcyc-pre">' + esc(txt) + "</pre>" +
      (trunc ? '<p class="dcyc-note">Result truncated for display.</p>' : "");
  }

  function toggleNode(id) {
    if (S.open[id]) delete S.open[id]; else S.open[id] = true;
    renderGraph();
  }

  // ---- actions ------------------------------------------------------------
  function runCycle() {
    if (!S.slug || S.busy) return;
    S.busy = true;
    el("dcyc-run").disabled = true; el("dcyc-run-cont").disabled = true;
    S.steps.forEach(function (s) { if (s.kind !== "mutating") s.status = "running"; });
    renderGraph();
    setStatus("Running the cycle…");
    var t0 = Date.now();
    getJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug)).then(function (j) {
      if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
      if (!j.steps || !j.steps.length) { setStatus(j.error || "No result returned."); return; }
      setTrace(j);
      var errs = j.steps.filter(function (s) { return s.status === "error"; }).length;
      var blk = j.steps.filter(function (s) { return s.status === "blocked"; }).length;
      var ap = el("dcyc-apply"); if (ap) ap.disabled = !!blk;   // can apply once a real run exists
      setStatus(blk ? (j.error || "Could not load this investigation.")
        : ("Cycle complete in " + ((Date.now() - t0) / 1000).toFixed(1) + "s" +
          (errs ? " · " + errs + " step(s) errored" : "")));
      if (!blk) refreshViews();
    }).catch(function () { setStatus("Cycle request failed."); })
      .finally(function () {
        S.busy = false;
        el("dcyc-run").disabled = !S.slug; el("dcyc-run-cont").disabled = !S.slug;
      });
  }

  function rerunStep(id) {
    if (!S.slug || S.busy) return;
    S.busy = true;
    var s = S.byId[id]; if (s) { s.status = "running"; renderGraph(); }
    setStatus("Re-running " + id + "…");
    getJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/step/" + encodeURIComponent(id))
      .then(function (j) {
        if (j && j.step) {
          S.byId[id] = j.step;
          for (var i = 0; i < S.steps.length; i++) if (S.steps[i].id === id) S.steps[i] = j.step;
          S.open[id] = true; renderGraph(); setStatus("Re-ran " + id + ".");
        } else { setStatus((j && j.error) || "Re-run failed."); }
      }).catch(function () { setStatus("Re-run request failed."); })
      .finally(function () { S.busy = false; });
  }

  function runContinuous() {
    if (!S.slug || S.busy) return;
    S.busy = true;
    el("dcyc-run").disabled = true; el("dcyc-run-cont").disabled = true;
    setStatus("Advancing in a sandbox (never touches your real files)…");
    getJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/advance?max_runs=6")
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after);
        var adv = S.byId["advance"];
        if (adv) {
          adv.status = (j.runs && j.runs.length) ? "ok" : "empty";
          adv.summary = (j.runs ? j.runs.length : 0) + " run(s) · frontier " +
            j.frontier_before + "→" + j.frontier_after;
          adv.result = { runs: j.runs, needs_build: j.needs_build,
            frontier_before: j.frontier_before, frontier_after: j.frontier_after,
            advance_error: j.advance_error };
          S.open["advance"] = true;
        }
        renderGraph();
        setStatus("Sandbox advance done · " + ((j.runs || []).length) + " run(s)" +
          (j.advance_error ? " · see the Advance step for details" : ""));
        refreshViews();
      }).catch(function () { setStatus("Advance request failed."); })
      .finally(function () {
        S.busy = false;
        el("dcyc-run").disabled = !S.slug; el("dcyc-run-cont").disabled = !S.slug;
      });
  }

  function applyCycle() {
    if (!S.slug || S.busy) return;
    var name = currentTitle(S.slug);
    if (!global.confirm(
      "Apply the cycle's findings to “" + name + "”?\n\n" +
      "This writes the engine's verdicts onto the study cards, enriches the builds-on " +
      "edges, and persists the cycle-state to the REAL investigation + study files, then " +
      "commits them to the workspace git (revertible). Human-only decisions are left for you.")) return;
    S.busy = true;
    ["dcyc-run", "dcyc-run-cont", "dcyc-apply"].forEach(function (id) { var e = el(id); if (e) e.disabled = true; });
    setStatus("Applying to the investigation…");
    postJSON("/api/discovery-cycle/" + encodeURIComponent(S.slug) + "/apply", { scope: "all" })
      .then(function (j) {
        if (!j || j.available === false) { setStatus("Discovery engine unavailable."); return; }
        if (j.error) { setStatus(j.error); return; }
        S.applyReport = j.report || {};
        if (j.after && j.after.steps && j.after.steps.length) setTrace(j.after); else renderGraph();
        var r = j.report || {};
        var nv = (r.verdicts || []).length;
        var commit = r.commit || {};
        var ctxt = commit.committed ? (" · committed " + commit.sha)
          : (commit.reason ? (" · " + commit.reason) : "");
        setStatus("Applied · " + nv + " verdict(s)" + ctxt);
        refreshViews();
      })
      .catch(function () { setStatus("Apply request failed."); })
      .finally(function () {
        S.busy = false;
        el("dcyc-run").disabled = !S.slug; el("dcyc-run-cont").disabled = !S.slug;
        el("dcyc-apply").disabled = !S.slug;
      });
  }

  function applyReportHtml() {
    var r = S.applyReport;
    if (!r) return "";
    var parts = [];
    var nv = (r.verdicts || []).length;
    if (nv) parts.push("<b>" + nv + "</b> verdict(s) written: " +
      r.verdicts.map(function (v) { return esc(v.study) + " → " + esc(v.to); }).join(", "));
    else parts.push("no verdicts changed");
    var enr = (r.edges && r.edges.enriched) ? Object.keys(r.edges.enriched).length : 0;
    if (enr) parts.push(enr + " edge(s) enriched");
    if (r.cycle_state === true) parts.push("cycle-state persisted");
    if (r.resolutions && r.resolutions.left_for_human)
      parts.push(r.resolutions.left_for_human + " human decision(s) left for you");
    var commit = r.commit || {};
    var cline = commit.committed ? ("committed <code>" + esc(commit.sha) + "</code> to the workspace git")
      : ("not committed — " + esc(commit.reason || "unknown"));
    var skip = (r.skipped || []).length;
    return '<div class="dcyc-banner dcyc-bn-applied"><div class="dcyc-bn-h">✓ Applied to the investigation</div>' +
      '<div class="dcyc-bn-sub">' + parts.join(" · ") + "</div>" +
      '<div class="dcyc-bn-sub">' + cline + (skip ? (" · " + skip + " study/studies skipped (not decisive / unchanged)") : "") + "</div>" +
      '<div class="dcyc-bn-sub"><button class="dcyc-btn dcyc-btn-sm" id="dcyc-apply-dismiss">Dismiss</button></div></div>';
  }

  // ---- dock registration --------------------------------------------------
  function reflectLauncher() {
    var tog = el(TOGGLE_ID);
    if (!tog) return;
    var active = (ctl && ctl.isOpen()) || !!(popoutWin && !popoutWin.closed);
    tog.classList.toggle("active", active);
    tog.setAttribute("aria-pressed", active ? "true" : "false");
  }

  function init() {
    injectStyle();
    var panel = el(PANEL_ID);
    var layout = document.querySelector(".viv-layout");
    var mainEl = document.querySelector(".viv-main");
    if (!panel || !layout || !mainEl || !global.VivPanelDock || !global.VivSurface) return;
    if (initDone) return;

    buildBody();
    var head = panel.querySelector(".viv-cycle-head");

    // viv-surface owns the mount (panel/layout/mainEl/key/label/launcher) and places eagerly,
    // so h.ctl is available synchronously. In page/window mode ctl is null and every ctl use
    // below is guarded.
    var h = global.VivSurface.register({
      id: "cycle", group: "study-tools", defaultMode: "dock", allowedModes: ["page", "dock", "window"],
      panelSel: "#" + PANEL_ID, launcherSel: "#" + TOGGLE_ID, label: "Discovery cycle",
      dockOpts: {
        ghostIcon: railIcon(TOGGLE_ID),          // reuse the rail launcher's icon on the phone bar
        docks: ["right", "left", "bottom", "top"],
        resizeHandle: "viv-cycle-resize-handle",
        dragHandles: head ? [head] : [],
        popout: function () {
          popoutWin = global.VivPanelDock.popout("cycle");
          if (ctl) ctl.close();
          setTimeout(reflectLauncher, 60);
        },
        defaultDock: "right", defaultSize: { side: 440, bottom: 340 },
        onOpen: function () { buildBody(); syncCurrent(); renderGraph(); reflectLauncher(); if (!built || !el("dcyc-inv").options.length) loadInvestigations(); },
        onClose: function () { reflectLauncher(); if (initDone && inPopout()) returnInline(); },
      },
    });
    ctl = h && h.ctl;

    global.CyclePanel = {
      toggle: function () { if (ctl) ctl.toggle(); },
      open: function () { if (ctl) ctl.open(); },
      close: function () { if (ctl) ctl.close(); },
      dockMenu: function (a) { if (ctl) ctl.openDockMenu(a); },
      collapse: function () { if (ctl) ctl.collapse(); },
      expand: function () { if (ctl) ctl.expand(); },
      isOpen: function () { return !!(ctl && ctl.isOpen()); },
    };
    global._openCyclePanel = function () { if (ctl) ctl.open(); };

    var tog = el(TOGGLE_ID);
    if (tog) tog.addEventListener("click", function (ev) {
      ev.preventDefault();
      if (!ctl) return;   // page/window mode: no dock ctl
      if (ctl.didDrag && ctl.didDrag()) return;
      ctl.toggle();
    });

    loadInvestigations();
    // keep the "open in workbench" affordance fresh as the user navigates the SPA
    global.setInterval(function () {
      if (ctl && ctl.isOpen() && currentSlug() !== S.current) syncCurrent();
      if (popoutWin && popoutWin.closed) { popoutWin = null; reflectLauncher(); }
    }, 1500);

    var isPopout = false;
    try { isPopout = /(?:^|[?&])popout=cycle(?:&|$)/.test(global.location.search || ""); } catch (e) { /* ignore */ }
    if (isPopout && ctl) ctl.open();

    reflectLauncher();
    setTimeout(reflectLauncher, 300);
    initDone = true;
  }

  function inPopout() {
    try { return !!(document.body && document.body.classList.contains("viv-popout")); }
    catch (e) { return false; }
  }
  function returnInline() {
    try {
      if (global.opener && !global.opener.closed && typeof global.opener._openCyclePanel === "function")
        global.opener._openCyclePanel();
    } catch (e) { /* ignore */ }
    try { global.close(); } catch (e) { /* ignore */ }
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
  }
})(typeof window !== "undefined" ? window : globalThis);
