// tests/js/test_mobile_panels_icons.js — run with: node tests/js/test_mobile_panels_icons.js
//
// Every bar destination must show a REAL icon. destIcon sources it from the
// destination's rail launcher (so the bar matches the menu exactly — including
// views whose dock panel registered without an icon, e.g. graph/chat), then the
// dock panel's own icon, then a built-in icon for a surface with no launcher at
// all (Catalog/market), and only then a generic fallback.
const assert = require('assert');
const path = require('path');

// railSel → the launcher's icon innerHTML it would clone.
const RAIL_ICON = {
  '#viv-graph-toggle': '<svg data-icon="graph"></svg>',
  '#viv-studies-toggle': '<svg data-icon="studies"></svg>',
  '.viv-rail-link[data-page="investigations"]': '<svg data-icon="investigate"></svg>',
  // NOTE: no entry for market's '.viv-rail-link[data-page="market"]' → it has no launcher.
};
globalThis.document = {
  readyState: 'loading',
  body: { classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } } },
  addEventListener() {}, getElementById() { return null; }, querySelectorAll() { return []; },
  querySelector(sel) {
    const base = sel.replace(/ \.viv-rail-link-icon$/, '');
    return RAIL_ICON[base] ? { innerHTML: RAIL_ICON[base] } : null;
  },
};
globalThis.window = globalThis;
globalThis.location = { hash: '' };

globalThis.VivRailTabs = {
  TABS: [],
  get(id) {
    const map = {
      graph: { railSel: '#viv-graph-toggle' },
      studies: { railSel: '#viv-studies-toggle' },
      chat: { railSel: '#viv-ai-toggle' },           // launcher present but no RAIL_ICON entry → empty clone
      investigations: { railSel: '.viv-rail-link[data-page="investigations"]' },
      market: { railSel: '.viv-rail-link[data-page="market"]' },  // no launcher in DOM
    };
    return map[id] || null;
  },
};
// graph panel registered WITHOUT an icon (the real bug); chat too.
globalThis.VivPanelDock = { panels() { return [
  { key: 'graph', icon: '', isOpen() { return false; }, setOpen() {} },
  { key: 'chat', icon: '', isOpen() { return false; }, setOpen() {} },
]; } };

require(path.join(__dirname, '../../vivarium_workbench/static/mobile-panels.js'));
const M = globalThis.VivMobilePanels;
assert(typeof M._destIcon === 'function' && M._ICONS && typeof M._ICONS === 'object', 'icon seams exposed');

// A view whose dock panel has no icon still gets its rail-launcher glyph.
assert.strictEqual(M._destIcon({ id: 'graph', kind: 'view' }), '<svg data-icon="graph"></svg>',
  'graph view → rail launcher icon (not generic)');
// A normal view with a rail glyph.
assert.strictEqual(M._destIcon({ id: 'studies', kind: 'view' }), '<svg data-icon="studies"></svg>',
  'studies view → rail launcher icon');
// A page with a rail link.
assert.strictEqual(M._destIcon({ id: 'investigations', kind: 'page' }), '<svg data-icon="investigate"></svg>',
  'page → rail link icon');
// A view whose launcher clone is empty AND panel icon empty → generic (chat here
// has a launcher selector but no RAIL_ICON mapping, and no panel icon).
const chatIcon = M._destIcon({ id: 'chat', kind: 'view' });
assert(chatIcon && chatIcon.indexOf('<svg') >= 0, 'chat still yields some svg (generic fallback)');
// The one surface with NO launcher at all (Catalog) gets its built-in icon, not blank.
const catIcon = M._destIcon({ id: 'market', kind: 'page' });
assert.strictEqual(catIcon, M._ICONS.market, 'Catalog → built-in icon');
assert(catIcon && catIcon.indexOf('<svg') >= 0 && catIcon.length > 0, 'Catalog icon is a real, non-empty svg');

console.log('ok test_mobile_panels_icons');
