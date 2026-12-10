// tests/js/test_viv_surface_window.js — run with: node tests/js/test_viv_surface_window.js
const assert = require('assert');
const store = {};
globalThis.localStorage = { getItem(k) { return k in store ? store[k] : null; }, setItem(k, v) { store[k] = String(v); }, removeItem(k) { delete store[k]; } };

function el(id) {
  const attrs = {}; const cls = new Set();
  return {
    id, dataset: {}, _l: {}, _attrs: attrs,
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    setAttribute(k, v) { attrs[k] = String(v); if (k.indexOf('data-') === 0) this.dataset[k.slice(5)] = String(v); },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    removeAttribute(k) { delete attrs[k]; if (k.indexOf('data-') === 0) delete this.dataset[k.slice(5)]; },
    addEventListener(t, f) { (this._l[t] = this._l[t] || []).push(f); },
    click() { (this._l.click || []).forEach((f) => f({ preventDefault() {} })); },
  };
}
const bodyCls = new Set();
const els = {};
['#sim-link', '#code-link', '#page-simulations'].forEach((s) => { els[s] = el(s.slice(1)); });
globalThis.document = {
  body: { classList: { add: (...c) => c.forEach((x) => bodyCls.add(x)), contains: (c) => bodyCls.has(c) } },
  querySelector: (s) => els[s] || null,
  getElementById: (i) => els['#' + i] || null,
  readyState: 'complete',
};
globalThis.location = { hash: '', search: '' };
const popped = [], switched = [];
globalThis.VivPanelDock = { popout: (id) => popped.push(id) };
globalThis._switchPage = (id) => switched.push(id);

const S = require('../../vivarium_workbench/static/viv-surface.js');
let overridden = 0, opened = 0;
S.register({ id: 'simulations', launcherSel: '#sim-link', elSelector: '#page-simulations', defaultMode: 'page' });
S.register({ id: 'code', launcherSel: '#code-link', dockOpts: { popout: () => { overridden++; } }, defaultMode: 'dock' });

// window place -> button, click pops out via dock
const a = els['#sim-link'];
a.setAttribute('data-page', 'simulations'); a.classList.add('menu-link');
S.place('simulations', 'window');
assert.strictEqual(a.getAttribute('role'), 'button');
assert.strictEqual(a.getAttribute('data-page'), null);
assert(!a.classList.contains('menu-link'));
a.click();
assert.deepStrictEqual(popped, ['simulations']);
S.place('simulations', 'window'); // idempotent bind
a.click();
assert.deepStrictEqual(popped, ['simulations', 'simulations']);

// override
S.place('code', 'window');
els['#code-link'].click();
assert.strictEqual(overridden, 1, 'dockOpts.popout override is the one invoked');
assert.strictEqual(popped.length, 2, 'bare VivPanelDock.popout NOT called');

// initPopout no-ops
S.initPopout();
location.search = '?popout=nope'; S.initPopout();
assert(!bodyCls.has('viv-popout-pagemode'));
assert.deepStrictEqual(switched, []);

// paged surface rehydrate
location.search = '?popout=simulations'; S.initPopout();
assert(bodyCls.has('viv-popout') && bodyCls.has('viv-popout-pagemode'));
assert.deepStrictEqual(switched, ['simulations']);

// panel surface opens via ctl
const h = S.register({ id: 'code', launcherSel: '#code-link', defaultMode: 'dock', build: () => { opened++; } });
h.ctl = { open: () => { opened += 10; } };
location.search = '?popout=code'; S.initPopout();
assert.strictEqual(opened, 10);
assert.deepStrictEqual(switched, ['simulations']);

// panel surface (no ctl, no page el): initPopout docks it, adds vp-popped, opens it
const panelEl = el('panel-x'); els['#panel-x'] = panelEl;
let made = 0, ctlOpened = 0;
globalThis.VivPanelDock.make = () => { made++; return { open: () => { ctlOpened++; }, toggle() {} }; };
globalThis.document.querySelector = (s) => els[s] || null;
S.register({ id: 'px', elSelector: '#panel-x', defaultMode: 'dock' });
location.search = '?popout=px';
assert.strictEqual(S.initPopout(), true);
assert.strictEqual(made, 1);
assert(panelEl.classList.contains('vp-popped'));
assert.strictEqual(ctlOpened, 1);
assert(bodyCls.has('viv-popout'));
// not rehydratable (no element) -> false so the caller keeps polling
S.register({ id: 'py', elSelector: '#nope', defaultMode: 'dock' });
location.search = '?popout=py';
assert.strictEqual(S.initPopout(), false);

// panel-dock fallback is gated to non-core kinds and only stops polling on success
const pd = require('fs').readFileSync(require('path').join(__dirname, '../../vivarium_workbench/static/panel-dock.js'), 'utf8');
assert(/\['chat', 'studies', 'registry', 'cycle', 'code'\]\.indexOf\(kind\) < 0/.test(pd));
assert(/if \(VivSurface\.initPopout\(\)\) return;/.test(pd));
console.log('ok test_viv_surface_window');
