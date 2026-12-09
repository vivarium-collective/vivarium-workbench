// tests/js/test_popout_css_coverage.js — run with: node tests/js/test_popout_css_coverage.js
// Every core panel popped out via VivPanelDock.popout('<kind>') must have a full-window
// show-rule in style.css (body.viv-popout-<kind> #<panel-id>), or the popped panel is hidden
// by `.viv-popout .vp-dockable{display:none}` and the window shows the SPA chrome instead.
// (Plugin/viewer panels are covered by the generic `.viv-plugin-panel.vp-popped` rule.)
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const STATIC = path.join(__dirname, '..', '..', 'vivarium_workbench', 'static');

// Collect the kinds that are popped through the dock's popout() (not a panel's own URL detach).
const kinds = new Set();
for (const f of fs.readdirSync(STATIC)) {
  if (!f.endsWith('.js')) continue;
  const src = fs.readFileSync(path.join(STATIC, f), 'utf8');
  const re = /VivPanelDock\.popout\(\s*['"]([a-z0-9_-]+)['"]/gi;
  let m;
  while ((m = re.exec(src))) kinds.add(m[1]);
}
assert.ok(kinds.has('registry') && kinds.has('cycle'),
  'sanity: registry + cycle are popped via VivPanelDock.popout — found: ' + [...kinds].join(','));

const css = fs.readFileSync(path.join(STATIC, 'style.css'), 'utf8');
const missing = [...kinds].filter((k) => css.indexOf('body.viv-popout-' + k + ' ') === -1);
assert.deepStrictEqual(missing, [],
  'each popped kind needs a `body.viv-popout-<kind> #<panel-id>` full-window rule; missing: ' + missing.join(','));

console.log('ok test_popout_css_coverage (kinds: ' + [...kinds].sort().join(', ') + ')');
