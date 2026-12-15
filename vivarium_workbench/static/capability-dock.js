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

  // id → flex order (left→right). The feedback tray (#fb-fab) hides itself at
  // count 0, so it sits LAST: hiding the final segment never orphans a divider.
  var SEGMENTS = { "ie-mode-toggle": 1, "fb-review-toggle": 2, "fb-fab": 3 };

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

  // The SPA top window builds the feedback button eagerly (its investigation
  // config is always active), so the pill would otherwise hover over EVERY page
  // — including the mobile bottom nav — even where nothing is reviewable. Gate
  // it on a review surface actually being on-screen. A `.page` that isn't active
  // is `display:none`, so `offsetParent === null` reliably means "not visible"
  // (covers an inactive tab, a closed embed panel, or a collapsed study dock).
  // Scoped to the SPA: capability-dock.js only loads in index.html.j2, never in
  // a standalone study page / report (those keep the ungated bottom-right button).
  var SURFACES = [
    ".inv-brief",           // the open investigation brief (top-window feedback)
    "#study-detail-frame",  // the embedded study panel (Studies tab)
    "#viv-study-frame",     // the dockable / page-mode study (Study tab)
  ];
  function onScreen(el) { return !!(el && el.offsetParent !== null); }
  function reviewableVisible() {
    for (var i = 0; i < SURFACES.length; i++) {
      if (onScreen(document.querySelector(SURFACES[i]))) return true;
    }
    return false;
  }
  function gate() {
    var d = document.getElementById("viva-cap-dock");
    if (!d) return;                                // nothing built yet → nothing to hide
    var want = reviewableVisible() ? "" : "none";  // "" lets the CSS inline-flex win
    if (d.style.display !== want) d.style.display = want;
  }

  // Engines create their buttons asynchronously (and may recreate the tray), so
  // sweep now and keep watching. adopt() is idempotent, so the moves it triggers
  // settle in one pass without a mutation loop; debounce to coalesce bursts.
  var tmr = null;
  function sweep() { adopt(); gate(); }
  function schedule() { if (tmr) return; tmr = setTimeout(function () { tmr = null; sweep(); }, 80); }

  function init() {
    sweep();
    try {
      new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
    } catch (e) {}
    // Tab switches hide a `.page` by toggling a CLASS (no node add/remove), which
    // the childList observer above can't see — so re-gate on the user gestures
    // that drive navigation. The 80ms debounce lets the SPA's click handler flip
    // the active page first, so offsetParent reads the post-navigation state.
    try {
      document.addEventListener("click", schedule, true);
      window.addEventListener("hashchange", schedule);
      window.addEventListener("popstate", schedule);
    } catch (e) {}
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
