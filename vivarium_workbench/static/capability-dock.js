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
      // On a phone the 56px bottom nav bar owns the corner the pill defaults into
      // (bottom:18px), so the pill overlaps it — and when a re-render shifts the
      // pill it drops BEHIND the opaque nav and reads as \"disappeared\". Lift it to
      // sit just above the nav (same calc the rest of the mobile chrome uses, e.g.
      // responsive.css .viv-mobile-morelist), clear of the bar at every tab/state.
      "@media (max-width:640px){#viva-cap-dock{right:8px!important;",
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

  // Engines create their buttons asynchronously (and may recreate the tray), so
  // sweep now and keep watching. adopt() is idempotent, so the moves it triggers
  // settle in one pass without a mutation loop; debounce to coalesce bursts.
  var tmr = null;
  function schedule() { if (tmr) return; tmr = setTimeout(function () { tmr = null; adopt(); }, 80); }

  function init() {
    adopt();
    try {
      new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
    } catch (e) {}
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
