// tests/js/test_responsive_tab_overflow.js — run: node tests/js/test_responsive_tab_overflow.js
// Guard: phone CSS makes .registry-tabs / .iset-browse-tabs scroll horizontally.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const css = fs.readFileSync(
  path.join(__dirname, '../../vivarium_workbench/static/responsive.css'), 'utf8');
const mobile = css.slice(css.indexOf('@media (max-width: 640px)'))
  .replace(/\/\*[\s\S]*?\*\//g, '');
['.registry-tabs', '.iset-browse-tabs'].forEach(function (sel) {
  let body = null;
  mobile.replace(/([^{}]+)\{([^}]*)\}/g, function (_, selectors, b) {
    if (selectors.split(',').some(function (x) { return x.trim() === sel; })) body = b;
  });
  assert.ok(body, sel + ' needs a rule in the 640px block');
  assert.ok(/overflow-x:\s*auto/.test(body), sel + ' needs overflow-x:auto');
  assert.ok(/flex-wrap:\s*nowrap/.test(body), sel + ' needs flex-wrap:nowrap');
});
assert.ok(/\.viv-rail-customize-item\s*\{[^}]*min-height:\s*44px/.test(mobile),
  'rail-customize rows need 44px touch targets');
console.log('ok responsive tab overflow');
