/* mobile-panels.js — phone "panel switcher" bar for the vivarium-workbench SPA.
 *
 * On a phone the dockable side panels (Studies / Cycle / Registry / Chat / Code /
 * Graph — all built on VivPanelDock) cannot tile: there's no room to dock/split, so
 * each opens as a full-screen sheet OVER the content (responsive.css). Before this,
 * that meant any open panel (Studies especially) covered everything with no unified
 * way to see what panels exist, switch between them, or get back to the page — and
 * their launchers were scattered (Studies / Cycle / Registry / Chat / Code in the
 * rail, Graph a contextual toolbar button that's easy to miss).
 *
 * This injects a single phone-only bottom bar that is BOTH the launcher and the
 * switcher — one consistent control, every panel one tap away. Panels and their
 * icons are discovered from VivPanelDock.panels() (desktop rail order):
 *
 *     [ ▣ Content ] [ Studies ] [ Cycle ] [ Registry ] [ Chat ] [ Code ] [ Graph ]
 *
 *   - Only panels RELEVANT to the current page are shown (Chat/Code are live-only
 *     and vanish in the read-only snapshot; Graph only on the investigations page).
 *   - Tapping a panel opens it as the sheet and closes any other — one panel at a
 *     time on a phone — and highlights it.
 *   - Tapping "Content" (or the active panel again) closes all and returns to the
 *     page. The sheet shrinks to sit ABOVE this bar, so the bar always stays
 *     reachable (responsive.css reserves the space).
 *
 * responsive.css owns every pixel; this file is purely the toggle + relevance
 * logic and is completely inert on desktop (the bar is display:none above 640px).
 * No framework / build step. Ships to the published read-only bundle like every
 * other static asset (publish copies all of static/).
 */
(function () {
  "use strict";

  var BAR_ID = "viv-mobile-panelbar";

  function el(id) { return document.getElementById(id); }

  // "Rendered" = present, not [hidden], and laying out boxes. An off-canvas rail
  // (translateX) still has client rects, so this stays stable whether the drawer
  // is open or closed; a display:none launcher (snapshot) reports zero rects.
  function rendered(node) {
    return !!(node && !node.hidden && node.getClientRects().length);
  }

  // Panels are DISCOVERED at runtime from VivPanelDock.panels() (registration
  // order, fresh wrapper objects per call -> compare by key, never identity). If
  // the dock (or its panels() accessor) is absent — old bundle / not loaded yet —
  // there is nothing to list and the bar stays inert.
  function discover() {
    var d = window.VivPanelDock;
    if (!d || typeof d.panels !== "function") return [];
    try { return d.panels() || []; } catch (e) { return []; }
  }

  // Relevant = its rail launcher is rendered (live-only / wrong-page panels have a
  // hidden or absent launcher), OR it is currently open (launcher-less panels such
  // as Graph / Study show while open so they can be switched away from).
  function relevant(all) {
    return (all || []).filter(function (p) { return rendered(p.launcher) || p.isOpen(); });
  }

  // Open exactly one panel (closing any other); key "" closes all. Iterate ALL
  // panels — not just the relevant ones — so a panel left open by a previous page
  // is always tidied up to the single-panel-at-a-time invariant. setOpen is only
  // called when the state differs (some panels' setters are toggles).
  function openOnly(key) {
    discover().forEach(function (p) {
      var want = p.key === key;
      if (p.isOpen() !== want) p.setOpen(want);
    });
  }
  function closeAll() { openOnly(""); }

  // Only the phone-only "return to the page" glyph is bespoke; every panel's icon
  // comes from the panel itself (p.icon), so new dock panels need no change here.
  var CONTENT_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9 H20.5"/></svg>';

  function btnHTML(key, label, icon) {
    return (
      '<button type="button" class="vpb-btn" data-key="' + key + '" aria-pressed="false">' +
      '<span class="vpb-ico" aria-hidden="true">' + (icon || "") + "</span>" +
      '<span class="vpb-lab">' + label + "</span>" +
      "</button>"
    );
  }

  function refresh() {
    var bar = el(BAR_ID);
    if (!bar) return;
    var all = discover();
    var avail = relevant(all);
    // Nothing relevant → no bar at all (don't reserve space for an empty switcher).
    if (!avail.length) {
      bar.hidden = true;
      document.body.classList.remove("viv-has-panelbar");
      bar._sig = "";
      return;
    }
    bar.hidden = false;
    document.body.classList.add("viv-has-panelbar");
    // Rebuild buttons only when the available set changes, so a layout event
    // (fired on every open/close) doesn't clobber the DOM mid-interaction.
    var sig = avail.map(function (p) { return p.key; }).join(",");
    if (bar._sig !== sig) {
      bar._sig = sig;
      var html = btnHTML("", "Content", CONTENT_ICON);
      avail.forEach(function (p) { html += btnHTML(p.key, p.label, p.icon); });
      bar.innerHTML = html;
    }
    // Highlight whichever panel is open (one at a time on a phone), else Content.
    var activeKey = "";
    all.forEach(function (p) { if (p.isOpen()) activeKey = p.key; });
    Array.prototype.forEach.call(bar.querySelectorAll(".vpb-btn"), function (b) {
      var on = b.getAttribute("data-key") === activeKey;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }

  // Coalesce the many refresh triggers (layout events + rail mutations) into one
  // per frame.
  var pending = false;
  function scheduleRefresh() {
    if (pending) return;
    pending = true;
    (window.requestAnimationFrame || window.setTimeout)(function () { pending = false; refresh(); }, 16);
  }

  function build() {
    if (el(BAR_ID)) return;
    if (!document.body) return;

    var bar = document.createElement("nav");
    bar.id = BAR_ID;
    bar.className = "viv-mobile-panelbar";
    bar.setAttribute("aria-label", "Panels");
    bar.hidden = true;
    document.body.appendChild(bar);

    bar.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest(".vpb-btn") : null;
      if (!b) return;
      var key = b.getAttribute("data-key");
      if (!key) {
        closeAll();
      } else {
        var p = discover().filter(function (x) { return x.key === key; })[0];
        // Tapping the already-open panel toggles back to the content.
        if (p && p.isOpen()) closeAll(); else openOnly(key);
      }
      scheduleRefresh();
    });

    refresh();

    // Re-evaluate on navigation, on any panel open/close, and as the rail renders
    // its (async) studies list / toggles.
    window.addEventListener("hashchange", scheduleRefresh);
    window.addEventListener("viv:panel-layout", scheduleRefresh);
    window.addEventListener("viv:ai-layout", scheduleRefresh);
    var rail = el("viv-rail");
    if (rail && window.MutationObserver) {
      new window.MutationObserver(scheduleRefresh).observe(rail, { childList: true, subtree: true });
    }
    // A couple of delayed passes catch panels whose controllers wire up after us.
    window.setTimeout(refresh, 300);
    window.setTimeout(refresh, 1200);
  }

  // Test seams (pure logic; underscore = internal, like VivPanelDock._onHashChange).
  window.VivMobilePanels = { _relevant: relevant, _openOnly: openOnly, refresh: refresh };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", build);
  } else {
    build();
  }
})();
