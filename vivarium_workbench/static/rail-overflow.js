// rail-overflow.js — height-responsive overflow for the left rail.
//
// When the viewport is too short to show every rail entry, the tail spills into a
// single pinned "⋯ More (n)" box so nothing is ever cut off below the fold; it flows
// back out when the window grows. This supersedes the old EXTENSIONS-only fixed-count
// overflow (that lived in rail-customize.js) with one mechanism spanning all groups.
//
// The pure fit math (computeFit) is unit-tested; the DOM layer (apply/init) is guarded
// so it is a no-op without a document / ResizeObserver (node, published bundle).
//
// Settings + About sit in the rail's PINNED footer (outside .viv-rail-scroll), and the
// brand sits above it, so they are never measured and never overflow — only the three
// groups' entries inside .viv-rail-scroll do.
(function (global) {
  'use strict';

  // Entries that can overflow: the same links/plugin-rows Customize manages.
  var ENTRY_SEL = '.viv-rail-link, .viv-plugin-row';
  var OVERFLOWED = 'viv-rail-overflowed';
  var HIDDEN = 'viv-rail-hidden';            // customize-hidden: not measured, not listed
  var MORE_RESERVE = 44;                     // px kept for the "⋯ More" button itself
  // Rail group (data-rail-group) that is KEPT preferentially: when the rail is too
  // short, lower-priority tabs spill into "More" BEFORE any EXTENSIONS entry, so an
  // installed plugin stays pinned on a laptop-height window instead of being the
  // first thing sacrificed (it sits in the bottom group, so a naive tail-overflow
  // dropped it first).
  var PRIORITY_GROUP = 'extensions';

  // How many leading entries fit in `available` px (greedy, in order). available <= 0
  // is the zero-height guard (rail not laid out / hidden tab): keep everything, never
  // hide the whole rail. Kept (exported, unit-tested) for back-compat; apply() uses
  // the priority-aware planFit below.
  function computeFit(entryHeights, available) {
    entryHeights = entryHeights || [];
    if (!(available > 0)) return { visibleCount: entryHeights.length };
    var used = 0, n = 0;
    for (var i = 0; i < entryHeights.length; i++) {
      used += entryHeights[i] || 0;
      if (used > available) break;
      n++;
    }
    return { visibleCount: n };
  }

  // Priority-aware fit: given each entry's height and whether it is a KEEP-priority
  // (EXTENSIONS) entry, return a boolean[] of which entries overflow. Priority entries
  // are fitted first (in order), then the budget is filled with the rest (in order);
  // whatever is left over spills. DOM order is untouched — only the flags move — so a
  // kept entry never jumps position. available <= 0 keeps everything (zero-height guard).
  function planFit(heights, keep, available) {
    heights = heights || [];
    var n = heights.length;
    var over = new Array(n);
    for (var z = 0; z < n; z++) over[z] = false;
    if (!(available > 0)) return over;
    var used = 0;
    // Two passes, each in DOM order: priority (EXTENSIONS) entries first so they claim
    // the budget, then everyone else fills what remains and the tail spills.
    for (var pass = 0; pass < 2; pass++) {
      var wantKeep = pass === 0;
      for (var i = 0; i < n; i++) {
        if (!!keep[i] !== wantKeep) continue;
        if (used + (heights[i] || 0) <= available) used += heights[i] || 0;
        else over[i] = true;
      }
    }
    return over;
  }

  function doc() { return global.document || null; }
  function railEl() {
    var d = doc(); if (!d) return null;
    return (d.querySelector && (d.querySelector('.viv-rail') || d.getElementById('viv-rail'))) || null;
  }
  // A measured "unit" is a top-level rail entry — NOT one nested inside another entry.
  // A plugin row (.viv-plugin-row) wraps its panel launchers (.viv-rail-link), whose
  // height is already part of the row's offsetHeight; counting the nested links too
  // would double-count that plugin's height. So skip any ENTRY_SEL element that has an
  // ENTRY_SEL ancestor within the scroll container.
  function isTopLevel(e, scrollEl) {
    var p = e.parentElement;
    while (p && p !== scrollEl) {
      if (p.matches && p.matches(ENTRY_SEL)) return false;
      p = p.parentElement;
    }
    return true;
  }

  // The rail group an entry belongs to ('workspace' | 'study-tools' | 'extensions').
  function groupOf(e) {
    var g = e.closest && e.closest('[data-rail-group]');
    return (g && g.getAttribute && g.getAttribute('data-rail-group')) || '';
  }

  function visibleEntries(scrollEl) {
    var all = (scrollEl.querySelectorAll && scrollEl.querySelectorAll(ENTRY_SEL)) || [];
    var out = [];
    for (var i = 0; i < all.length; i++) {
      var e = all[i];
      if (e.classList && e.classList.contains(HIDDEN)) continue;   // customize-hidden
      if (e.hidden) continue;
      if (!isTopLevel(e, scrollEl)) continue;                      // nested panel → counted via its row
      out.push(e);
    }
    return out;
  }

  // Create (once) the pinned "⋯ More" button + its popover, right after the scroll
  // container. Returns { btn, pop, label } or null when no document.
  function ensureMoreBox(rail, scrollEl) {
    var d = doc(); if (!d || !d.createElement) return null;
    var btn = rail.querySelector && rail.querySelector('#viv-rail-more');
    if (btn) return { btn: btn, pop: rail.querySelector('#viv-rail-more-pop'),
      label: btn.querySelector && btn.querySelector('.viv-rail-more-label') };
    btn = d.createElement('button');
    btn.type = 'button';
    btn.id = 'viv-rail-more';
    btn.className = 'viv-rail-link viv-rail-more';
    btn.hidden = true;
    btn.innerHTML = '<span class="viv-rail-link-icon" aria-hidden="true">⋯</span>' +
      '<span class="viv-rail-link-label viv-rail-more-label">More</span>';
    var pop = d.createElement('div');
    pop.id = 'viv-rail-more-pop';
    pop.className = 'viv-rail-more-pop';
    pop.hidden = true;

    function closePop() {
      pop.hidden = true;
      if (closePop._doc) { d.removeEventListener('click', closePop._onDoc, true); closePop._doc = false; }
    }
    pop.__close = closePop;   // row clicks call this to dismiss after activating a tab

    function openPop() {
      // Float the popover (fixed) ABOVE the button so it overlays content instead of
      // pushing the rail's flex layout — which would shrink the scroll area, fire the
      // ResizeObserver, re-run apply() and churn/flicker the popover shut.
      var r = btn.getBoundingClientRect();
      pop.style.position = 'fixed';
      pop.style.left = Math.round(r.left) + 'px';
      pop.style.minWidth = Math.round(r.width) + 'px';
      pop.style.bottom = Math.round((global.innerHeight || 0) - r.top + 6) + 'px';
      pop.style.zIndex = '1000';
      pop.hidden = false;
      // Close on the NEXT outside click (defer so this opening click doesn't match).
      closePop._onDoc = function (e) {
        var t = e.target;
        if (t && t.closest && (t.closest('#viv-rail-more-pop') || t.closest('#viv-rail-more'))) return;
        closePop();
      };
      setTimeout(function () { d.addEventListener('click', closePop._onDoc, true); closePop._doc = true; }, 0);
    }
    btn.addEventListener('click', function (ev) {
      if (ev && ev.preventDefault) ev.preventDefault();
      if (ev && ev.stopPropagation) ev.stopPropagation();
      if (pop.hidden) openPop(); else closePop();
    });
    // Insert both just after the scroll container (pinned, above the footer).
    var parent = scrollEl.parentNode || rail;
    var next = scrollEl.nextSibling;
    if (parent.insertBefore) { parent.insertBefore(btn, next); parent.insertBefore(pop, next); }
    else { parent.appendChild(btn); parent.appendChild(pop); }
    return { btn: btn, pop: pop, label: btn.querySelector('.viv-rail-more-label') };
  }

  // Customize-hidden entries (viv-rail-hidden): intentionally dropped from the rail,
  // but still surfaced in the More popover so a hidden tab is never stranded. They
  // are not measured and never participate in the overflow split.
  function hiddenEntries(scrollEl) {
    var all = (scrollEl.querySelectorAll && scrollEl.querySelectorAll(ENTRY_SEL)) || [];
    var out = [];
    for (var i = 0; i < all.length; i++) {
      if (all[i].classList && all[i].classList.contains(HIDDEN) && isTopLevel(all[i], scrollEl)) out.push(all[i]);
    }
    return out;
  }

  // Mirror one entry into the More popover: a row that re-fires the real entry's
  // click (so page / dock / window activation is identical to the rail). A
  // customize-hidden entry gets a muted "hidden" tag so its state is clear.
  function moreRow(d, entry, markHidden) {
    var row = d.createElement('button');
    row.type = 'button';
    row.className = 'viv-rail-more-item' + (markHidden ? ' viv-rail-more-item-hidden' : '');
    var labelEl = entry.querySelector && entry.querySelector('.viv-rail-link-label, .viv-plugin-row-name');
    row.textContent = (labelEl && labelEl.textContent) || entry.id || 'Item';
    if (markHidden) {
      var tag = d.createElement('span');
      tag.className = 'viv-rail-more-hidden-tag';
      tag.textContent = 'hidden';
      tag.setAttribute('style', 'margin-left:8px;font-size:0.72em;color:#94a3b8;border:1px solid #e2e8f0;border-radius:9999px;padding:0 6px;vertical-align:middle');
      row.appendChild(tag);
    }
    row.addEventListener('click', function (ev) {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      if (entry.click) entry.click();
      var pop = d.getElementById && d.getElementById('viv-rail-more-pop');
      if (pop && pop.__close) pop.__close();   // dismiss after activating the tab
    });
    return row;
  }

  function headerAllowance(scrollEl) {
    var heads = (scrollEl.querySelectorAll && scrollEl.querySelectorAll('.viv-rail-group-head')) || [];
    var sum = 0;
    for (var i = 0; i < heads.length; i++) sum += heads[i].offsetHeight || 0;
    return sum;
  }

  // Measure + (re)apply the split. Idempotent: safe to call on load, resize, and after
  // customize / placement changes.
  function apply(rail) {
    rail = rail || railEl();
    if (!rail || !rail.querySelector) return;
    var scrollEl = rail.querySelector('.viv-rail-scroll') || rail;
    var entries = visibleEntries(scrollEl);
    // Reset prior split first so measurement reflects the full list.
    for (var i = 0; i < entries.length; i++) {
      if (entries[i].classList) entries[i].classList.remove(OVERFLOWED);
    }
    var avail = (scrollEl.clientHeight || 0) - headerAllowance(scrollEl);
    var heights = entries.map(function (e) { return e.offsetHeight || 0; });
    var keep = entries.map(function (e) { return groupOf(e) === PRIORITY_GROUP; });
    var total = heights.reduce(function (a, b) { return a + b; }, 0);
    var overflowing = avail > 0 && total > avail;
    // Priority-aware split: EXTENSIONS entries claim the budget first, so the tail that
    // spills comes from the lower-priority groups before any plugin.
    var over = planFit(heights, keep, overflowing ? avail - MORE_RESERVE : avail);
    var hidden = [];
    for (var j = 0; j < entries.length; j++) {
      if (over[j]) { if (entries[j].classList) entries[j].classList.add(OVERFLOWED); hidden.push(entries[j]); }
    }
    // The More popover lists BOTH height-overflowed entries AND customize-hidden
    // ones, so every off-rail tab is reachable from one place. The button shows
    // whenever either set is non-empty (so hidden tabs surface even with no overflow).
    var custHidden = hiddenEntries(scrollEl);
    var box = ensureMoreBox(rail, scrollEl);
    if (box) {
      var d = doc();
      if (box.pop) { box.pop.innerHTML = ''; }
      if (box.pop && d) {
        for (var k = 0; k < hidden.length; k++) box.pop.appendChild(moreRow(d, hidden[k], false));
        for (var m = 0; m < custHidden.length; m++) box.pop.appendChild(moreRow(d, custHidden[m], true));
      }
      var totalMore = hidden.length + custHidden.length;
      if (box.btn) box.btn.hidden = totalMore === 0;
      if (box.label) box.label.textContent = totalMore ? ('More (' + totalMore + ')') : 'More';
      if (!totalMore && box.pop) box.pop.hidden = true;
    }
  }

  var _inited = false;
  function init() {
    if (!doc()) return;
    apply();
    if (_inited) return;
    _inited = true;
    var rail = railEl();
    if (rail && global.ResizeObserver) {
      var scrollEl = (rail.querySelector && rail.querySelector('.viv-rail-scroll')) || rail;
      try { new global.ResizeObserver(function () { apply(); }).observe(scrollEl); } catch (e) { /* ignore */ }
    }
    if (global.addEventListener) {
      global.addEventListener('resize', function () { apply(); });
      global.addEventListener('viv:panel-layout', function () { apply(); });
    }
  }

  var api = { computeFit: computeFit, planFit: planFit, apply: apply, init: init };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.VivRailOverflow = api;

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
})(typeof window !== 'undefined' ? window : globalThis);
