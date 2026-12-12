// about-pop.js — the rail's About button opens a compact info/links popover
// (replaces the old full #page-about). Static content, so it works in snapshots.
(function () {
  "use strict";
  function init(doc, win) {
    var btn = doc.getElementById("viv-rail-about");
    var pop = doc.getElementById("viv-about-pop");
    if (!btn || !pop) return;
    function place() {
      var r = btn.getBoundingClientRect();
      var h = pop.offsetHeight || 220, w = pop.offsetWidth || 300;
      var left = Math.min(r.right + 8, Math.max(8, win.innerWidth - w - 8));
      var top = Math.max(8, Math.min(r.bottom - h, win.innerHeight - h - 8));
      pop.style.left = Math.round(left) + "px";
      pop.style.top = Math.round(top) + "px";
    }
    function open() {
      pop.hidden = false;
      btn.setAttribute("aria-expanded", "true");
      place();
    }
    function close(refocus) {
      pop.hidden = true;
      btn.setAttribute("aria-expanded", "false");
      if (refocus) btn.focus();
    }
    btn.addEventListener("click", function (e) {
      if (e && e.stopPropagation) e.stopPropagation();
      if (pop.hidden) open(); else close(false);
    });
    doc.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !pop.hidden) close(true);
    });
    doc.addEventListener("click", function (e) {
      if (pop.hidden) return;
      var t = e.target;
      if (pop.contains(t) || btn.contains(t)) return;
      close(false);
    });
    if (win.addEventListener) win.addEventListener("resize", function () { if (!pop.hidden) place(); });
  }
  if (typeof module !== "undefined" && module.exports) module.exports = { init: init };
  if (typeof document !== "undefined" && typeof window !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { init(document, window); });
    else init(document, window);
  }
})();
