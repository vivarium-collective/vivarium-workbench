/* capability-dock.js — merge the floating "capability" buttons into one pill.
 *
 * The study page grew several independent floating controls — Edit mode
 * (inline-edit.js: #ie-mode-toggle), Comment/review mode and the feedback tray
 * (study-feedback.js: #fb-review-toggle, #fb-fab) — each a separate button
 * stacked in the bottom-right corner. This adopts whichever of them exist into
 * ONE segmented pill (Edit | Comment | Feedback N), so the corner carries a
 * single multi-functional control instead of a tower of buttons.
 *
 * Deliberately an ADOPTER, not a registry: it owns no behavior and edits no
 * engine. Each engine still creates and drives its own button (click handlers,
 * the `.on` active class, the feedback count, hide-at-zero); this module only
 * relocates those buttons into the pill and flattens them into segments via
 * !important CSS. That keeps it robust to load order and lets it degrade — on a
 * surface with only the feedback buttons (e.g. the investigation brief) the pill
 * simply shows those two. Live-only chrome; absent in print.
 */
(function () {
  "use strict";
  if (window.__vivaCapDockLoaded) return;
  window.__vivaCapDockLoaded = true;

  // id → flex order (left→right). FEEDBACK ONLY: Edit mode now lives in each page's
  // header (inline-edit.js, [data-ie-btn]), so the corner pill carries just the
  // review toggle + the count/export tray. The FAB (#fb-fab) hides itself at count
  // 0, so it sits LAST: hiding the final segment never orphans a divider.
  var SEGMENTS = { "fb-review-toggle": 1, "fb-fab": 2 };

  function injectStyle() {
    if (document.getElementById("cap-dock-style")) return;
    var css = [
      "#viva-cap-dock{position:fixed;right:18px;bottom:18px;z-index:99998;display:inline-flex;align-items:stretch;",
      "  background:var(--card,#fff);border:1px solid var(--line,#d6d9e0);border-radius:22px;overflow:hidden;",
      "  box-shadow:0 6px 22px rgba(0,0,0,.16);font-family:inherit;max-width:calc(100vw - 36px);}",
      // Flatten each adopted button into a borderless segment. !important beats
      // the engines' own fixed-position pill styling; display is left ALONE so
      // the feedback FAB's own hide-at-zero (display:none) still wins.
      "#viva-cap-dock > .cap-seg{position:static!important;inset:auto!important;margin:0!important;",
      "  border:none!important;border-radius:0!important;box-shadow:none!important;background:transparent!important;",
      "  color:var(--ink,#111)!important;padding:8px 13px!important;font:inherit;font-size:12.5px!important;",
      "  font-weight:600!important;cursor:pointer;white-space:nowrap;align-items:center;}",
      "#viva-cap-dock > .cap-seg + .cap-seg{border-left:1px solid var(--line,#eceef3)!important;}",
      // Keep the pill compact: the engines append an affordance hint to the
      // active label (\"Editing — click any field\", \"Reviewing — click anything to
      // comment\"); the toast already says that on toggle, so drop the hint inside
      // the pill and show just the verb.
      "#viva-cap-dock .ie-mode-hint,#viva-cap-dock .fb-rev-hint{display:none!important;}",
      "#viva-cap-dock > .cap-seg.on{background:#2d6cdf!important;color:#fff!important;}",
      "#viva-cap-dock > .cap-seg:not(.on):hover{background:rgba(45,108,223,.08)!important;}",
      // The feedback count badge, restyled for the light segment (it was tuned
      // for the old solid-blue FAB background).
      "#viva-cap-dock .cap-seg #fb-count{background:#2d6cdf!important;color:#fff!important;border-radius:10px;",
      "  padding:0 7px;min-width:14px;text-align:center;font-size:12px;margin-left:5px;}",
      // On a phone the pill sits in the bottom-right corner, where the 56px
      // panel-switcher bar lives — but ONLY on pages that have that bar. Lift the
      // pill clear of the bar by the SAME calc .viv-content uses to reserve its
      // bottom padding (body.viv-has-panelbar, responsive.css), so the pill tracks
      // the bar: lifted where the bar is (investigation brief), and resting low on
      // a full-screen sheet with no bar (an open study) instead of floating high.
      "@media (max-width:640px){#viva-cap-dock{right:8px!important;",
      "  bottom:calc(env(safe-area-inset-bottom) + 18px)!important;}",
      "  body.viv-has-panelbar #viva-cap-dock{",
      "  bottom:calc(56px + env(safe-area-inset-bottom) + 8px)!important;}}",
      "@media print{#viva-cap-dock{display:none!important;}}",
    ].join("\n");
    var st = document.createElement("style");
    st.id = "cap-dock-style";
    st.textContent = css;
    (document.head || document.documentElement).appendChild(st);
  }

  function dock() {
    var d = document.getElementById("viva-cap-dock");
    if (d) return d;
    d = document.createElement("div");
    d.id = "viva-cap-dock";
    document.body.appendChild(d);
    return d;
  }

  function adopt() {
    var ids = Object.keys(SEGMENTS).filter(function (id) { return document.getElementById(id); });
    if (!ids.length) return;                       // no capability buttons yet
    injectStyle();
    var d = dock();
    ids.forEach(function (id) {
      var el = document.getElementById(id);
      if (el.parentNode === d) return;             // already adopted → idempotent
      el.classList.add("cap-seg");
      el.style.order = String(SEGMENTS[id]);
      d.appendChild(el);                           // appendChild preserves listeners
    });
  }

  // Mobile-only review-surface gate. The SPA top window builds the feedback
  // button eagerly (its investigation config is always active), so without this
  // the pill hovers over the bottom nav on EVERY phone tab — including Discover /
  // Studies / Code where nothing is reviewable. On a PHONE "reviewing" belongs to
  // exactly two surfaces — an open investigation's brief, and a study — so the
  // pill shows only there and is hidden elsewhere. DESKTOP is never gated (no
  // bottom bar; the always-present corner pill is the long-shipped behavior, and
  // keying desktop visibility on these top-window signals broke the cross-origin
  // hub — vivaworkbench.org renders studies through a ?data= snapshot where they
  // don't fire). Match the single authoritative phone breakpoint directly.
  function isMobileLayout() {
    try { return !!(window.matchMedia && window.matchMedia("(max-width: 640px)").matches); }
    catch (e) { return false; }
  }
  // Any dockable panel open as a phone sheet — body classes like viv-study-open,
  // viv-studies-open, viv-code-open (single token before -open).
  function anyPanelOpen() {
    return /\bviv-[a-z0-9]+-open\b/.test((document.body && document.body.className) || "");
  }
  // Which surface is shown is read from the panel system's own body classes —
  // OR, when THIS document is itself a study page, from its own root:
  //   * main.study-page exists — we ARE a study detail page. This copy may be the
  //     one baked into a study bundle running in the hub's CROSS-ORIGIN embed
  //     (viva-<ws>.vivaworkbench.org/studies/…): there it builds its OWN pill (the
  //     shell hides its duplicate via the VivaShellBridge handshake), and the body
  //     carries none of the shell's viv-*-open classes, so without this the gate
  //     would hide the only feedback pill on a phone. Also covers a standalone
  //     study page opened directly. Checked FIRST — it is the self-contained case.
  //   * body.viv-study-open — the shell's study surface is open (VivPanelDock
  //     .setOpen; StudyPanel.hideSoft() clears it on tab-switch). => a study shown.
  //   * .inv-brief exists (walkthrough.js renders it only when an investigation is
  //     loaded) AND nothing covers it => the investigation brief is shown.
  function reviewSurface() {
    var b = document.body;
    if (!b) return false;
    if (document.querySelector("main.study-page")) return true;
    if (b.classList.contains("viv-study-open")) return true;
    if (document.querySelector(".inv-brief") && !anyPanelOpen()) return true;
    return false;
  }
  function gate() {
    var d = document.getElementById("viva-cap-dock");
    if (!d) return;                                // nothing built yet → nothing to hide
    var want = (!isMobileLayout() || reviewSurface()) ? "" : "none";
    if (d.style.display !== want) d.style.display = want;  // "" lets the CSS inline-flex win
  }

  // Engines create their buttons asynchronously (and may recreate the tray), so
  // sweep now and keep watching. adopt()/gate() are idempotent and guarded, so the
  // moves/writes settle in one pass without a mutation loop; debounce to coalesce.
  var tmr = null;
  function sweep() { adopt(); gate(); }
  function schedule() { if (tmr) return; tmr = setTimeout(function () { tmr = null; sweep(); }, 80); }

  function init() {
    sweep();
    try {
      new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
    } catch (e) {}
    // The study-open signal and the brief open/close are CLASS changes on <body>,
    // not childList changes — watch <body>'s own class (shallow, cheap) so the pill
    // re-gates the moment the study surface or brief opens or closes.
    try {
      new MutationObserver(schedule).observe(document.body, { attributes: true, attributeFilter: ["class"] });
    } catch (e) {}
    // Belt-and-suspenders for navigation gestures (brief open, hash routing) and
    // crossing the phone breakpoint (rotate/resize flips the mobile decision).
    try {
      document.addEventListener("click", schedule, true);
      window.addEventListener("hashchange", schedule);
      window.addEventListener("popstate", schedule);
      var mq = window.matchMedia("(max-width: 640px)");
      (mq.addEventListener ? mq.addEventListener.bind(mq, "change")
        : mq.addListener.bind(mq))(schedule);
      window.addEventListener("resize", schedule);
    } catch (e) {}
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
