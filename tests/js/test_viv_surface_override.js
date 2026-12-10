// run with: node tests/js/test_viv_surface_override.js
const assert = require('assert');
globalThis.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
globalThis.location = { hash: '' };
function el(id, parent) {
  const attrs = {}; const cls = new Set();
  const n = { id: id || '', dataset: {}, parentNode: parent || null, _l: {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    setAttribute(k, v) { attrs[k] = String(v); if (k.startsWith('data-')) n.dataset[k.slice(5)] = String(v); },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    removeAttribute(k) { delete attrs[k]; if (k.startsWith('data-')) delete n.dataset[k.slice(5)]; },
    addEventListener(t, f) { (n._l[t] = n._l[t] || []).push(f); },
    click() { (n._l.click || []).forEach((f) => f({ preventDefault() {} })); },
    querySelectorAll() { return []; } };
  return n;
}
const content = el('viv-content');
const stray = el('page-market'); // NOT under #viv-content
const page = el('page-resources', content);
page.classList.add('page'); page.classList.add('active'); page.setAttribute('data-page', 'resources');
const mk = (id) => { const a = el(id); a.classList.add('menu-link'); a.setAttribute('data-page', 'x'); a.setAttribute('href', '#x'); return a; };
const link = mk('rail-resources'); link.setAttribute('data-page', 'resources'); link.setAttribute('href', '#resources');
const link2 = mk('rail-modules'); link2.setAttribute('data-page', 'modules'); link2.setAttribute('href', '#modules');
const pageMod = el('page-modules', content); pageMod.classList.add('page'); pageMod.classList.add('active');
const marketLink = mk('rail-market'); marketLink.setAttribute('data-page', 'market');
const byId = { 'viv-content': content, 'page-resources': page, 'rail-resources': link, 'rail-modules': link2, 'page-modules': pageMod, 'rail-market': marketLink };
globalThis.document = { body: el('body'), getElementById: (i) => byId[i] || null,
  querySelector: (s) => byId[s.replace(/^#/, '')] || null };
const made = [];
globalThis.VivPanelDock = { make(o) { made.push(o); return { toggle() {}, open() {} }; }, popout() {} };
let switched = 0; globalThis._switchPage = () => switched++;

const S = require('../../vivarium_workbench/static/viv-surface.js');
S.register({ id: 'resources', el: page, group: 'workspace', launcherSel: '#rail-resources', defaultMode: 'page' });
S.register({ id: 'modules', el: pageMod, group: 'workspace', launcherSel: '#rail-modules', defaultMode: 'page' });
S.register({ id: 'market', el: stray, group: 'workspace', launcherSel: '#rail-market', defaultMode: 'page' });

// dock override: page markers stripped, make() got the element
S.place('resources', 'dock');
assert.strictEqual(made.length, 1); assert.strictEqual(made[0].panel, page);
assert(!page.classList.contains('page') && !page.classList.contains('active'));
assert.strictEqual(page.getAttribute('data-page'), null);
assert(!link.classList.contains('menu-link'));
assert.strictEqual(link.getAttribute('data-page'), null);
assert.strictEqual(link.getAttribute('href'), null);

// window override: launcher becomes a button, markers stripped
S.place('modules', 'window');
assert(!pageMod.classList.contains('page') && !pageMod.classList.contains('active'));
assert(!link2.classList.contains('menu-link'));
assert.strictEqual(link2.getAttribute('data-page'), null);
assert.strictEqual(link2.getAttribute('href'), null);
assert.strictEqual(link2.getAttribute('role'), 'button');

// hardening: workspace page with misplaced el never gets a viv-surface click handler
S.place('market', 'page');
assert.strictEqual(marketLink._l.click, undefined);
assert.strictEqual(switched, 0);
console.log('ok test_viv_surface_override');
