// panel-dock.js — shared "dockable tool panel" behavior for the chat and process-code
// panels. PyCharm-style: a panel docks left / right / bottom, is drag-re-dockable by a
// handle, is edge-resizable, and publishes its footprint as CSS vars on <html> so
// fixed / viewport-height layouts leave room for it. Pure DOM glue over VivChatCore's
// dock math (DOCKS / validDock / dropZone / clampDock) — no chat- or code-specific logic
// lives here; each consumer passes its own labels, keys and open/close callbacks.
//
// Both #viv-ai-panel (chat.js) and #viv-code-rail (process-code.js) are built with this,
// so they gain identical docking, independently: chat can live on the right while code is
// on the bottom, both open at once. Launchers live on the left nav rail; closing a panel
// removes it from the flex flow and lights its rail tab off.
(function (global) {
  'use strict';
  var C = global.VivChatCore;                       // dock math; chat-core.js loads first

  function lsGet(k, d) { try { var v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }

  // One-time reset to the current panel defaults: BOTH the chat and the process-code
  // panel start docked RIGHT and CLOSED. Browsers that used earlier builds remember a
  // left/open state that otherwise sticks (the default only applies when nothing is
  // stored), so clear those four keys ONCE — then a flag lets later manual dock/open
  // choices persist. Runs at load, before either panel reads its stored state
  // (panel-dock.js loads before process-code.js and chat.js).
  try {
    if (localStorage.getItem('viv.panels.reset.v1') == null) {
      ['viv.ai.dock', 'viv.ai.open', 'viv.code.dock', 'viv.code.open'].forEach(function (k) {
        localStorage.removeItem(k);
      });
      localStorage.setItem('viv.panels.reset.v1', '1');
    }
    // v2: the dock-layout storage changed from a flat per-side order
    // (`viv.dock.order` = {side: [key,...]}) to a multi-lane model (side-by-side
    // columns), and the per-side stack sizes/grows gained a lane dimension.
    // A browser upgraded from an earlier build still holds the OLD-shape layout,
    // which wedges the new engine — panels pile onto one dock at a stale width,
    // so they overlap, look unresponsive, and resist dragging (no exception; it's
    // a silent layout corruption). Clear the format-changed layout keys ONCE so
    // the panels fall back to their defaults; later dock/drag choices re-persist
    // in the new shape. Open/collapsed prefs (viv.*.userset / .open / .dock) are
    // untouched — only the layout geometry is stale.
    if (localStorage.getItem('viv.panels.reset.v2') == null) {
      Object.keys(localStorage).forEach(function (k) {
        if (k === 'viv.dock.order' || k.indexOf('viv.stack.') === 0) {
          localStorage.removeItem(k);
        }
      });
      localStorage.setItem('viv.panels.reset.v2', '1');
    }
  } catch (e) { /* private mode — the right/closed defaults already apply */ }

  // Default starting layout (first load, or after a "Reset panel layout"): Registry
  // and Studies share the left dock as a single TAB GROUP, both open — the two core
  // browse tools are one tab apart, and navigating between their pages just switches
  // the active tab (see routeSwitch) instead of closing one. Runs once (sentinel),
  // at load, BEFORE either panel reads its stored open/dock state, and only when the
  // user has no dock order of their own (an existing layout is never overwritten).
  // The sentinel is cleared by _vivResetPanels, so "Reset panel layout" returns here.
  try {
    if (localStorage.getItem('viv.panels.seed.v1') == null) {
      localStorage.setItem('viv.panels.seed.v1', '1');
      if (localStorage.getItem('viv.dock.order') == null) {
        localStorage.setItem('viv.studies.dock', 'left');
        localStorage.setItem('viv.registry.dock', 'left');
        localStorage.setItem('viv.studies.open', '1');
        localStorage.setItem('viv.registry.open', '1');
        localStorage.setItem('viv.dock.order',
          JSON.stringify({ left: [{ t: ['studies', 'registry'], active: 'studies' }] }));
      }
    }
  } catch (e) { /* private mode — defaults apply without persistence */ }

  // User-facing recovery: clear remembered LAYOUT state (panel open / dock side /
  // size / lane geometry, perspective view-sets, center tabs, rail customization)
  // and reload, returning every window, dock and perspective to its shipped default
  // layout — e.g. Registry docked left in the Process perspective. Wired to the
  // "Reset to default layout" button in Settings; also the clean recovery from the
  // stale-state drift the one-time schema reset patches.
  //
  // It is a LAYOUT reset, not a factory wipe: the user's theme and registry search
  // survive (KEEP). The viv.panels.reset.* flags are kept so one-time migrations
  // don't re-run.
  global._vivResetPanels = function () {
    try {
      var KEEP = { 'viv.theme': 1, 'viv.registry.query': 1 };
      Object.keys(localStorage).forEach(function (k) {
        if (k.indexOf('viv.') === 0 && k.indexOf('viv.panels.reset.') !== 0 && !KEEP[k]) {
          localStorage.removeItem(k);
        }
      });
    } catch (e) { /* private mode — nothing persisted to clear */ }
    location.reload();
  };

  function svg(inner) {
    return '<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" ' +
      'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + inner + '</svg>';
  }
  // Dock glyphs (a framed window with the panel edge highlighted) — the same marks the
  // chat's own dock menu uses, so both dock menus read identically.
  var DOCK_GLYPH = {
    left:   svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>'),
    right:  svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/>'),
    bottom: svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 14h18"/>'),
    top:    svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18"/>'),
  };
  // Pop-out shares the dock dropdown (one "move this panel" menu) instead of a
  // separate header button.
  var POPOUT_GLYPH = svg('<path d="M14 3h7v7"/><path d="M10 14L21 3"/><path d="M21 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5"/>');

  // A single shared dock dropdown (only one open at a time). Uses the chat's .vp-pop /
  // .vp-pop-item chrome so it matches the rest of the panel UI.
  var openMenu = null;
  function closeMenu() {
    if (!openMenu) return;
    openMenu.remove(); openMenu = null;
    document.removeEventListener('mousedown', _onDoc, true);
    document.removeEventListener('keydown', _onKey, true);
  }
  function _onDoc(ev) { if (openMenu && !openMenu.contains(ev.target)) closeMenu(); }
  function _onKey(ev) { if (ev.key === 'Escape') closeMenu(); }

  // ── Shared dock registry + per-side order ──────────────────────────────────
  // Panels are independent instances; to reorder/swap two panels docked on the
  // same side (iTerm-style) a drag must see its siblings and a shared order. Each
  // make() registers its instance; order persists in localStorage per side.
  var REGISTRY = [];
  // Every place a panel can be docked: the four edges PLUS the center (the main window
  // as a dock zone). The lane/tab-group persistence is generic over the side name, so
  // 'center' reuses sideLanes/replaceSide/removeFromSide unchanged; only its container
  // placement and sizing are special-cased (ensureStack, no edge grip, no size clamp).
  var ALL_SIDES = ['left', 'right', 'top', 'bottom', 'center'];
  function loadOrder() { try { return JSON.parse(localStorage.getItem('viv.dock.order') || '{}') || {}; } catch (e) { return {}; } }
  function saveOrder(o) { try { localStorage.setItem('viv.dock.order', JSON.stringify(o)); } catch (e) { /* private mode */ } }
  // Per-side layout is a list of LANES. On a left/right side a lane is a COLUMN and
  // lanes sit side by side; on a top/bottom band a lane is a ROW and lanes stack.
  // Each lane is an ordered list of panel keys stacked along the side's main axis.
  // Legacy flat ['a','b'] (one column) normalizes to [['a','b']] — one lane renders
  // exactly like the pre-lanes single-column layout.
  // A lane member is a bare panel key (string) OR a tab GROUP {t:[key,...], active:key}.
  function laneItemKeys(item) { return typeof item === 'string' ? [item] : (item && Array.isArray(item.t) ? item.t.slice() : []); }
  function normalizeLane(lane) {
    var seen = {}, out = [];
    (lane || []).forEach(function (item) {
      if (typeof item === 'string') {
        if (!seen[item]) { seen[item] = 1; out.push(item); }
        return;
      }
      if (!item || !Array.isArray(item.t)) return;
      var t = item.t.filter(function (k) { if (seen[k]) return false; seen[k] = 1; return true; });
      if (!t.length) return;
      out.push({ t: t, active: t.indexOf(item.active) >= 0 ? item.active : t[0] });
    });
    return out;
  }
  function sideLanes(side) {
    var a = loadOrder()[side];
    if (!Array.isArray(a) || !a.length) return [];
    if (!Array.isArray(a[0])) a = [a];                            // legacy flat → one lane
    return a.map(function (l) { return normalizeLane(Array.isArray(l) ? l : []); }).filter(function (l) { return l.length; });
  }
  function setSideLanes(side, lanes) {
    var clean = (lanes || []).map(function (l) { return (l || []).slice(); }).filter(function (l) { return l.length; });
    var o = loadOrder(); if (clean.length) o[side] = clean; else delete o[side]; saveOrder(o);
  }
  function laneKeys(l) { return l.reduce(function (acc, it) { return acc.concat(laneItemKeys(it)); }, []); }
  function sideKeys(side) { return sideLanes(side).reduce(function (acc, l) { return acc.concat(laneKeys(l)); }, []); }   // flattened (back-compat)
  function setSideKeys(side, keys) { setSideLanes(side, keys && keys.length ? [keys] : []); }                    // single-lane setter
  function laneOf(side, key) { var ls = sideLanes(side); for (var i = 0; i < ls.length; i++) if (laneKeys(ls[i]).indexOf(key) >= 0) return i; return -1; }
  function groupOf(side, key) {
    var ls = sideLanes(side);
    for (var i = 0; i < ls.length; i++) for (var j = 0; j < ls[i].length; j++) {
      var it = ls[i][j]; if (typeof it !== 'string' && it.t.indexOf(key) >= 0) return it;
    }
    return null;
  }
  // Pull key out of one lane's items; a group left with one member dissolves to a bare key,
  // with zero it vanishes. Returns {lane, changed}.
  function pullKey(lane, key) {
    var changed = false, out = [];
    lane.forEach(function (it) {
      if (typeof it === 'string') { if (it === key) changed = true; else out.push(it); return; }
      var i = it.t.indexOf(key);
      if (i < 0) { out.push(it); return; }
      changed = true;
      var t = it.t.filter(function (k) { return k !== key; });
      if (t.length === 1) out.push(t[0]);
      else if (t.length > 1) {
        // Removing the ACTIVE member follows the same rule as closing it: right neighbor, else left.
        var na = it.active === key ? activeAfterClose(it, key) : it.active;
        out.push({ t: t, active: t.indexOf(na) >= 0 ? na : t[0] });
      }
    });
    return { lane: out, changed: changed };
  }
  function removeFromSide(side, key) {
    var ls = sideLanes(side), changed = false;
    ls = ls.map(function (l) { var r = pullKey(l, key); if (r.changed) changed = true; return r.lane; });
    if (changed) setSideLanes(side, ls);
  }
  function detachFromTab(side, key) { if (groupOf(side, key)) removeFromSide(side, key); }
  function setActiveTab(side, key) {
    var g = groupOf(side, key); if (!g) return;
    g.active = key;
    // g belongs to a fresh sideLanes() read; rewrite the whole side with it applied
    var ls = sideLanes(side);
    ls.forEach(function (l) { l.forEach(function (it) { if (typeof it !== 'string' && it.t.indexOf(key) >= 0) it.active = key; }); });
    setSideLanes(side, ls);
  }
  function mergeIntoTab(side, dragKey, relKey) {
    if (dragKey === relKey || laneOf(side, relKey) < 0) return;
    ALL_SIDES.forEach(function (s) { removeFromSide(s, dragKey); });
    var ls = sideLanes(side);
    for (var i = 0; i < ls.length; i++) for (var j = 0; j < ls[i].length; j++) {
      var it = ls[i][j];
      if (typeof it === 'string') {
        if (it !== relKey) continue;
        ls[i][j] = { t: [relKey, dragKey], active: dragKey };
      } else {
        if (it.t.indexOf(relKey) < 0) continue;
        it.t.push(dragKey); it.active = dragKey;
      }
      setSideLanes(side, ls); return;
    }
  }
  function ensureInOrder(side, key) {
    if (laneOf(side, key) >= 0) return;
    var ls = sideLanes(side);
    if (side === 'center') {
      // Center panels are TABS, never a vertical split: fold every center panel into a
      // single tab group (the main window shows one at a time), the new one active.
      var keys = (ls[0] ? laneKeys(ls[0]) : []).concat([key]);
      setSideLanes(side, keys.length > 1 ? [[{ t: keys, active: key }]] : [[key]]);
      return;
    }
    if (!ls.length) ls.push([]);
    ls[ls.length - 1].push(key); setSideLanes(side, ls);          // append to the last lane
  }
  function dropFromAllSides(key, exceptSide) {
    ALL_SIDES.forEach(function (s) { if (s !== exceptSide) removeFromSide(s, key); });
    // Same-side edge drop of a GROUPED member: pull it out of its group (ungrouped keeps its slot).
    if (exceptSide && groupOf(exceptSide, key)) removeFromSide(exceptSide, key);
  }
  // Index of the lane ITEM (bare key or group) that contains key, or -1.
  function laneItemIndex(lane, key) { for (var i = 0; i < lane.length; i++) if (laneItemKeys(lane[i]).indexOf(key) >= 0) return i; return -1; }
  // Insert key as its own item before/after the item holding relKey (group-aware); unknown relKey
  // appends to the last lane. Mutates + returns lanes.
  function insertKeyRelative(lanes, relKey, key, after) {
    var li = -1, at = -1;
    for (var i = 0; i < lanes.length && li < 0; i++) { var x = laneItemIndex(lanes[i], relKey); if (x >= 0) { li = i; at = x; } }
    if (li < 0) { if (!lanes.length) lanes.push([]); lanes[lanes.length - 1].push(key); }
    else lanes[li].splice(after ? at + 1 : at, 0, key);
    return lanes;
  }
  // After closing closedKey from a group, which member becomes active: the active one if it
  // survives, else the right neighbor, else the left, else null.
  function activeAfterClose(group, closedKey) {
    var t = group.t, i = t.indexOf(closedKey);
    if (i < 0 || group.active !== closedKey) return group.active;
    if (t.length < 2) return null;
    return i + 1 < t.length ? t[i + 1] : t[i - 1];
  }
  function registryFor(key) { for (var i = 0; i < REGISTRY.length; i++) if (REGISTRY[i].key === key) return REGISTRY[i]; return null; }
  // Rects of the OTHER open docked panels (for the drop-target hit test).
  function otherPanelRects(exceptKey) {
    function q(el, sel) { return (el && el.querySelector) ? el.querySelector(sel) : null; }
    function hgt(el) { if (!el || !el.getBoundingClientRect) return 0; var b = el.getBoundingClientRect(); return (b.height !== undefined) ? b.height : (b.bottom - b.top); }
    var out = [];
    REGISTRY.forEach(function (e) {
      if (e.key === exceptKey || !e.isOpen()) return;
      var host = e.panel, tb, par = e.panel.parentNode;
      if (par && par.classList && par.classList.contains('vp-tabgroup')) {
        // Grouped member: its own title bar is hidden; the group's bar is the .vp-tabs strip.
        // Report the visible (active) member as the whole wrapper; inactive members are display:none.
        if (e.panel.classList.contains('vp-tab-inactive')) return;
        host = par; tb = hgt(q(par, '.vp-tabs'));
      } else tb = hgt(q(e.panel, '.vp-titlebar'));
      var r = host.getBoundingClientRect();
      out.push({ key: e.key, side: e.getDock(), left: r.left, top: r.top, right: r.right, bottom: r.bottom, tb: tb || 0 });
    });
    return out;
  }
  // Merge dragKey into relKey's tab group (pure model + re-layout); returns relKey's side or null.
  function mergeTabs(dragKey, relKey) {
    var rel = registryFor(relKey); if (!rel) return null;
    var side = rel.getDock();
    mergeIntoTab(side, dragKey, relKey);
    replaceAllSides();
    return side;
  }

  // ── Per-side stack containers (iTerm-style same-side splitting) ──────────────
  // A dock side with ≥1 open panel holds a .vp-stack flex container. On a vertical
  // side (left / right) the stack is a COLUMN — its panels split top↔bottom; on a
  // horizontal band (top / bottom) it is a ROW — its panels split left↔right. The
  // container carries the side's OUTER size (column width / band height); each
  // panel's flex-grow carries its share of the split, and a .vp-stack-sizer bar
  // between two panels drags that ratio. One panel on a side → the container is
  // simply a sized wrapper (same footprint as before stacking existed).
  var STACKS = {};                 // side -> container element
  var _layout = null, _main = null;
  function layoutEl() { return (_layout && _layout.isConnected) ? _layout : (_layout = document.querySelector('.viv-layout')); }
  function mainElGet() { return (_main && _main.isConnected) ? _main : (_main = document.querySelector('.viv-main')); }
  function isVertSide(side) { return side === 'bottom' || side === 'top'; }   // height-sized band (row stack)
  function stackSizeKey(side) { return 'viv.stack.' + side + '.size'; }
  function stackGrowKey(side) { return 'viv.stack.' + side + '.grows'; }
  function stackGrows(side) { try { return JSON.parse(lsGet(stackGrowKey(side), '{}')) || {}; } catch (e) { return {}; } }
  // Per-lane cross-axis grow share (keyed by lane index; reset on structural change).
  function stackLaneGrowKey(side) { return 'viv.stack.' + side + '.lanegrows'; }
  function stackLaneGrows(side) { try { return JSON.parse(lsGet(stackLaneGrowKey(side), '{}')) || {}; } catch (e) { return {}; } }
  function defaultSideSize(side) { return isVertSide(side) ? 320 : 360; }

  // ── Main-surface floor ─────────────────────────────────────────────────────
  // Two panels docked on opposite sides (e.g. Studies left + Study right) can each
  // take up to clampDock's 88%, summing past the window and collapsing the flex-grow
  // .viv-main to zero — the main view (Investigate) vanishes with no way back. These
  // keep it: the opposing docks are shrunk so main always keeps at least MAIN_MIN px,
  // and when main is squeezed that thin it shows a click-to-expand bar.
  var MAIN_MIN = 44;              // px the main column always keeps horizontally (the bar lives here)
  var MAIN_MIN_V = 120;          // px the main content keeps vertically (top+bottom bands)
  var MAIN_COLLAPSE_AT = 160;    // main this narrow (px) → show the expand bar over it
  var _mainBar = null;

  // Pure: given two opposing dock sizes and the window extent, return sizes that
  // leave `mainMin` for the surface between them — proportional shrink when over,
  // untouched when they already fit. Never negative.
  function fitDocks(a, b, total, mainMin) {
    a = Math.max(0, a || 0); b = Math.max(0, b || 0);
    var budget = Math.max(0, (total || 0) - (mainMin || 0));
    var sum = a + b;
    if (sum <= budget || sum <= 0) return { a: a, b: b };
    var k = budget / sum;
    return { a: Math.floor(a * k), b: Math.floor(b * k) };
  }

  function sideHasOpen(side) {
    for (var i = 0; i < REGISTRY.length; i++) {
      var e = REGISTRY[i];
      if (e.isOpen() && e.getDock() === side) return true;
    }
    return false;
  }
  // The size a side's stack currently occupies (0 when it has no open panel).
  function appliedSize(side) {
    if (!sideHasOpen(side)) return 0;
    var s = STACKS[side]; if (!s || !s.style) return 0;
    var v = parseFloat(isVertSide(side) ? s.style.height : s.style.width);
    return v > 0 ? v : 0;
  }
  // The size a side's stack ACTUALLY RENDERS at — the rendered box, not just the
  // inline style. A dock placed/restored without an explicit px width reads 0 from
  // appliedSize yet still squeezes the main surface via its content width; measuring
  // the real box lets enforceMainFloor shrink it. Falls back to the inline size when
  // the element can't be measured (e.g. the faked DOM in unit tests).
  function measuredSize(side) {
    if (!sideHasOpen(side)) return 0;
    var s = STACKS[side]; if (!s) return 0;
    var r = s.getBoundingClientRect ? s.getBoundingClientRect() : null;
    var v = r ? (isVertSide(side) ? r.height : r.width) : 0;
    return v > 0 ? v : appliedSize(side);
  }
  function otherSide(side) {
    return side === 'left' ? 'right' : side === 'right' ? 'left' : side === 'top' ? 'bottom' : 'top';
  }
  // Horizontal space the left dock + main + right dock actually SHARE: the layout row
  // minus its other children (the nav rail, parked panels, …). Using window width here
  // would ignore the ~190px rail and let main overflow to zero.
  function layoutAvailWidth() {
    var L = layoutEl(), M = mainElGet();
    if (!L) return innerWidth || 0;
    var total = L.clientWidth || innerWidth || 0;
    var kids = L.children || [];
    for (var i = 0; i < kids.length; i++) {
      var c = kids[i];
      if (c === M || c === STACKS.left || c === STACKS.right) continue;
      var r = (c && c.getBoundingClientRect) ? (c.getBoundingClientRect().width || 0) : 0;
      total -= r;
    }
    return Math.max(0, total);
  }
  // Vertical space top + main + bottom share — the top/bottom bands live inside main.
  function layoutAvailHeight() {
    var M = mainElGet();
    return (M && M.clientHeight) ? M.clientHeight : (innerHeight || 0);
  }
  // The most a side may take while the opposite side + the main floor still fit —
  // used to RESIST a resize drag at the point main would start to disappear.
  function maxSideSize(side) {
    var total = isVertSide(side) ? layoutAvailHeight() : layoutAvailWidth();
    var floorMin = isVertSide(side) ? MAIN_MIN_V : MAIN_MIN;
    return Math.max(0, total - appliedSize(otherSide(side)) - floorMin);
  }

  // Re-expand the main view: shrink the open side docks (proportionally) so the
  // surface gets ~half the window back, and persist so the change sticks.
  function expandMain() {
    var lw = appliedSize('left'), rw = appliedSize('right');
    var sum = lw + rw; if (sum <= 0) return;
    var budget = Math.max(0, Math.floor(layoutAvailWidth() * 0.5));   // leave main ~half the shared space
    if (sum <= budget) return;
    var k = budget / sum;
    if (lw > 0 && STACKS.left) { var nl = Math.floor(lw * k); STACKS.left.style.width = nl + 'px'; lsSet(stackSizeKey('left'), String(nl)); }
    if (rw > 0 && STACKS.right) { var nr = Math.floor(rw * k); STACKS.right.style.width = nr + 'px'; lsSet(stackSizeKey('right'), String(nr)); }
    enforceMainFloor();
  }

  function mainBarEl() {
    var M = mainElGet(); if (!M) return null;
    if (_mainBar && _mainBar.isConnected) return _mainBar;
    var b = document.createElement('div');
    b.className = 'viv-main-bar'; b.hidden = true; b.style.display = 'none';
    b.setAttribute('role', 'button'); b.setAttribute('tabindex', '0');
    b.setAttribute('aria-label', 'Expand the main view');
    b.title = 'Expand the main view';
    b.innerHTML = '<span class="vmb-icon" aria-hidden="true">\u2922</span><span class="vmb-label">Main</span>';
    b.addEventListener('click', function (e) { e.stopPropagation(); expandMain(); });
    b.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); expandMain(); } });
    M.appendChild(b);
    _mainBar = b;
    return b;
  }
  function updateMainBar(mainW, availW) {
    var b = mainBarEl(); if (!b) return;
    // Show the expand bar whenever the main surface is at/under the collapse
    // threshold — INCLUDING when it is squeezed to exactly 0 (the worst case, which
    // the old `mainW > 0` guard wrongly suppressed). Guard instead on a MEASURED
    // layout (availW > 0): during init / while the shell is hidden the layout is
    // 0-wide and mainW computes to 0, which is not a real collapse.
    var collapsed = (availW > 0) && mainW <= MAIN_COLLAPSE_AT;
    b.hidden = !collapsed;
    // Drive display inline too: a stylesheet `.viv-main-bar{display:flex}` (author rule)
    // beats the UA [hidden] rule, so relying on `hidden` alone left the bar always on.
    b.style.display = collapsed ? 'flex' : 'none';
    var M = mainElGet(); if (M && M.classList) M.classList.toggle('viv-main-collapsed', collapsed);
  }

  // Shrink opposing docks so the main surface keeps its floor, both axes; then
  // reflect the horizontal result in the collapse bar. Idempotent and cheap.
  function enforceMainFloor() {
    if (inPopoutOrMobile()) return;   // mobile docks are full-screen sheets, not sized stacks
    var M = mainElGet(); if (!M) return;
    var availW = layoutAvailWidth();
    var lw = measuredSize('left'), rw = measuredSize('right');
    var hf = fitDocks(lw, rw, availW, MAIN_MIN);
    if (STACKS.left && lw > 0 && hf.a !== lw) STACKS.left.style.width = hf.a + 'px';
    if (STACKS.right && rw > 0 && hf.b !== rw) STACKS.right.style.width = hf.b + 'px';
    var availH = layoutAvailHeight();
    var tw = measuredSize('top'), bw = measuredSize('bottom');
    var vf = fitDocks(tw, bw, availH, MAIN_MIN_V);
    if (STACKS.top && tw > 0 && vf.a !== tw) STACKS.top.style.height = vf.a + 'px';
    if (STACKS.bottom && bw > 0 && vf.b !== bw) STACKS.bottom.style.height = vf.b + 'px';
    updateMainBar(availW - hf.a - hf.b, availW);
  }

  function ensureStack(side) {
    var s = STACKS[side];
    if (!s || !s.isConnected) {
      if (!s) { s = document.createElement('div'); s.className = 'vp-stack vp-stack-' + side; s.dataset.side = side; STACKS[side] = s; }
    }
    // The center stack fills the main content box (over the pages) and is NOT edge-sized:
    // it lives inside #viv-content so it sits between the top/bottom bands automatically,
    // and shows only when it holds panels (replaceSide toggles s.hidden).
    if (side === 'center') {
      var host = (document.getElementById && document.getElementById('viv-content')) ||
        (document.querySelector && document.querySelector('.viv-main'));
      if (host && host.appendChild) { if (host.style) host.style.position = host.style.position || 'relative'; if (s.parentNode !== host) host.appendChild(s); }
      return s;
    }
    var L = layoutEl(), M = mainElGet();
    if (!L || !M) return s;
    // Place the container in the correct layout slot (idempotent).
    if (side === 'left') { if (s.parentNode !== L || s.nextSibling !== M) L.insertBefore(s, M); }
    else if (side === 'right') { if (s.parentNode !== L || L.lastElementChild !== s) L.appendChild(s); }
    else if (side === 'top') { if (s.parentNode !== M || M.firstChild !== s) M.insertBefore(s, M.firstChild); }
    else { if (s.parentNode !== M || M.lastElementChild !== s) M.appendChild(s); }   // bottom
    var n = parseInt(lsGet(stackSizeKey(side), ''), 10);
    var sz = C.clampDock(side, (n > 0 ? n : defaultSideSize(side)), innerWidth, innerHeight);
    s.style.setProperty(isVertSide(side) ? 'height' : 'width', sz + 'px');
    enforceMainFloor();   // never let this (or the opposite) dock cover the main surface
    return s;
  }

  // A lane filtered to OPEN panels. A tab group keeps only its open members: >=2 stay a
  // group (active falls back to the first), exactly 1 collapses to a bare key, 0 vanishes.
  // (Render-time only — persisted lanes are untouched.)
  function filterLaneOpen(lane, openByKey) {
    var out = [];
    lane.forEach(function (it) {
      if (typeof it === 'string') { if (openByKey[it]) out.push(it); return; }
      var t = it.t.filter(function (k) { return openByKey[k]; });
      if (t.length === 1) out.push(t[0]);
      else if (t.length > 1) out.push({ t: t, active: t.indexOf(it.active) >= 0 ? it.active : t[0] });
    });
    return out;
  }
  function placePanel(e, side, mainFacing, grows) {
    e.panel.dataset.dock = side;
    e.panel.classList.toggle('vp-interior-lane', !mainFacing);   // hides the edge grip off the main-facing lane
    e.panel.style.flex = '';   // let the CSS (flex:var(--vp-grow) 1 0 !important) drive it
    e.panel.style.setProperty('--vp-grow', String(grows[e.key] > 0 ? grows[e.key] : 1));
  }
  function stripAct(chip, glyph, act, title, fn) {
    var x = document.createElement('span');
    x.className = 'vp-tab-' + act; x.dataset.tabAct = act; x.setAttribute('role', 'button');
    x.setAttribute('title', title); x.setAttribute('aria-label', title); x.textContent = glyph;
    x.addEventListener('click', function (ev) { if (ev && ev.stopPropagation) ev.stopPropagation(); fn(); });
    chip.appendChild(x);
  }
  // Close one member: if it was active, hand active to a neighbor among the OPEN members first.
  function closeTab(side, group, openByKey, k) {
    var g = { t: group.t.filter(function (m) { return openByKey[m] || m === k; }), active: group.active };
    var next = activeAfterClose(g, k);
    if (next && next !== group.active) setActiveTab(side, next);
    var e = openByKey[k]; if (e && e.close) e.close();
  }
  // A tab group: strip of one .vp-tab per member + the member panels. Inactive members are
  // hidden by CSS class ONLY (never panel.hidden — isOpen() is !panel.hidden, so they stay open).
  function renderTabGroup(side, group, openByKey, mainFacing, grows) {
    var g = document.createElement('div');
    g.className = 'vp-tabgroup'; g.dataset.side = side;
    g.style.setProperty('--vp-grow', String(grows[group.t[0]] > 0 ? grows[group.t[0]] : 1));
    var strip = document.createElement('div');
    strip.className = 'vp-tabs'; strip.setAttribute('role', 'tablist');
    g.appendChild(strip);
    group.t.forEach(function (k) {
      var e = openByKey[k], on = (k === group.active);
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'vp-tab' + (on ? ' active' : ''); b.dataset.key = k;
      b.setAttribute('role', 'tab'); b.textContent = e.label || k;
      b.addEventListener('click', function (ev) {
        if (ev && ev.target && ev.target.closest && ev.target.closest('[data-tab-act]')) return;
        if (e.didDrag && e.didDrag()) return;   // swallow the click that ends a chip drag
        setActiveTab(side, k); replaceSide(side);
      });
      if (on && e.popout) stripAct(b, '\u2197', 'popout', 'Pop out', function () { e.popout(); });
      stripAct(b, '\u00d7', 'close', 'Close tab', function () { closeTab(side, group, openByKey, k); });
      if (e.addDragHandle) e.addDragHandle(b);   // chip drags the MEMBER through its own dock pipeline
      strip.appendChild(b);
    });
    group.t.forEach(function (k) {
      var e = openByKey[k];
      placePanel(e, side, mainFacing, grows);
      e.panel.classList.add('vp-in-tabgroup');
      e.panel.classList.toggle('vp-tab-inactive', k !== group.active);
      g.appendChild(e.panel);
      if (e.onPlaced) e.onPlaced(side);
    });
    return g;
  }
  // One lane element from an already open-filtered lane (bare keys + group nodes).
  function buildLaneEl(side, lane, openByKey, mainFacing, grows, laneGrow) {
    var laneEl = document.createElement('div');
    laneEl.className = 'vp-stack-lane'; laneEl.dataset.side = side;
    laneEl.style.setProperty('--vp-lane-grow', String(laneGrow > 0 ? laneGrow : 1));
    lane.forEach(function (it, i) {
      if (i > 0) {
        var z = document.createElement('div');
        z.className = 'vp-stack-sizer'; z.dataset.side = side;
        laneEl.appendChild(z); initSizer(z, side, false);   // main-axis: resizes panels in the lane
      }
      if (typeof it !== 'string') { laneEl.appendChild(renderTabGroup(side, it, openByKey, mainFacing, grows)); return; }
      var e = openByKey[it];
      placePanel(e, side, mainFacing, grows);
      e.panel.classList.remove('vp-in-tabgroup', 'vp-tab-inactive');
      laneEl.appendChild(e.panel);                    // moves it here from wherever it was
      if (e.onPlaced) e.onPlaced(side);
    });
    return laneEl;
  }

  // Re-place every OPEN panel docked on `side` into that side's stack as LANES, in
  // persisted order, interleaving fresh within-lane sizers and between-lane sizers.
  // A side with no open panels hides its container so it reserves no space.
  function replaceSide(side) {
    var openByKey = {};
    REGISTRY.forEach(function (e) { if (e.isOpen() && e.getDock() === side) openByKey[e.key] = e; });
    // Persisted lanes, filtered to open panels; any freshly-docked open panel not yet
    // in a lane joins the last lane (or a first lane if none).
    var lanes = sideLanes(side).map(function (l) { return filterLaneOpen(l, openByKey); })
                               .filter(function (l) { return l.length; });
    var placed = {}; lanes.forEach(function (l) { l.forEach(function (it) { laneItemKeys(it).forEach(function (k) { placed[k] = 1; }); }); });
    Object.keys(openByKey).forEach(function (k) { if (!placed[k]) { if (!lanes.length) lanes.push([]); lanes[lanes.length - 1].push(k); } });

    var s = ensureStack(side);
    if (!s) return;
    // Tear down the prior lane/sizer wrappers WITHOUT detaching panel nodes: reparent
    // every panel back onto `s` first (so clearing wrappers never drops one), then drop
    // the empty wrappers. Hidden same-side panels stay as direct (hidden) children of s.
    Array.prototype.slice.call(s.querySelectorAll('.vp-dockable')).forEach(function (p) { s.appendChild(p); });
    Array.prototype.slice.call(s.querySelectorAll(':scope > .vp-stack-lane, :scope > .vp-lane-sizer')).forEach(function (el) { el.remove(); });
    var grows = stackGrows(side), laneGrows = stackLaneGrows(side);
    lanes.forEach(function (lane, li) {
      // Only ONE lane per side touches the main content area — that lane's panels
      // carry the side-edge grip (resize the whole side). Interior lanes would put
      // their edge grip right next to the lane sizer (two bars, two meanings), so
      // they hide it and rebalance via the lane sizer instead. Lanes flow in DOM
      // order (row/column, not reversed): main-facing is lane 0 for right/bottom
      // (main is to the left/above), the last lane for left/top.
      // The center fills the main box and resizes nothing, so no lane there is "main-facing"
      // (an edge grip would try to drag a side width that does not exist).
      var mainFacing = side !== 'center' && ((side === 'right' || side === 'bottom') ? (li === 0) : (li === lanes.length - 1));
      if (li > 0) {
        var lz = document.createElement('div');
        lz.className = 'vp-lane-sizer'; lz.dataset.side = side;
        s.appendChild(lz); initSizer(lz, side, true);     // cross-axis: resizes lanes
      }
      var laneEl = buildLaneEl(side, lane, openByKey, mainFacing, grows, laneGrows[li]);
      s.appendChild(laneEl);
    });
    s.hidden = !lanes.length;
  }
  function replaceAllSides() { ALL_SIDES.forEach(replaceSide); }

  // Persist the live flex-grow of each open panel on `side` (after a split drag).
  function persistGrows(side) {
    var o = stackGrows(side);
    REGISTRY.forEach(function (e) {
      if (!(e.isOpen() && e.getDock() === side)) return;
      // A tab-group member's share lives on its .vp-tabgroup wrapper (the sizer drags the wrapper).
      var host = (e.panel.parentNode && e.panel.parentNode.classList && e.panel.parentNode.classList.contains('vp-tabgroup')) ? e.panel.parentNode : e.panel;
      o[e.key] = parseFloat(host.style.getPropertyValue('--vp-grow')) || 1;
    });
    try { localStorage.setItem(stackGrowKey(side), JSON.stringify(o)); } catch (ex) { /* private mode */ }
  }

  // Persist the live cross-axis grow of each lane on `side` (keyed by lane index;
  // index-based, so a structural change (added/removed lane) resets the ratios).
  function persistLaneGrows(side) {
    var s = STACKS[side]; if (!s) return;
    var o = {};
    Array.prototype.slice.call(s.querySelectorAll(':scope > .vp-stack-lane')).forEach(function (laneEl, i) {
      o[i] = parseFloat(laneEl.style.getPropertyValue('--vp-lane-grow')) || 1;
    });
    try { localStorage.setItem(stackLaneGrowKey(side), JSON.stringify(o)); } catch (ex) { /* private mode */ }
  }

  // Drag a sizer to transfer flex-grow between the two siblings it separates, keeping
  // their combined share constant. A within-lane sizer (cross=false) moves --vp-grow
  // between two PANELS along the lane's main axis; a between-lane sizer (cross=true)
  // moves --vp-lane-grow between two LANES along the side's cross axis.
  function initSizer(z, side, cross) {
    // Panel sizer drags the side's main axis (vertical for left/right); a lane sizer
    // drags the cross axis (horizontal for left/right).
    var dragVertical = cross ? isVertSide(side) : !isVertSide(side);
    var growVar = cross ? '--vp-lane-grow' : '--vp-grow';
    z.addEventListener('mousedown', function (ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      var prev = z.previousElementSibling, next = z.nextElementSibling;
      if (!prev || !next) return;
      ev.preventDefault();
      document.body.classList.add('vp-dragging'); z.classList.add('dragging');
      var rp = prev.getBoundingClientRect(), rn = next.getBoundingClientRect();
      var sizeP = dragVertical ? rp.height : rp.width;
      var total = sizeP + (dragVertical ? rn.height : rn.width);
      var gP = parseFloat(prev.style.getPropertyValue(growVar)) || 1, gN = parseFloat(next.style.getPropertyValue(growVar)) || 1, gSum = gP + gN;
      var start = dragVertical ? ev.clientY : ev.clientX;
      function move(m) {
        var d = (dragVertical ? m.clientY : m.clientX) - start;
        var frac = Math.max(0.1, Math.min(0.9, (sizeP + d) / total));
        prev.style.setProperty(growVar, String(gSum * frac));
        next.style.setProperty(growVar, String(gSum * (1 - frac)));
      }
      function up() {
        document.body.classList.remove('vp-dragging'); z.classList.remove('dragging');
        document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up);
        if (cross) persistLaneGrows(side); else persistGrows(side);
        REGISTRY.forEach(function (e) { if (e.isOpen() && e.getDock() === side && e.syncVars) e.syncVars(); });
      }
      document.addEventListener('mousemove', move); document.addEventListener('mouseup', up);
    });
    // Shared grip treatment so a split sizer looks + behaves like an edge grip:
    // the same accent bar, keyboard focus + arrow-key nudge, and double-click to even
    // the split. (A split sizer sits between two open panels, so there is no
    // collapse/expand here — that lives on the edge grip.)
    z.classList.add('vp-grip');
    if (dragVertical) z.classList.add('vp-grip-h');   // horizontal bar (row-resize)
    z.setAttribute('role', 'separator');
    z.setAttribute('aria-orientation', dragVertical ? 'horizontal' : 'vertical');
    z.setAttribute('aria-label', cross ? 'Resize columns' : 'Resize panels');
    z.title = 'Drag to resize · double-click to even';
    z.tabIndex = 0;
    function splitEnds() {
      var prev = z.previousElementSibling, next = z.nextElementSibling;
      if (!prev || !next) return null;
      var gP = parseFloat(prev.style.getPropertyValue(growVar)) || 1,
          gN = parseFloat(next.style.getPropertyValue(growVar)) || 1;
      return { prev: prev, next: next, gP: gP, gN: gN, gSum: gP + gN };
    }
    function splitCommit(e, frac) {
      e.prev.style.setProperty(growVar, String(e.gSum * frac));
      e.next.style.setProperty(growVar, String(e.gSum * (1 - frac)));
      if (cross) persistLaneGrows(side); else persistGrows(side);
      REGISTRY.forEach(function (r) { if (r.isOpen() && r.getDock() === side && r.syncVars) r.syncVars(); });
    }
    z.addEventListener('dblclick', function (ev) {
      ev.preventDefault(); var e = splitEnds(); if (e) splitCommit(e, 0.5);   // even the split
    });
    z.addEventListener('keydown', function (k) {
      var inc = dragVertical ? { ArrowDown: 1, ArrowUp: -1 } : { ArrowRight: 1, ArrowLeft: -1 };
      if (inc[k.key] === undefined) return;
      k.preventDefault();
      var e = splitEnds(); if (!e) return;
      var frac = Math.max(0.1, Math.min(0.9, e.gP / e.gSum + inc[k.key] * (k.shiftKey ? 0.1 : 0.04)));
      splitCommit(e, frac);
    });
  }

  // opts: {
  //   panel, layout, mainEl,            required DOM nodes (.viv-layout + .viv-main)
  //   key,                              'ai' | 'code' — namespaces storage + CSS vars
  //   label, ghostIcon,                 drag-ghost text + optional leading SVG
  //   launcher,                         the left-rail <a> that toggles this panel
  //   resizeHandle,                     id or element of the edge resize grip
  //   dragHandles,                      [selector|element] that start a drag-to-dock
  //   defaultDock, defaultSize:{side,bottom},
  //   layoutEvent,                      extra window event to fire on footprint change
  //   onOpen, onClose, onDock, onResize callbacks
  // }
  function make(opts) {
    var panel = opts.panel, layout = opts.layout, mainEl = opts.mainEl;
    var key = opts.key;
    var V = function (suffix) { return '--viv-' + key + '-' + suffix; };
    var K = { dock: 'viv.' + key + '.dock', open: 'viv.' + key + '.open', w: 'viv.' + key + '.w', h: 'viv.' + key + '.h', collapsed: 'viv.' + key + '.collapsed' };
    // A panel may restrict which edges it docks to (opts.docks). The investigation
    // graph forbids 'top' so it can never push the investigation header off-screen.
    var ALLOWED = (opts.docks && opts.docks.length) ? opts.docks.filter(C.validDock) : C.DOCKS.slice();
    // opts.centerDock lets this panel dock into the main window (the center zone). It is
    // never a DEFAULT edge, so it is added only to the allow-list, not to `def` below.
    if (opts.centerDock && ALLOWED.indexOf('center') < 0) ALLOWED.push('center');
    function isAllowed(z) { return C.validDock(z) && ALLOWED.indexOf(z) >= 0; }
    var def = isAllowed(opts.defaultDock) ? opts.defaultDock : (isAllowed('right') ? 'right' : ALLOWED[0]);
    var dock = isAllowed(lsGet(K.dock, def)) ? lsGet(K.dock, def) : def;
    var justDragged = false;
    var collapsed = lsGet(K.collapsed, '0') === '1';
    var COLLAPSE_AT = 48;   // drag the resize edge below this (px) to collapse

    // Collapse the panel to a thin edge strip (body hidden, a small expand handle
    // shown via CSS .vp-collapsed); expand restores it. State is persisted.
    var COLLAPSED_PX = 16;   // thin edge strip width/height when collapsed
    function setCollapsed(c, persist) {
      collapsed = !!c;
      panel.classList.toggle('vp-collapsed', collapsed);
      // The per-side stack owns the OUTER size (its width/height is set inline by
      // the resize drag and by ensureStack). The .vp-collapsed CSS shrinks only the
      // PANEL to a 16px strip — so without also shrinking the stack, a panel that
      // had a drag width collapses into a 16px strip sitting inside a still-wide
      // stack, i.e. a wide blank gap. Shrink the stack to the strip on collapse, and
      // restore its persisted size on expand.
      var st = STACKS[dock];
      if (st) {
        var axis = isVertical(dock) ? 'height' : 'width';
        if (collapsed) {
          st.style.setProperty(axis, COLLAPSED_PX + 'px');
        } else {
          var n = parseInt(lsGet(stackSizeKey(dock), ''), 10);
          st.style.setProperty(axis, (n > 0 ? n : defaultSideSize(dock)) + 'px');
        }
      }
      if (persist) lsSet(K.collapsed, collapsed ? '1' : '0');
      syncVars();
      if (opts.onCollapse) opts.onCollapse(collapsed);
    }

    function isVertical(d) { return d === 'bottom' || d === 'top'; }   // height-sized docks
    function sizeKey(d) { return isVertical(d) ? K.h : K.w; }
    // Place this panel on `zone` and (re)lay out every side's stack. The per-side
    // .vp-stack container (see module scope) owns the outer size + ordering now, so
    // placing one panel re-flows all sides (a move vacates the old side's stack).
    function place(zone) {
      ensureInOrder(zone, key);
      replaceAllSides();
    }
    function isOpen() { return !panel.hidden; }
    // Publish the panel's footprint on <html> so fixed / 100vh layouts leave room for it.
    // The reserved space for a side is the whole stack (all same-side panels), so read
    // the side's .vp-stack rect when present, falling back to this panel's own rect.
    function syncVars() {
      var on = isOpen();
      var st = STACKS[dock];
      var r = (on && st && st.isConnected && !st.hidden) ? st.getBoundingClientRect() : panel.getBoundingClientRect();
      var root = document.documentElement.style;
      root.setProperty(V('left'),   on && dock === 'left'   ? Math.round(r.width) + 'px' : '0px');
      root.setProperty(V('right'),  on && dock === 'right'  ? Math.round(innerWidth - r.left) + 'px' : '0px');
      root.setProperty(V('rw'),     on && dock === 'right'  ? Math.round(r.width) + 'px' : '0px');
      root.setProperty(V('bottom'), on && dock === 'bottom' ? Math.round(r.height) + 'px' : '0px');
      root.setProperty(V('top'),    on && dock === 'top'    ? Math.round(r.height) + 'px' : '0px');
      window.dispatchEvent(new CustomEvent('viv:panel-layout', { detail: { key: key } }));
      if (opts.layoutEvent) window.dispatchEvent(new CustomEvent(opts.layoutEvent));
    }
    function setOpen(open) {
      panel.hidden = !open;
      // Re-flow every side on open AND close: closing must collapse this side's
      // stack (hide it so it reserves no space) and let <main> reclaim the room —
      // otherwise the closed panel's column stays as an empty gap.
      if (open) place(dock); else replaceAllSides();
      panel.classList.toggle('vp-collapsed', open && collapsed);
      document.body.classList.toggle('viv-' + key + '-open', open);
      lsSet(K.open, open ? '1' : '0');
      if (opts.launcher) {
        opts.launcher.classList.toggle('active', open);
        opts.launcher.setAttribute('aria-pressed', open ? 'true' : 'false');
      }
      syncVars();
      if (open && opts.onOpen) opts.onOpen();
      if (!open && opts.onClose) opts.onClose();
    }
    function dockTo(zone, persist) {
      if (!isAllowed(zone)) return;
      dock = zone;
      if (persist) lsSet(K.dock, zone);
      dropFromAllSides(key, zone);           // moving sides → drop stale order entries
      if (isOpen()) { place(zone); syncVars(); }
      // Docking INTO the center is an explicit user intent to show this panel in the main
      // window: announce it so the unified center strip makes it the active tab. (Generic
      // layout events can't be used for that — reconcile/restore also fire them.)
      if (zone === 'center' && global.dispatchEvent) {
        try { global.dispatchEvent(new CustomEvent('viv:center-dock', { detail: { key: key } })); } catch (e) { /* older DOM */ }
      }
      if (opts.onDock) opts.onDock(zone);
    }
    // Insert this panel INTO relKey's lane, before/after relKey (stack in the same
    // column / row — reorder / co-dock from a drag). Other lanes are preserved.
    function insertRelativeTo(side, relKey, after) {
      if (!isAllowed(side)) return;
      dock = side; lsSet(K.dock, side);
      dropFromAllSides(key, side);
      removeFromSide(side, key);
      var ls = insertKeyRelative(sideLanes(side), relKey, key, after);
      setSideLanes(side, ls);
      if (!isOpen()) setOpen(true); else { replaceAllSides(); syncVars(); }
      if (opts.onDock) opts.onDock(side);
    }
    // Place this panel in a NEW lane (column on left/right, row on top/bottom) before/
    // after relKey's lane — "dock beside" an already-docked panel.
    function splitLane(side, relKey, after) {
      if (!isAllowed(side)) return;
      dock = side; lsSet(K.dock, side);
      dropFromAllSides(key, side);
      removeFromSide(side, key);
      var ls = sideLanes(side);
      var li = laneOf(side, relKey); if (li < 0) li = ls.length - 1;
      ls.splice(after ? li + 1 : li, 0, [key]);
      setSideLanes(side, ls);
      if (!isOpen()) setOpen(true); else { replaceAllSides(); syncVars(); }
      if (opts.onDock) opts.onDock(side);
    }
    // Merge this panel into relKey's tab (group), docking on relKey's side.
    function tabWith(relKey) {
      var rel = registryFor(relKey); if (!rel || rel.key === key) return;
      var side = rel.getDock(); if (!isAllowed(side)) return;
      dock = side; lsSet(K.dock, side);
      mergeTabs(key, relKey);
      if (!isOpen()) setOpen(true); else { replaceAllSides(); syncVars(); }
      if (opts.onDock) opts.onDock(side);
    }
    // Swap this panel's position (side + order slot + size) with another panel's.
    function swapWith(otherKey) {
      var other = registryFor(otherKey); if (!other || other.key === key) return;
      var aSide = dock, bSide = other.getDock();
      if (!isAllowed(bSide) || !other.allows(aSide)) return;    // respect each panel's dock limits
      var aSize = lsGet(stackSizeKey(aSide), ''), bSize = other.sizeStr(bSide);
      // Exchange order slots IN PLACE — relabel the two keys within the lane
      // structure so a multi-lane (column/row) layout is preserved on swap.
      if (aSide === bSide) {
        setSideLanes(aSide, sideLanes(aSide).map(function (l) {
          return l.map(function (k) { return k === key ? otherKey : (k === otherKey ? key : k); });
        }));
      } else {
        setSideLanes(aSide, sideLanes(aSide).map(function (l) { return l.map(function (k) { return k === key ? otherKey : k; }); }));
        setSideLanes(bSide, sideLanes(bSide).map(function (l) { return l.map(function (k) { return k === otherKey ? key : k; }); }));
      }
      // Exchange sides + sizes.
      dock = bSide; lsSet(K.dock, bSide); if (bSize !== '') lsSet(stackSizeKey(bSide), bSize);
      other.setSideAndSize(aSide, aSize);
      replaceAllSides(); syncVars();
      if (opts.onDock) opts.onDock(bSide);
    }
    // Dropdown of Dock left / right / bottom, anchored under the header's dock button.
    function openDockMenu(anchor) {
      closeMenu();
      var menu = document.createElement('div');
      menu.className = 'vp-pop vp-dock-menu';
      menu.setAttribute('role', 'menu');
      var html = ALLOWED.map(function (z) {
        return '<button type="button" role="menuitemradio" aria-checked="' + (dock === z) + '" ' +
          'class="vp-pop-item' + (dock === z ? ' on' : '') + '" data-zone="' + z + '">' +
          DOCK_GLYPH[z] + '<span>Dock ' + z + '</span></button>';
      }).join('');
      // Pop-out + (when open) a "close / back inline" action, so this single
      // button is the one control for the whole panel: pick a side, pop out, or
      // close it back to the inline view.
      var extras = '';
      if (typeof opts.popout === 'function') {
        extras += '<button type="button" role="menuitem" class="vp-pop-item" data-act="popout">' +
          POPOUT_GLYPH + '<span>Pop out</span></button>';
      }
      if (isOpen()) {
        extras += '<button type="button" role="menuitem" class="vp-pop-item" data-act="close">' +
          '<span aria-hidden="true" style="display:inline-block;width:14px;text-align:center">▣</span>' +
          '<span>Back to inline</span></button>';
      }
      if (extras) html += '<div class="vp-pop-sep" role="separator"></div>' + extras;
      menu.innerHTML = html;
      document.body.appendChild(menu);
      var r = anchor.getBoundingClientRect();
      menu.style.top = Math.round(r.bottom + 4) + 'px';
      menu.style.left = Math.round(Math.min(r.left, innerWidth - menu.offsetWidth - 8)) + 'px';
      menu.addEventListener('click', function (ev) {
        if (ev.target.closest('[data-act="popout"]')) { closeMenu(); opts.popout(); return; }
        if (ev.target.closest('[data-act="close"]')) { closeMenu(); setOpen(false); return; }
        var b = ev.target.closest('[data-zone]'); if (!b) return;
        dockTo(b.getAttribute('data-zone'), true);
        if (!isOpen()) setOpen(true);
        closeMenu();
      });
      openMenu = menu;
      setTimeout(function () {
        document.addEventListener('mousedown', _onDoc, true);
        document.addEventListener('keydown', _onKey, true);
      }, 0);
    }

    // ── drag-to-dock (ghost chip + edge drop zones), like PyCharm tool windows ──
    function initDrag(handle) {
      var THRESH = 6;
      // `prog` = invoked programmatically (a center tab handing its drag to the real
      // dock engine via ctl.beginDrag): skip the button + interactive-control guards,
      // which only make sense for a genuine pointerdown on the handle.
      function startDrag(ev, prog) {
        if (!prog) {
          if (ev.button !== undefined && ev.button !== 0) return;
          // Don't start a dock drag from an interactive control living in the drag
          // handle — most importantly the zoom/detail/width SLIDERS in the graph
          // toolbar (dragging one must change zoom, not re-dock the panel). Buttons,
          // links, inputs, selects, textareas, labels and editable regions all keep
          // their own interactions.
          // A tab chip IS a button and is itself the handle; only its nested ×/↗ ([data-tab-act]) are excluded.
          var _ic = ev.target.closest && ev.target.closest(
              'button, a[href], input, select, textarea, label, [role="slider"], [contenteditable=""], [contenteditable="true"], [data-tab-act]');
          if (_ic && _ic !== handle) return;
        }
        if (ev.preventDefault) ev.preventDefault();   // don't begin a native text selection from the drag handle
        var x0 = ev.clientX, y0 = ev.clientY, ghost = null, zones = null, insEl = null, lblEl = null;
        var target = null, panels = null, active = false, centerZone = null;
        // The rect that triggers a center drop, set in mk() to EXACTLY the drawn
        // center zone (empty center → the middle gap; occupied center → the tab bar),
        // so compute() hit-tests the same region the user sees highlighted.
        var centerHit = null;
        // This panel can be dropped into the main window as a tab when it docks to the
        // center (opts.centerDock → isAllowed('center'), the engine hosts it in the center
        // stack) OR when it is a page-backed surface with a custom onCenterDrop transfer.
        var canCenter = isAllowed('center') || !!opts.onCenterDrop;
        // The main-window content area — the drop target for "dock into the center as a tab".
        function centerRect() {
          var c = document.getElementById('viv-content') || document.querySelector('.viv-main');
          return (c && c.getBoundingClientRect) ? c.getBoundingClientRect() : null;
        }
        function mk() {
          ghost = document.createElement('div');
          ghost.className = 'vp-ghost'; ghost.innerHTML = (opts.ghostIcon || '') + '<span>' + (opts.label || 'Panel') + '</span>';
          zones = document.createElement('div'); zones.className = 'vp-zones';
          zones.innerHTML = ['left', 'right', 'top', 'bottom'].filter(isAllowed).map(function (z) {
            return '<div class="vp-zone vp-zone-' + z + '" data-zone="' + z + '"><span>Dock ' + z + '</span></div>';
          }).join('');
          // A center-capable surface can dock INTO the main window. The edge zones keep
          // the dock-math bands (dropZone: left<33% · right>67% · top<20% · bottom>72%),
          // and the center target fills what's left — the dead MIDDLE where dropZone
          // returns null — so the five regions never overlap (the old full-content
          // center box sat on top of every edge band, piling up their borders/labels).
          // It is CONTEXT-SENSITIVE (the ask):
          //   • EMPTY center  → a box in the middle gap ("Dock here").
          //   • OCCUPIED center → the center tab BAR ("+ Add tab"); the middle stays a
          //     dead no-op (you add to the center via the bar), and the top edge band
          //     is trimmed to start below the bar so the two don't overlap.
          // compute() hit-tests centerHit, set to EXACTLY the drawn zone.
          if (canCenter) {
            var cr = centerRect();
            if (cr) {
              var strip = document.getElementById('viv-center-tabs');
              var occupied = !!(strip && !strip.hidden && strip.children && strip.children.length);
              centerZone = document.createElement('div');
              centerZone.className = 'vp-zone vp-zone-center';
              centerZone.setAttribute('data-zone', 'center');
              if (occupied) {
                // Anchor the "+ Add tab" target to the tab STRIP itself (sr), not to
                // #viv-content (cr) — the content pane starts BELOW the strip, so using
                // cr.top drew the highlight one row too low (below the tabs). Cover the
                // strip's own row, with a small floor so a very short strip stays hittable.
                var sr = strip.getBoundingClientRect();
                var barT = sr.top;
                var barB = Math.max(sr.bottom, sr.top + 28);
                centerHit = { l: cr.left, t: barT, r: cr.right, b: barB };
                centerZone.classList.add('vp-zone-center-bar');
                centerZone.style.cssText = 'left:' + cr.left + 'px;top:' + barT + 'px;width:' + (cr.right - cr.left) + 'px;height:' + (barB - barT) + 'px;';
                centerZone.innerHTML = '<span>+ Add tab</span>';
                // The bar spans the full content width, so push every edge band that
                // would meet it (top, and left/right when a top-dock has shoved the bar
                // down into their 20%–72% range) to START below the bar — no overlap.
                var bandTop = Math.max(innerHeight * 0.20, barB), bandBot = innerHeight * 0.72;
                var topZ = zones.querySelector('.vp-zone-top');
                var leftZ = zones.querySelector('.vp-zone-left');
                var rightZ = zones.querySelector('.vp-zone-right');
                var w33 = Math.round(innerWidth * 0.33), w67 = Math.round(innerWidth * 0.67);
                if (topZ) topZ.style.cssText = 'left:0;top:' + barB + 'px;width:' + innerWidth + 'px;height:' + Math.max(0, innerHeight * 0.20 - barB) + 'px;';
                if (leftZ) leftZ.style.cssText = 'left:0;top:' + bandTop + 'px;width:' + w33 + 'px;height:' + Math.max(0, bandBot - bandTop) + 'px;';
                if (rightZ) rightZ.style.cssText = 'left:' + w67 + 'px;top:' + bandTop + 'px;width:' + (innerWidth - w67) + 'px;height:' + Math.max(0, bandBot - bandTop) + 'px;';
              } else {
                // The middle gap dropZone leaves open: x∈[33%,67%], y∈[20%,72%] of the
                // viewport, clamped to the content area.
                var gl = Math.max(cr.left, innerWidth * 0.33), gr = Math.min(cr.right, innerWidth * 0.67);
                var gt = Math.max(cr.top, innerHeight * 0.20), gb = Math.min(cr.bottom, innerHeight * 0.72);
                centerHit = { l: gl, t: gt, r: gr, b: gb };
                centerZone.style.cssText = 'left:' + gl + 'px;top:' + gt + 'px;width:' + (gr - gl) + 'px;height:' + (gb - gt) + 'px;';
                centerZone.innerHTML = '<span>Dock here</span>';
              }
              zones.appendChild(centerZone);
            }
          }
          insEl = document.createElement('div'); insEl.className = 'vp-insert-line'; insEl.hidden = true;
          lblEl = document.createElement('div'); lblEl.className = 'vp-drop-label'; lblEl.hidden = true;   // says what the drop does
          document.body.appendChild(zones); document.body.appendChild(insEl); document.body.appendChild(lblEl); document.body.appendChild(ghost);
        }
        function rectFor(k) { for (var i = 0; i < panels.length; i++) if (panels[i].key === k) return panels[i]; return null; }
        function render() {
          // Edge zones highlight only for an 'edge' target.
          Array.prototype.forEach.call(zones.children, function (z) {
            z.classList.toggle('on', !!target && target.kind === 'edge' && z.getAttribute('data-zone') === target.side);
          });
          if (centerZone) centerZone.classList.toggle('on', !!target && target.kind === 'center');
          var showInd = !!(target && (target.kind === 'insert' || target.kind === 'split'));
          var showTab = !!(target && target.kind === 'tab' && rectFor(target.relKey));
          insEl.hidden = !(showInd || showTab); lblEl.hidden = !(showInd || showTab);
          if (showTab) {
            // Highlight the target's title-bar band (the tab drop zone) and say "Tab".
            var tr = rectFor(target.relKey);
            insEl.style.cssText = 'left:' + tr.left + 'px;top:' + tr.top + 'px;width:' + (tr.right - tr.left) + 'px;height:' + Math.max(tr.tb, 4) + 'px;opacity:.45;';
            lblEl.textContent = 'Tab';
            var tcx = (tr.left + tr.right) / 2, tcy = tr.top + Math.max(tr.tb, 4) / 2;
            lblEl.style.cssText = 'left:' + Math.round(tcx) + 'px;top:' + Math.round(tcy) + 'px;';
          }
          if (showInd) {
            var r = rectFor(target.relKey); if (r) {
              var vert = (target.side === 'left' || target.side === 'right');
              // 'insert' = stack in the lane → a line along the MAIN-axis edge;
              // 'split' = a new lane beside the panel → a line along the CROSS-axis edge.
              var horizLine = (target.kind === 'insert') ? vert : !vert;   // full-width bar vs full-height bar
              var lx, ly;
              if (horizLine) { var yy = target.after ? r.bottom : r.top;
                insEl.style.cssText = 'left:' + r.left + 'px;top:' + (yy - 2) + 'px;width:' + (r.right - r.left) + 'px;height:4px;';
                lx = (r.left + r.right) / 2; ly = yy; }
              else { var xx = target.after ? r.right : r.left;
                insEl.style.cssText = 'left:' + (xx - 2) + 'px;top:' + r.top + 'px;width:4px;height:' + (r.bottom - r.top) + 'px;';
                lx = xx; ly = (r.top + r.bottom) / 2; }
              // Label says exactly what the drop will do.
              var txt = (target.kind === 'split')
                ? (vert ? 'New column' : 'New row')
                : (vert ? (target.after ? 'Stack below' : 'Stack above')
                        : (target.after ? 'Stack right' : 'Stack left'));
              lblEl.textContent = txt;
              lblEl.style.cssText = 'left:' + Math.round(lx) + 'px;top:' + Math.round(ly) + 'px;';
              // The label is centered on (lx,ly) via translate(-50%,-50%), so a
              // line along a panel edge near the viewport border pushes half the
              // pill off-screen — "Stack above" / "Stack below" (and the left/right
              // variants) got clipped every time. Clamp the center so the whole
              // pill stays on-screen (measure now; it's already visible).
              var _lb = lblEl.getBoundingClientRect(), _m = 6;
              var _cx = Math.min(Math.max(lx, _lb.width / 2 + _m), innerWidth - _lb.width / 2 - _m);
              var _cy = Math.min(Math.max(ly, _lb.height / 2 + _m), innerHeight - _lb.height / 2 - _m);
              lblEl.style.left = Math.round(_cx) + 'px'; lblEl.style.top = Math.round(_cy) + 'px';
            }
          }
        }
        function compute(mx, my) {
          target = C.dropTarget(mx, my, innerWidth, innerHeight, panels);
          // Honor this panel's dock limits (e.g. graph forbids 'top').
          if (target && target.kind === 'edge' && !isAllowed(target.side)) target = null;
          if (target && (target.kind === 'insert' || target.kind === 'split') && !isAllowed(target.side)) target = null;
          // A tab target carries no side: validate the destination side of the target panel.
          if (target && target.kind === 'tab') { var _rel = registryFor(target.relKey); if (!_rel || !isAllowed(_rel.getDock())) target = null; }
          // Center override: pointer over the MIDDLE of the main content area (inset from
          // the edges, which still edge-dock) → dock into the center tab group. Only when
          // the drop would otherwise be an edge or nothing, so dropping onto an existing
          // panel (tab/insert/split) still wins.
          if (canCenter && centerZone && centerHit && (!target || target.kind === 'edge')) {
            if (mx >= centerHit.l && mx <= centerHit.r && my >= centerHit.t && my <= centerHit.b) {
              target = { kind: 'center' };
            }
          }
        }
        function move(m) {
          if (!active) { if (Math.hypot(m.clientX - x0, m.clientY - y0) < THRESH) return; active = true; panels = otherPanelRects(key); mk(); document.body.classList.add('vp-dragging'); }
          ghost.style.left = (m.clientX + 10) + 'px'; ghost.style.top = (m.clientY + 10) + 'px';
          compute(m.clientX, m.clientY); render();
        }
        function end(commit) {
          document.removeEventListener('pointermove', move); document.removeEventListener('pointerup', up, true);
          document.removeEventListener('pointercancel', cancel, true); window.removeEventListener('blur', cancel);
          document.removeEventListener('keydown', keyf, true);
          if (!active) return;
          document.body.classList.remove('vp-dragging'); ghost.remove(); zones.remove(); insEl.remove(); lblEl.remove();
          justDragged = true; setTimeout(function () { justDragged = false; }, 0);   // swallow the click after a drag
          if (commit && target) {
            if (target.kind === 'center') {
              // Prefer a real center dock (engine hosts the panel in the center stack);
              // fall back to a page-backed surface's custom transfer.
              if (isAllowed('center')) { dockTo('center', true); if (!isOpen()) setOpen(true); }
              else if (opts.onCenterDrop) opts.onCenterDrop();
            }
            else if (target.kind === 'edge') { dockTo(target.side, true); if (!isOpen()) setOpen(true); }
            else if (target.kind === 'insert') { insertRelativeTo(target.side, target.relKey, target.after); }
            else if (target.kind === 'split') { splitLane(target.side, target.relKey, target.after); }
            else if (target.kind === 'tab') { tabWith(target.relKey); }
          }
        }
        // The release position is authoritative (a fast flick may end far from the last move).
        function up(u) { if (active && u && u.clientX !== undefined) { compute(u.clientX, u.clientY); } end(true); }
        function cancel() { end(false); }
        function keyf(k) { if (k.key === 'Escape') { k.preventDefault(); end(false); } }
        document.addEventListener('pointermove', move); document.addEventListener('pointerup', up, true);
        document.addEventListener('pointercancel', cancel, true); window.addEventListener('blur', cancel);
        document.addEventListener('keydown', keyf, true);
      }
      handle.addEventListener('pointerdown', startDrag);
      handle.setAttribute('draggable', 'false');
      handle.addEventListener('dragstart', function (ev) { ev.preventDefault(); });   // no native drag stranding the ghost
      return startDrag;   // exposed so a center tab can begin this exact drag programmatically
    }
    // The edge resize handle drags the whole SIDE (its .vp-stack) bigger/smaller —
    // outer column width (left/right) or band height (top/bottom), shared by every
    // panel stacked there. Collapse-to-a-strip only applies when this panel is the
    // lone occupant of the side (collapsing one of a split is ambiguous).
    function soloOnSide() {
      return REGISTRY.filter(function (e) { return e.isOpen() && e.getDock() === dock; }).length <= 1;
    }
    function initResize() {
      var h = typeof opts.resizeHandle === 'string' ? document.getElementById(opts.resizeHandle) : opts.resizeHandle;
      if (!h) return;
      // Guarantee BOTH the positioning class (.vp-resize: absolute, on the panel's
      // main-facing edge) and the shared appearance (.vp-grip). The engine owns this
      // so an edge grip works regardless of what the template named its handle div —
      // a panel that still ships a bespoke handle class (e.g. after a merge where the
      // vp-resize rename didn't reach every div) is no longer left unpositioned.
      h.classList.add('vp-resize', 'vp-grip');
      h.addEventListener('mousedown', function (ev) {
        ev.preventDefault(); h.classList.add('dragging'); document.body.classList.add('vp-dragging');
        var st = STACKS[dock] || panel;
        var r0 = st.getBoundingClientRect();
        var canCollapse = soloOnSide();
        function move(m) {
          var raw = dock === 'left' ? m.clientX - r0.left
                  : dock === 'right' ? r0.right - m.clientX
                  : dock === 'top' ? m.clientY - r0.top
                  : r0.bottom - m.clientY;                              // bottom
          // Standard dockable feel: a panel resizes down to a usable MINIMUM and
          // then RESISTS — it does not shrink into an unusable sliver. Collapse to a
          // thin strip is a deliberate act: shove the edge past COLLAPSE_AT (to within
          // ~48px of the dock edge), well inside the min, so a normal resize can't
          // trip it by accident; drag back out to expand (solo panels only).
          if (canCollapse && raw < COLLAPSE_AT) { if (!collapsed) setCollapsed(true); return; }
          if (collapsed) setCollapsed(false);
          var MIN_OPEN = isVertical(dock) ? 120 : 160;   // below this we resist, not sliver
          var px = C.clampDock(dock, raw < MIN_OPEN ? MIN_OPEN : raw, innerWidth, innerHeight);
          px = Math.min(px, maxSideSize(dock));          // and never past the main-surface floor
          if (STACKS[dock]) { STACKS[dock].style.setProperty(isVertical(dock) ? 'height' : 'width', px + 'px'); enforceMainFloor(); }
        }
        function up() {
          h.classList.remove('dragging'); document.body.classList.remove('vp-dragging');
          document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up);
          if (collapsed) { lsSet(K.collapsed, '1'); syncVars(); if (opts.onResize) opts.onResize(); return; }
          lsSet(K.collapsed, '0');
          var r = (STACKS[dock] || panel).getBoundingClientRect();
          lsSet(stackSizeKey(dock), String(Math.round(isVertical(dock) ? r.height : r.width)));
          syncVars(); if (opts.onResize) opts.onResize();
        }
        document.addEventListener('mousemove', move); document.addEventListener('mouseup', up);
      });

      // The same resize without a drag. Double-click toggles the side between its
      // remembered size and WIDE (60% of the window); with the grip focused, the arrow
      // keys step it (Shift: bigger steps). Same clamp and persistence as the drag.
      var WIDE = 0.6;
      function sideSize() { var r = (STACKS[dock] || panel).getBoundingClientRect(); return isVertical(dock) ? r.height : r.width; }
      function setSideSize(raw) {
        if (!STACKS[dock]) return;
        if (collapsed) setCollapsed(false);
        var MIN_OPEN = isVertical(dock) ? 120 : 160;
        var px = C.clampDock(dock, Math.max(MIN_OPEN, Math.round(raw)), innerWidth, innerHeight);
        px = Math.min(px, maxSideSize(dock));            // never past the main-surface floor
        STACKS[dock].style.setProperty(isVertical(dock) ? 'height' : 'width', px + 'px');
        lsSet(K.collapsed, '0'); lsSet(stackSizeKey(dock), String(px));
        enforceMainFloor();
        syncVars(); if (opts.onResize) opts.onResize();
      }
      h.addEventListener('dblclick', function (ev) {
        ev.preventDefault();
        var wide = (isVertical(dock) ? innerHeight : innerWidth) * WIDE;
        var now = sideSize();
        if (now < wide - 8) { h.dataset.vpRestore = String(Math.round(now)); setSideSize(wide); }
        else setSideSize(Number(h.dataset.vpRestore) || defaultSideSize(dock));
      });
      h.addEventListener('keydown', function (k) {
        var GROW = { left: 'ArrowRight', right: 'ArrowLeft', top: 'ArrowDown', bottom: 'ArrowUp' };
        var SHRINK = { left: 'ArrowLeft', right: 'ArrowRight', top: 'ArrowUp', bottom: 'ArrowDown' };
        var step = k.shiftKey ? 80 : 20;
        if (k.key === GROW[dock]) { k.preventDefault(); setSideSize(sideSize() + step); }
        else if (k.key === SHRINK[dock]) { k.preventDefault(); setSideSize(sideSize() - step); }
      });
      function orient() { h.setAttribute('aria-orientation', isVertical(dock) ? 'horizontal' : 'vertical'); }
      orient();
      h.addEventListener('focus', orient);   // the panel may have moved sides since
    }

    // Set this panel's side + the side's persisted outer size in one step (swap).
    function setSideAndSize(side, sizeStr) {
      dock = side; lsSet(K.dock, side);
      if (sizeStr !== undefined && sizeStr !== '') lsSet(stackSizeKey(side), sizeStr);
    }
    // Register so sibling panels' drags can see + reorder/swap this one.
    REGISTRY.push({
      key: key, panel: panel, label: opts.label || key,
      getDock: function () { return dock; },
      isOpen: isOpen, allows: isAllowed, syncVars: syncVars,
      sizeStr: function (side) { return lsGet(stackSizeKey(side), ''); },
      setSideAndSize: setSideAndSize,
      // Route-aware panel switching: the hash route this panel is the primary tool
      // for (e.g. 'investigations'). On navigation to an owned page the dock engine
      // OPENS that page's panel and CLOSES the sibling page-panels (see routeSwitch).
      route: opts.route || null,
      popout: typeof opts.popout === 'function' ? opts.popout : null,
      addDragHandle: function (el) { if (el && !el._vpDragBound) { el._vpDragBound = true; initDrag(el); } },
      didDrag: function () { return justDragged; },
      open: function () { setOpen(true); },
      close: function () { setOpen(false); },
      // Public discovery fields (read by VivPanelDock.panels()).
      label: opts.label || key,
      icon: opts.ghostIcon || '',
      launcher: opts.launcher || null,
      setOpen: function (o) { setOpen(!!o); },
    });
    panel.classList.add('vp-dockable');
    panel.dataset.vpKey = key;

    // The title bar's (or first drag handle's) programmatic drag-begin, so a center
    // tab can hand its drag to this panel via ctl.beginDrag — identical dock drag.
    var _beginDrag = null;

    // Slim iTerm-style title bar: the whole bar is the drag handle (move → dock /
    // insert / swap) and carries the × close (+ ↗ pop-out when available). It
    // replaces the old dock-menu button and the floating × corner controls.
    if (opts.titleBar !== false && panel) {
      var titlebar = document.createElement('div');
      titlebar.className = 'vp-titlebar';
      var tPop = (typeof opts.popout === 'function')
        ? '<button type="button" class="vp-tb-btn vp-tb-pop" title="Pop out" aria-label="Pop out">' + POPOUT_GLYPH + '</button>' : '';
      titlebar.innerHTML =
        '<span class="vp-tb-label">' + (opts.label || 'Panel') + '</span>' +
        '<span class="vp-tb-spacer"></span>' + tPop +
        '<button type="button" class="vp-tb-btn vp-tb-close" title="Close" aria-label="Close">' +
          svg('<path d="M6 6l12 12M18 6L6 18"/>') + '</button>';
      panel.insertBefore(titlebar, panel.firstChild);
      panel.classList.add('vp-has-titlebar');
      var _pop = titlebar.querySelector('.vp-tb-pop');
      if (_pop) _pop.addEventListener('click', function (e) { e.stopPropagation(); if (!justDragged) opts.popout(); });
      titlebar.querySelector('.vp-tb-close').addEventListener('click', function (e) { e.stopPropagation(); setOpen(false); });
      _beginDrag = initDrag(titlebar);
    }

    (opts.dragHandles || []).forEach(function (hh) {
      var el = typeof hh === 'string' ? panel.querySelector(hh) : hh;
      if (el) { var sd = initDrag(el); if (!_beginDrag) _beginDrag = sd; }
    });
    initResize();
    // A collapsed panel is a 16px strip that is easy to wedge — especially when it
    // shares a side with another panel, where drag-to-expand (solo-only) does not
    // apply and the strip's grip is nearly impossible to grab. Make the whole strip
    // click-to-expand so ANY panel (core or plugin) is always recoverable, no grip
    // hunting required. Guarded on `collapsed`, so an expanded panel's content clicks
    // pass through untouched; the titlebar × / pop-out stopPropagation, so they win.
    panel.addEventListener('click', function (ev) {
      if (collapsed && !justDragged) { ev.stopPropagation(); setCollapsed(false, true); }
    });
    if (window.ResizeObserver) { var ro = new ResizeObserver(syncVars); ro.observe(panel); }
    window.addEventListener('resize', function () { if (isOpen()) ensureStack(dock); syncVars(); });

    // Render the initial open/closed state. On a phone every dockable panel is a
    // full-screen sheet over the content (responsive.css), so a remembered "open"
    // from an earlier desktop visit (localStorage is shared across every
    // github.io/<repo>/ site) must NOT restore: it would land the user on an empty
    // sheet, flip the bottom nav to that panel and squeeze the top bar into a
    // sliver. Start closed and leave the stored desktop preference untouched.
    var phoneStart = false;
    try { phoneStart = !!(window.matchMedia && window.matchMedia('(max-width:640px)').matches); } catch (e) { /* ignore */ }
    if (phoneStart) {
      var storedOpen = lsGet(K.open, '0');
      setOpen(false);
      lsSet(K.open, storedOpen);
    } else {
      setOpen(lsGet(K.open, '0') === '1');
    }

    return {
      open: function () { setOpen(true); },
      close: function () { setOpen(false); },
      setOpen: function (o) { setOpen(!!o); },
      toggle: function () { setOpen(!isOpen()); },
      isOpen: isOpen,
      dockTo: dockTo,
      openDockMenu: openDockMenu,
      getDock: function () { return dock; },
      didDrag: function () { return justDragged; },
      syncVars: syncVars,
      collapse: function () { setCollapsed(true, true); },
      expand: function () { setCollapsed(false, true); },
      toggleCollapsed: function () { setCollapsed(!collapsed, true); },
      isCollapsed: function () { return collapsed; },
      // Bind drag-to-dock on a handle added AFTER make() (e.g. a toolbar that is
      // relocated into the panel later). Guards against double-binding.
      addDragHandle: function (el) { if (el && !el._vpDragBound) { el._vpDragBound = true; initDrag(el); } },
      // Begin this panel's drag-to-dock programmatically from a pointer event (a
      // center tab handing off its drag). Opens the panel first so a no-target drop
      // leaves it docked rather than vanished.
      beginDrag: function (ev) { if (!isOpen()) setOpen(true); if (_beginDrag) _beginDrag(ev, true); },
      // Tear this panel down entirely: close it, drop it from the saved dock order, and
      // unregister it (so its key is free to be re-made). With removePanel the panel
      // element is also removed from the DOM — pass false to keep it (a dual-rep surface
      // whose panel element must survive for a later re-dock). Used when a surface moves
      // OUT of its dock and into the center tab group.
      remove: function (removePanel) {
        setOpen(false);
        try { dropFromAllSides(key); } catch (e) { /* ignore */ }
        for (var ri = 0; ri < REGISTRY.length; ri++) { if (REGISTRY[ri].key === key) { REGISTRY.splice(ri, 1); break; } }
        if (removePanel !== false && panel && panel.parentNode) panel.parentNode.removeChild(panel);
      },
    };
  }

  // ── Pop-out to a separate window ───────────────────────────────────────────
  // Opens the SAME index route in a new window with ?popout=<kind> (+ the current
  // workspace's session id, so the popped window binds to the same workspace — see
  // the seed script in index.html.j2 <head>, which runs before session.js). Extra
  // params (e.g. a code address) let the popped page reopen the same view.
  function popout(kind, params) {
    var qs = new URLSearchParams();
    qs.set('popout', kind);
    try {
      var id = window.vivSession && window.vivSession.getId && window.vivSession.getId();
      if (id) qs.set('session', id);
    } catch (e) { /* no session module — falls back to default workspace */ }
    if (params) Object.keys(params).forEach(function (k) {
      if (params[k] != null && params[k] !== '') qs.set(k, params[k]);
    });
    var url = window.location.origin + window.location.pathname + '?' + qs.toString();
    var w = window.open(url, 'viv-popout-' + kind,
      'width=440,height=840,menubar=no,toolbar=no,location=no,resizable=yes,scrollbars=yes');
    // Some browsers ignore the width feature (open at a remembered / large size);
    // nudge it to a sensible narrow default — the user can still resize freely.
    try { if (w && w.resizeTo) w.resizeTo(440, Math.min(840, (window.screen && screen.availHeight) || 840)); }
    catch (e) { /* ignore */ }
    return w;
  }

  // In a popped window (?popout=<kind>): mark <body> and open that one panel, which
  // CSS then renders full-window. Polls briefly for the panel's controller, since
  // this runs before chat.js / process-code.js have built their panels.
  function initPopout() {
    var kind;
    try { kind = new URLSearchParams(window.location.search || '').get('popout'); } catch (e) { return; }
    if (!kind || !document.body) return;
    document.body.classList.add('viv-popout', 'viv-popout-' + kind);
    var p = new URLSearchParams(window.location.search);
    var tries = 0;
    (function openWhenReady() {
      if (kind === 'chat' && typeof window._openAiPanel === 'function') { window._openAiPanel(); return; }
      if (kind === 'studies' && typeof window._openStudiesPanel === 'function') { window._openStudiesPanel(); return; }
      if (kind === 'registry' && typeof window._openRegistryPanel === 'function') { window._openRegistryPanel(); return; }
      if (kind === 'cycle' && typeof window._openCyclePanel === 'function') { window._openCyclePanel(); return; }
      if (kind === 'code' && window.ProcessCode) {
        var addr = p.get('address'), comp = p.get('composite');
        if (addr) window.ProcessCode.open(addr);
        else if (comp) window.ProcessCode.openComposite({ id: comp, module: p.get('module') || '', source_path: p.get('source_path') || '' });
        return;
      }
      // Fallback (non-core kinds only): a registered page/plugin surface routes through
      // viv-surface. Only stop polling if it actually rehydrated; else keep trying.
      if (['chat', 'studies', 'registry', 'cycle', 'code'].indexOf(kind) < 0 &&
          window.VivSurface && typeof VivSurface.initPopout === 'function') {
        try { if (VivSurface.initPopout()) return; } catch (e) { /* keep polling */ }
      }
      if (++tries < 60) setTimeout(openWhenReady, 50);
    })();
  }

  // ── Route-aware panel switching ─────────────────────────────────────────────
  // When the SPA route changes (hashchange) to a page that a tool panel is the
  // primary tool for, that panel OPENS and the sibling page-panels CLOSE — so the
  // Investigations page shows Studies, the Modules/Process page shows Registry, and
  // you never carry one page's tool onto another. A page no panel owns is a no-op:
  // panels are left exactly as the user left them. You can still open any tool
  // manually; the next navigation to an owned page re-asserts the default. Skipped
  // in a pop-out window and on phones (panels are full-screen sheets there).
  function routeFromHash() {
    try {
      var h = (global.location && global.location.hash) || '';
      return h.replace(/^#/, '').split(/[?&]/)[0];
    } catch (e) { return ''; }
  }
  function inPopoutOrMobile() {
    try {
      if (typeof document !== 'undefined' && document.body && document.body.classList
          && document.body.classList.contains('viv-popout')) return true;
    } catch (e) { /* ignore */ }
    try {
      if (global.matchMedia && global.matchMedia('(max-width:640px)').matches) return true;
    } catch (e) { /* ignore */ }
    return false;
  }
  // Pure: open the panel that owns currentRoute and bring it to the front; a sibling
  // page-panel that is TABBED into a group is left in place (navigation just switches
  // the active tab, never closes a grouped panel), while an un-grouped sibling still
  // closes so you don't carry one page's floating tool onto another. A route no
  // registered panel owns is a no-op (panels are left exactly as the user left them).
  function routeSwitch(entries, currentRoute) {
    entries = entries || [];
    var owned = false;
    for (var i = 0; i < entries.length; i++) {
      if (entries[i] && entries[i].route && entries[i].route === currentRoute) { owned = true; break; }
    }
    if (!owned) return;
    entries.forEach(function (e) {
      if (!e || !e.route || typeof e.isOpen !== 'function') return;
      var side = (typeof e.getDock === 'function') ? e.getDock() : null;
      if (e.route === currentRoute) {
        if (!e.isOpen() && typeof e.open === 'function') e.open();
        // Bring it to the front of its tab group (if any) so the route's tool shows.
        if (side && groupOf(side, e.key)) { setActiveTab(side, e.key); replaceSide(side); }
      } else if (e.isOpen() && typeof e.close === 'function') {
        // A tabbed sibling stays open as an inactive tab — don't close it.
        if (side && groupOf(side, e.key)) return;
        e.close();
      }
    });
  }
  function onHashChange(evt, entriesOverride) {
    if (inPopoutOrMobile()) return;
    routeSwitch(entriesOverride || REGISTRY, routeFromHash());
  }
  if (global.addEventListener) global.addEventListener('hashchange', onHashChange);

  global.VivPanelDock = {
    make: make, popout: popout, initPopout: initPopout,
    // Runtime discovery: one plain object per registered panel (registration order).
    panels: function () {
      return REGISTRY.map(function (e) {
        return { key: e.key, label: e.label, icon: e.icon, panel: e.panel,
                 launcher: e.launcher, isOpen: e.isOpen, setOpen: e.setOpen };
      });
    },
    // The main window as a dock zone: the ordered keys of OPEN center-docked panels, a
    // method to bring one to the front (the unified center strip in center-tabs.js drives
    // this), and a manual show/hide of the center stack (hidden while a PAGE is the active
    // center tab, so the page shows through instead of the stack covering it).
    centerKeys: function () { return sideKeys('center').filter(function (k) { var e = registryFor(k); return e && e.isOpen(); }); },
    activateCenter: function (key) { if (groupOf('center', key)) setActiveTab('center', key); replaceSide('center'); var e = registryFor(key); if (e && !e.isOpen() && e.setOpen) e.setOpen(true); },
    setCenterVisible: function (on) { var s = STACKS.center; if (s) s.hidden = !on; },
    _onHashChange: onHashChange, _routeSwitch: routeSwitch,
    _laneItemKeys: laneItemKeys, _sideLanes: sideLanes, _groupOf: groupOf, _mergeIntoTab: mergeIntoTab,
    _renderLaneForTest: function (side, lane, openByKey) { return buildLaneEl(side, filterLaneOpen(lane, openByKey), openByKey, true, {}, 1); },
    _registryForTest: REGISTRY, _replaceSide: replaceSide, _stacks: STACKS,
    _commitKind: function (t) { return (t && t.kind) || null; },
    _otherPanelRects: otherPanelRects,
    _applyCommitForTest: function (dragKey, t) { if (t && t.kind === 'tab') mergeTabs(dragKey, t.relKey); },
    _dropFromAllSides: dropFromAllSides,
    _activeAfterClose: activeAfterClose, _laneItemIndex: laneItemIndex, _insertKeyRelative: insertKeyRelative,
    _detachFromTab: detachFromTab, _setActiveTab: setActiveTab, _removeFromSide: removeFromSide,
    _fitDocks: fitDocks, _enforceMainFloor: enforceMainFloor, _expandMain: expandMain,
  };

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initPopout);
    else initPopout();
  }
})(typeof window !== 'undefined' ? window : globalThis);
