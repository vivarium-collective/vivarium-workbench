/* mobile-panels.js — phone bottom-bar CONTROLLER for the vivarium-workbench SPA.
 *
 * On a phone the desktop IA (Perspectives / Views / center tabs / dock geometry)
 * collapses: nothing can tile, every panel is a full-screen sheet, so those four
 * concepts only overload navigation. We model the phone as a FLAT set of "places"
 * (VivMobileDestinations — pages + views, one entry per surface) and give it one
 * primary control: a single bottom tab bar.
 *
 *     [ Studies ] [ Graph ] [ Catalog ] [ Chat ] [ More ]
 *
 *   - Destinations relevant to where you are, in priority order; ≤CAP inline, the
 *     rest behind "More" — which opens the hamburger DRAWER (the single overflow /
 *     switch surface, not a second sheet).
 *   - Tapping a PAGE destination navigates (window._switchPage) and closes any open
 *     view sheet so the page shows. Tapping a VIEW opens it as the sheet (one at a
 *     time); tapping the foreground view again returns to the content beneath.
 *   - The active destination is highlighted (an open view wins over the base page).
 *
 * responsive.css owns every pixel; this file is the toggle + relevance logic and is
 * inert on desktop (the bar is display:none above 640px). No framework / build step.
 * Ships to the published read-only bundle like every other static asset.
 */
