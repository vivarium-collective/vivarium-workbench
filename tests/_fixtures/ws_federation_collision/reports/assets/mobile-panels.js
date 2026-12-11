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
 *     and vanish in the read-only snapshot; Graph/Study, which have no rail launcher, only while open).
 *   - Core + "More": at most CAP panels sit inline; the rest collapse into a
 *     "More" button that opens a small list sheet above the bar.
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

  // A study is "pinned" once opened: window.StudyPanel reports the loaded study via
  // current() until it is explicitly closed. A pinned study stays on the bar even
  // when its sheet is hidden, so the user can tap back into it (E2).
  function studyPinned() {
    try {
      var sp = window.StudyPanel;
      return !!(sp && typeof sp.current === "function" && sp.current());
    } catch (e) { return false; }
  }

  // Relevant = its rail launcher is rendered (live-only / wrong-page panels have a
  // hidden or absent launcher), OR it is currently open (launcher-less panels such
  // as Graph / Study show while open so they can be switched away from), OR — for
  // the launcher-less Study panel — a study is pinned (opened and not yet closed),
  // so it persists on the bar after you navigate off it.
  function relevant(all) {
    return (all || []).filter(function (p) {
      return rendered(p.launcher) || p.isOpen() || (p.key === "study" && studyPinned());
    });
  }

  // Open exactly one panel (closing any other); key "" closes all. Iterate ALL
  // panels — not just the relevant ones — so a panel left open by a previous page
  // is always tidied up to the single-panel-at-a-time invariant. setOpen is only
  // called when the state differs (some panels' setters are toggles).
  function openOnly(key) {
    discover().forEach(function (p) {
      var want = p.key === key;
      if (p.isOpen() === want) return;
      // Hiding the Study panel to switch away must NOT forget which study is open:
      // its generic setOpen(false) fires the panel's onClose (clears the loaded
      // study + graph marker). StudyPanel.hideSoft() hides the sheet while keeping
      // the study pinned, so it stays on the bar and taps back to the SAME study.
      // The explicit × on the sheet still fully closes (and unpins) it.
      if (!want && p.key === "study" && window.StudyPanel &&
          typeof window.StudyPanel.hideSoft === "function") {
        window.StudyPanel.hideSoft();
      } else {
        p.setOpen(want);
      }
    });
  }
  function closeAll() { openOnly(""); }

  // Only the phone-only "return to the page" glyph is bespoke; every panel's icon
  // comes from the panel itself (p.icon), so new dock panels need no change here.
  var CONTENT_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9 H20.5"/></svg>';

  // Phone bar capacity: Content + 4 panels + More = 6 slots; at 56px min width each
  // (~354px with gaps) that fits a 375px (and 360px) screen with no scrolling.
  var CAP = 4;
  var MORE_ICON = '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="5.5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="18.5" cy="12" r="1.8"/></svg>';
  var MORE_ID = "viv-mobile-morelist";

  // Pure splitter. "Content" is not part of `relevant`, so it never counts vs cap.
  function barModel(relevantList, activeKey, cap) {
    var list = relevantList || [];
    var inline = list.slice(0, cap);
    var more = list.slice(cap);
    var moreActive = more.some(function (p) { return p.key === activeKey; });
    return { inline: inline, more: more, moreActive: moreActive };
  }

  function moreList() { return el(MORE_ID); }
  function setMoreOpen(open) {
    var l = moreList();
    if (l) l.hidden = !open;
    var bar = el(BAR_ID);
    var mb = bar && bar.querySelector ? bar.querySelector('.vpb-btn[data-key="__more__"]') : null;
    if (mb) mb.setAttribute("aria-expanded", open ? "true" : "false");
  }
  function hideMore() { setMoreOpen(false); }
  // A More-sheet item: open just that panel and dismiss the sheet.
  function pickMore(key) {
    openOnly(key);
    hideMore();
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
    var activeKey = "";
    all.forEach(function (p) { if (p.isOpen()) activeKey = p.key; });
    var model = barModel(avail, activeKey, CAP);
    var sig = avail.map(function (p) { return p.key; }).join(",");
    if (bar._sig !== sig) {
      bar._sig = sig;
      var html = btnHTML("", "Content", CONTENT_ICON);
      model.inline.forEach(function (p) { html += btnHTML(p.key, p.label, p.icon); });
      if (model.more.length) html += btnHTML("__more__", "More", MORE_ICON);
      bar.innerHTML = html;
      hideMore();
      var list = moreList();
      if (list) {
        var lh = "";
        model.more.forEach(function (p) {
          lh += '<button type="button" class="vpm-item" data-key="' + p.key + '">' +
            '<span class="vpb-ico" aria-hidden="true">' + (p.icon || "") + "</span>" +
            '<span class="vpm-lab">' + p.label + "</span></button>";
        });
        list.innerHTML = lh;
      }
    }
    var ml = moreList();
    if (ml) {
      Array.prototype.forEach.call(ml.querySelectorAll(".vpm-item"), function (b) {
        b.classList.toggle("active", b.getAttribute("data-key") === activeKey);
      });
    }
    Array.prototype.forEach.call(bar.querySelectorAll(".vpb-btn"), function (b) {
      var k = b.getAttribute("data-key");
      var on = k === "__more__" ? model.moreActive : k === activeKey;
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

    var list = document.createElement("div");
    list.id = MORE_ID;
    list.className = "viv-mobile-morelist";
    list.setAttribute("aria-label", "More panels");
    list.hidden = true;
    document.body.appendChild(list);
    list.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest(".vpm-item") : null;
      if (!b) return;
      pickMore(b.getAttribute("data-key"));
      scheduleRefresh();
    });

    bar.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest(".vpb-btn") : null;
      if (!b) return;
      var key = b.getAttribute("data-key");
      if (key === "__more__") {
        setMoreOpen(list.hidden);
        return;
      }
      hideMore();
      if (!key) {
        closeAll();
      } else {
        var p = discover().filter(function (x) { return x.key === key; })[0];
        // Tapping the already-open panel toggles back to the content.
        if (p && p.isOpen()) closeAll(); else openOnly(key);
      }
      scheduleRefresh();
    });

    // Dismiss the More sheet on an outside tap or Escape.
    document.addEventListener("click", function (e) {
      if (list.hidden) return;
      var t = e.target;
      var inside = t && t.closest && (t.closest("#" + MORE_ID) || t.closest('.vpb-btn[data-key="__more__"]'));
      if (!inside) hideMore();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !list.hidden) hideMore();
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
  window.VivMobilePanels = { _relevant: relevant, _openOnly: openOnly, _barModel: barModel, CAP: CAP, _pickMore: pickMore, refresh: refresh };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", build);
  } else {
    build();
  }
})();
