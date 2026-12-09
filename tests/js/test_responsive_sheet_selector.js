// tests/js/test_responsive_sheet_selector.js — run: node tests/js/test_responsive_sheet_selector.js
// Guard: the phone full-screen-sheet rule keys off the shared .vp-dockable class, not a per-panel id list.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const css = fs.readFileSync(
  path.join(__dirname, '../../vivarium_workbench/static/responsive.css'), 'utf8');

assert.ok(/\.vp-dockable:not\(\[hidden\]\)\s*\{/.test(css),
  'sheet rule must use .vp-dockable:not([hidden]) as its selector');
assert.ok(!css.includes('#viv-studies-panel:not([hidden])'),
  'hardcoded per-id sheet selector must be gone');
assert.ok(!/#viv-ai-panel:not\(\[hidden\]\)/.test(css), 'no per-id ai sheet selector');
assert.ok(!/#viv-[a-z-]+-resize(-handle)?\b/.test(css), 'resize-handle hide must use .vp-resize, not per-id');
console.log('ok responsive sheet selector');
