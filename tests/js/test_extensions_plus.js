// tests/js/test_extensions_plus.js — run: node tests/js/test_extensions_plus.js
// The EXTENSIONS "+" rail link opens the Catalog on the plugin list. walkthrough.js is an IIFE that
// can't be loaded here, so: (1) assert the template wiring, (2) extract _setMarketType's source and
// run it against stubs to check it forces the Artifacts facet + plugin type.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = path.join(__dirname, '../../vivarium_workbench');

const tpl = fs.readFileSync(path.join(root, 'templates/index.html.j2'), 'utf8');
const link = tpl.match(/<a [^>]*class="[^"]*viv-rail-ext-add[^"]*"[^>]*>/);
assert(link, 'viv-rail-ext-add link not found');
assert(/onclick="_setMarketType\('plugin'\)"/.test(link[0]), '+ link must call _setMarketType(\'plugin\')');
assert(/data-page="market"/.test(link[0]), '+ link must keep data-page="market" navigation');

const js = fs.readFileSync(path.join(root, 'static/walkthrough.js'), 'utf8');
const m = js.match(/function _setMarketType\(t\) \{[\s\S]*?\n  \}\n/);
assert(m, '_setMarketType not found');
const store = {};
const win = { _marketFacet: 'repo' };
let renders = 0;
vm.runInNewContext(m[0] + '\n_setMarketType("plugin");', {
  window: win,
  localStorage: { setItem(k, v) { store[k] = v; } },
  document: { querySelectorAll() { return []; } },
  _renderMarket() { renders++; },
});
assert.strictEqual(win._marketType, 'plugin');
assert.strictEqual(win._marketFacet, 'all');
assert.strictEqual(store['viv.market-type'], 'plugin');
assert.strictEqual(renders, 1);
console.log('ok test_extensions_plus');
