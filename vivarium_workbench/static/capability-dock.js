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
      // On a phone the bottom panel-switcher bar (mobile-panels.js, body.viv-has-panelbar)
      // is fixed at bottom:0, 56px tall + the iOS home-indicator inset. Lift the pill
      // above it so it never covers the nav tabs.
      "body.viv-has-panelbar #viva-cap-dock{bottom:calc(56px + env(safe-area-inset-bottom) + 12px);}",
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
  // config is always active). On a PHONE that pill would hover over the bottom
  // panel-switcher bar on every tab — including ones where nothing is reviewable
  // — which is the bug we're fixing. On DESKTOP there is no bottom bar and the
  // always-present bottom-right pill has never been a problem (it was the shipped
  // behavior for a long time), so we leave it fully alone there. The gate is
  // therefore scoped to the mobile layout ONLY.
  //
  // Why not gate desktop too: the earlier attempt keyed desktop visibility on
  // `body.viv-study-open` / `.inv-brief` being present in the TOP window. That
  // holds on a same-origin local server, but the public hub
  // (vivaworkbench.org) renders studies through a cross-origin ?data= snapshot /
  // subdomain where those top-window signals don't fire — so the pill vanished
  // everywhere on the hub. Keeping desktop ungated restores the known-good
  // behavior independent of how the study surface is hosted.
  //
  // Mobile layout signal: the phone breakpoint is a single authoritative
  // `@media (max-width:640px)` (responsive.css) — all mobile chrome (top nav bar,
  // panel-switcher bar) is hidden above it. Match that media query directly so the
  // gate is the same on EVERY mobile page. (An earlier attempt keyed off the
  // panel-switcher bar #viv-mobile-panelbar, but that bar only exists on pages with
  // a relevant dockable panel — NOT on Discover / Studies — so the pill wrongly
  // reappeared there.)
  //
  // On a PHONE "reviewing" belongs to two surfaces and nothing else: an open
  // investigation's brief, and a study. Everywhere else (Discover, the Studies
  // list, a bare workspace page, Code, etc.) the pill would just hover over the
  // bottom nav bar, so it is hidden. On DESKTOP there is no bottom bar and the
  // always-present bottom-right pill is the long-shipped behavior, so desktop is
  // never gated.
  //
  // Which surface is shown is read from the panel system's own body classes:
  //   * body.viv-study-open — VivPanelDock.setOpen for the study surface (dock on
  //     desktop, full-screen sheet on a phone; StudyPanel.hideSoft() clears it on
  //     tab-switch). => the study is shown.
  //   * .inv-brief exists — walkthrough.js renders the investigation brief into
  //     its host ONLY when an investigation is loaded. => an investigation is open.
  //   * body.viv-<key>-open (studies / code / cycle / ai / registry / …) — any
  //     OTHER dockable panel open as a full-screen sheet COVERS the brief. So the
  //     brief counts as "shown" only when no such sheet is open.
  //
  // Scoped to the SPA: capability-dock.js only loads in index.html.j2, never in a
  // standalone study page / report (those keep the ungated bottom-right button).
  function isMobileLayout() {
    try { return !!(window.matchMedia && window.matchMedia("(max-width: 640px)").matches); }
    catch (e) { return false; }
  }
  // Any dockable panel open as a (phone) sheet — matches body classes like
  // viv-study-open, viv-studies-open, viv-code-open (single token before -open;
  // deliberately NOT viv-mobile-rail-open / viv-has-panelbar).
  function anyPanelOpen() {
    return /\bviv-[a-z0-9]+-open\b/.test((document.body && document.body.className) || "");
  }
  function reviewSurface() {
    var b = document.body;
    if (!b) return false;
    if (b.classList.contains("viv-study-open")) return true;   // a study is shown
    // The investigation brief is shown: an investigation is loaded and nothing is
    // covering it.
    if (document.querySelector(".inv-brief") && !anyPanelOpen()) return true;
    return false;
  }
  function gate() {
    var d = document.getElementById("viva-cap-dock");
    if (!d) return;                                // nothing built yet → nothing to hide
    // Desktop: always show. Phone: show only on an investigation brief or a study.
    var want = (!isMobileLayout() || reviewSurface()) ? "" : "none";
    if (d.style.display !== want) d.style.display = want;  // "" lets the CSS inline-flex win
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
    // The study-open signal is a CLASS on <body>, and opening/closing the brief
    // page toggles a class too — neither is a childList change the observer above
    // sees. Watch <body>'s own class (shallow, cheap) so the pill re-gates the
    // moment the study surface opens or closes.
    try {
      new MutationObserver(schedule).observe(document.body, { attributes: true, attributeFilter: ["class"] });
    } catch (e) {}
    // Belt-and-suspenders for navigation gestures (brief open, hash routing).
    try {
      document.addEventListener("click", schedule, true);
      window.addEventListener("hashchange", schedule);
      window.addEventListener("popstate", schedule);
    } catch (e) {}
    // Crossing the phone breakpoint (rotate / resize) flips the desktop-vs-mobile
    // decision, so re-gate on it.
    try {
      var mq = window.matchMedia("(max-width: 640px)");
      (mq.addEventListener ? mq.addEventListener.bind(mq, "change")
        : mq.addListener.bind(mq))(schedule);
    } catch (e) {}
    try { window.addEventListener("resize", schedule); } catch (e) {}
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
