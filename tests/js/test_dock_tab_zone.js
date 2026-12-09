const assert = require('assert');
const C = require('../../vivarium_workbench/static/chat-core.js');
const panel = { key: 'studies', side: 'right', left: 1000, top: 0, right: 1400, bottom: 800, tb: 32 };
// Over the title-bar band → tab
assert.deepStrictEqual(C.dropTarget(1200, 10, 1440, 800, [panel]), { kind: 'tab', relKey: 'studies' });
// Below the band, main-axis lower half → insert after (unchanged behavior)
assert.strictEqual(C.dropTarget(1200, 600, 1440, 800, [panel]).kind, 'insert');
// Cross-axis edge still splits
assert.strictEqual(C.dropTarget(1010, 400, 1440, 800, [panel]).kind, 'split');
// No tb → title-bar region falls through to today's behavior (never 'tab')
const noTb = Object.assign({}, panel); delete noTb.tb;
assert.notStrictEqual(C.dropTarget(1200, 10, 1440, 800, [noTb]).kind, 'tab');
console.log('ok test_dock_tab_zone');
