const assert = require('assert');
const store = {};
globalThis.localStorage = { getItem:k=>k in store?store[k]:null, setItem:(k,v)=>{store[k]=String(v);}, removeItem:k=>{delete store[k];} };
require('../../vivarium_workbench/static/panel-dock.js');
const V = globalThis.VivPanelDock;
function order(o){ store['viv.dock.order']=JSON.stringify(o); }
function readSide(s){ return JSON.parse(store['viv.dock.order'])[s]; }

// laneItemKeys
assert.deepStrictEqual(V._laneItemKeys('a'), ['a']);
assert.deepStrictEqual(V._laneItemKeys({t:['a','b'],active:'a'}), ['a','b']);

// merge two bare panels in the same lane → a group, dragged becomes active
order({ right: [['studies','registry']] });
V._mergeIntoTab('right','registry','studies');
// relKey='studies' slot replaced by a group; dragged 'registry' is active; order preserved
assert.deepStrictEqual(readSide('right')[0][0], { t:['studies','registry'], active:'registry' });

// merge a third onto the existing group → appended, becomes active
order({ right: [[ {t:['studies','registry'],active:'studies'}, 'graph' ]] });
V._mergeIntoTab('right','graph','registry');
assert.deepStrictEqual(readSide('right')[0][0], { t:['studies','registry','graph'], active:'graph' });

// merge onto self → no-op
order({ right: [['studies','registry']] });
V._mergeIntoTab('right','studies','studies');
assert.deepStrictEqual(readSide('right'), [['studies','registry']]);

// detach down to one dissolves the group
order({ right: [[ {t:['studies','registry'],active:'studies'} ]] });
V._detachFromTab('right','registry');
assert.deepStrictEqual(readSide('right'), [['studies']]);

// removeFromSide pulls a member out of a group
order({ right: [[ {t:['studies','registry'],active:'studies'}, 'graph' ]] });
V._removeFromSide('right','registry');
assert.deepStrictEqual(readSide('right')[0], ['studies','graph']); // group dissolved to bare, graph kept

// normalize: active not in t, empty group, legacy flat
order({ right: [ {t:['a'],active:'zzz'}, {t:[],active:'x'}, 'b' ].map(x=>[x]) });
const got = V._sideLanes('right');
assert.deepStrictEqual(got[0][0], {t:['a'],active:'a'});   // active coerced
assert.strictEqual(got.length, 2);                          // empty group lane dropped
console.log('ok test_dock_tabs');