(function () {
  "use strict";

  var BAR_ID = "viv-mobile-panelbar";

  // Phone bar capacity: CAP destinations + More = CAP+1 slots; at 56px min width
  // each that fits a 360px screen with no scrolling.
  var CAP = 4;

  function el(id) { return document.getElementById(id); }
  function D() { return window.VivMobileDestinations; }

  // "Rendered" = present, not [hidden], laying out boxes. An off-canvas rail
  // (translateX) still has client rects; a display:none launcher reports none.
  function rendered(node) {
    return !!(node && !node.hidden && node.getClientRects && node.getClientRects().length);
  }

  // Dock panels discovered at runtime (registration order; fresh wrappers per call
  // — compare by key, never identity). Absent dock ⇒ nothing to list.
  function panels() {
    var d = window.VivPanelDock;
    if (!d || typeof d.panels !== "function") return [];
    try { return d.panels() || []; } catch (e) { return []; }
  }
  function panelByKey(key) {
    var ps = panels();
    for (var i = 0; i < ps.length; i++) if (ps[i].key === key) return ps[i];
    return null;
  }

  // A study is "pinned" once opened: StudyPanel.current() until explicitly closed.
  function studyPinned() {
    try {
      var sp = window.StudyPanel;
      return !!(sp && typeof sp.current === "function" && sp.current());
    } catch (e) { return false; }
  }

  // VIEW destinations that can actually be shown now: launcher rendered (live rail;
  // a live-only tool's launcher is feature-hidden in the read-only snapshot), OR the
  // panel is already open, OR — for the launcher-less Study panel — a study is pinned
  // (opened, not yet closed) so it persists on the bar after you navigate off it.
  function availableViews() {
    return panels().filter(function (p) {
      return rendered(p.launcher) || (p.isOpen && p.isOpen()) ||
             (p.key === "study" && studyPinned());
    }).map(function (p) { return p.key; });
  }

  // The single dock view currently open (phone shows one sheet at a time).
  function openViewKey() {
    var ps = panels();
    for (var i = 0; i < ps.length; i++) if (ps[i].isOpen && ps[i].isOpen()) return ps[i].key;
    return "";
  }

  function currentPage() {
    if (window._currentPerspective) return window._currentPerspective;
    var link = document.querySelector && document.querySelector('.menu-link.active[data-page]');
    return (link && link.getAttribute && link.getAttribute('data-page')) || "";
  }

  function investigationOpen() {
    if (window._currentIset) return true;
    return rendered(el('investigation-detail-view'));
  }

  // The on-screen context the pure manifest filters/orders against.
  function context() {
    return {
      availableViews: availableViews(),
      currentPage: currentPage(),
      investigationOpen: investigationOpen(),
      studyOpen: studyPinned(),
      openViewKey: openViewKey(),
    };
  }

  // Open exactly one dock view (closing any other); "" closes all. Iterate ALL
  // panels so a view left open by a previous page is tidied to the one-sheet
  // invariant. Hiding the Study panel to switch away uses StudyPanel.hideSoft()
  // (keeps the pin) instead of setOpen(false) (which fires onClose + forgets it).
  function openOnly(key) {
    panels().forEach(function (p) {
      var want = p.key === key;
      if (p.isOpen() === want) return;
      if (!want && p.key === "study" && window.StudyPanel &&
          typeof window.StudyPanel.hideSoft === "function") {
        window.StudyPanel.hideSoft();
      } else {
        p.setOpen(want);
      }
    });
  }
  function closeAll() { openOnly(""); }

  function openDrawer() {
    if (window.VivMobileNav && typeof window.VivMobileNav.open === "function") {
      window.VivMobileNav.open();
    } else if (document.body) {
      document.body.classList.add("viv-mobile-rail-open");   // mobile-nav owns the rest
    }
  }

  // Show a destination full-screen. PAGE: close any view sheet, then navigate.
  // VIEW: open its sheet (one at a time); tapping the foreground view returns to
  // the content beneath.
  function activate(dest) {
    if (!dest) return;
    if (dest.kind === "page") {
      closeAll();
      if (typeof window._switchPage === "function") window._switchPage(dest.id);
      return;
    }
    if (openViewKey() === dest.id) closeAll();
    else openOnly(dest.id);
  }

  var GENERIC_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9 H20.5"/></svg>';
  var MORE_ICON = '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="5.5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="18.5" cy="12" r="1.8"/></svg>';

  // Built-in icons for destinations with NO rail launcher to clone: Catalog
  // (market) is merged into other perspectives as a center tab and has no rail
  // link of its own, so it would otherwise fall through to the generic glyph.
  var ICONS = {
    market: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7.5" height="7.5" rx="1.3"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.3"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.3"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.3"/></svg>',
  };

  // The icon from a destination's RAIL LAUNCHER (its registry railSel), so the bar
  // matches the drawer exactly — this also covers views whose dock panel happened
  // to register without an icon (e.g. graph/chat), since their rail toggle has one.
  function railIconOf(id) {
    var rt = window.VivRailTabs;
    var t = rt && typeof rt.get === "function" ? rt.get(id) : null;
    var sel = t && t.railSel;
    var elc = sel ? document.querySelector(sel + " .viv-rail-link-icon") : null;
    if (!elc) elc = document.querySelector("#rail-" + id + " .viv-rail-link-icon");
    return (elc && elc.innerHTML) || "";
  }

  // Icon for a bar/destination button: the rail launcher's glyph first (menu
  // parity + covers icon-less panels), then the dock panel's own icon, then a
  // built-in icon for a launcher-less surface, then a generic fallback.
  function destIcon(dest) {
    var rail = railIconOf(dest.id);
    if (rail && rail.indexOf("<svg") >= 0) return rail;
    if (dest.kind === "view") {
      var p = panelByKey(dest.id);
      if (p && p.icon) return p.icon;
    }
    return ICONS[dest.id] || GENERIC_ICON;
  }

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
    var dd = D();
    var ctx = dd ? context() : null;
    var rel = dd ? dd.relevantDestinations(ctx) : [];
    // Nothing relevant (no manifest / no destinations) → no bar.
    if (!rel.length) {
      bar.hidden = true;
      document.body.classList.remove("viv-has-panelbar");
      bar._sig = "";
      return;
    }
    bar.hidden = false;
    document.body.classList.add("viv-has-panelbar");
    var activeKey = dd.activeId(ctx);
    var model = dd.barModel(rel, activeKey, CAP);
    // Rebuild buttons only when the destination set changes, so a layout event
    // (fired on every open/close) doesn't clobber the DOM mid-interaction.
    var sig = rel.map(function (d) { return d.id; }).join(",");
    if (bar._sig !== sig) {
      bar._sig = sig;
      var html = "";
      model.inline.forEach(function (d) { html += btnHTML(d.id, d.label, destIcon(d)); });
      if (model.more.length) html += btnHTML("__more__", "More", MORE_ICON);
      bar.innerHTML = html;
    }
    Array.prototype.forEach.call(bar.querySelectorAll(".vpb-btn"), function (b) {
      var k = b.getAttribute("data-key");
      var on = k === "__more__" ? model.moreActive : k === activeKey;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }

  // Coalesce the many refresh triggers (layout events + rail mutations) into one/frame.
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
    bar.setAttribute("aria-label", "Navigation");
    bar.hidden = true;
    document.body.appendChild(bar);

    bar.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest(".vpb-btn") : null;
      if (!b) return;
      var key = b.getAttribute("data-key");
      if (key === "__more__") { openDrawer(); return; }
      var dd = D();
      var dest = dd ? dd.destinations().filter(function (x) { return x.id === key; })[0] : null;
      if (dest) activate(dest);
      scheduleRefresh();
    });

    refresh();

    // Re-evaluate on navigation, on any panel open/close, and as the rail renders.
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

  // Test seams (pure logic; underscore = internal).
  window.VivMobilePanels = {
    _availableViews: availableViews, _openOnly: openOnly, _closeAll: closeAll,
    _activate: activate, _context: context, _destIcon: destIcon, _ICONS: ICONS,
    CAP: CAP, refresh: refresh,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", build);
  } else {
    build();
  }
})();
