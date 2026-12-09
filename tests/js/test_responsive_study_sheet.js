// tests/js/test_responsive_study_sheet.js — run: node tests/js/test_responsive_study_sheet.js
// Guard: on a phone the flat Study panel's head + expand button must NOT be stretched to
// height:100% by the generic inner-fill rule, or .viv-study-body collapses to 0.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const css = fs.readFileSync(
  path.join(__dirname, '../../vivarium_workbench/static/responsive.css'), 'utf8');
const start = css.search(/@media\s*\(max-width:\s*640px\)\s*\{/);
assert.ok(start >= 0, 'phone @media block present');
const block = css.slice(start);

const m = block.match(/#viv-study-panel[^{}]*>\s*\.viv-study-head[^{}]*>\s*\.viv-study-expand[^{}]*\{([^}]*)\}/)
  || block.match(/#viv-study-panel[^{}]*\.viv-study-head[^{}]*\.viv-study-expand[^{}]*\{([^}]*)\}/);
assert.ok(m, 'neutralizer rule must target #viv-study-panel > .viv-study-head and > .viv-study-expand');
const decl = m[1].replace(/\s+/g, '');
assert.ok(/height:auto!important/.test(decl), 'neutralizer sets height:auto !important');
assert.ok(/flex:00auto!important/.test(decl), 'neutralizer sets flex:0 0 auto !important');
assert.ok(!/\.viv-study-body/.test(m[0]), 'body must not be neutralized (it fills)');
console.log('ok responsive study sheet');
