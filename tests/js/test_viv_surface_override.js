// run with: node tests/js/test_viv_surface_override.js
const assert = require('assert');
globalThis.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
globalThis.location = { hash: '' };
function el(id, parent) {
  const attrs = {}; const cls = new Set();
  const n = { id: id || '', dataset: {}, parentNode: parent || null, _l: {}, children: [],
    get ownerDocument() { return globalThis.document; },
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    setAttribute(k, v) { attrs[k] = String(v); if (k === 'id') n.id = String(v); if (k.startsWith('data-')) n.dataset[k.slice(5)] = String(v); },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    removeAttribute(k) { delete attrs[k]; if (k.startsWith('data-')) delete n.dataset[k.slice(5)]; },
    appendChild(c) { c.parentNode = n; const i = n.children.indexOf(c); if (i >= 0) n.children.splice(i, 1); n.children.push(c); return c; },
    removeChild(c) { const i = n.children.indexOf(c); if (i >= 0) n.children.splice(i, 1); c.parentNode = null; return c; },
    addEventListener(t, f) { (n._l[t] = n._l[t] || []).push(f); },
    click() { (n._l.click || []).forEach((f) => f({ preventDefault() {} })); },
    querySelectorAll() { return []; } };
  Object.defineProperty(n, 'className', {
    get() { return [...cls].join(' '); },
    set(v) { cls.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => cls.add(c)); },
  });
  if (parent && parent.appendChild) parent.appendChild(n);
  return n;
}
const content = el('viv-content');
const layout = el('viv-layout-el'); layout.classList.add('viv-layout');
const stray = el('page-market'); // NOT under #viv-content
const page = el('page-resources', content);
page.classList.add('page'); page.classList.add('active'); page.setAttribute('data-page', 'resources');
const mk = (id) => { const a = el(id); a.classList.add('menu-link'); a.setAttribute('data-page', 'x'); a.setAttribute('href', '#x'); return a; };
const link = mk('rail-resources'); link.setAttribute('data-page', 'resources'); link.setAttribute('href', '#resources');
const link2 = mk('rail-modules'); link2.setAttribute('data-page', 'modules'); link2.setAttribute('href', '#modules');
const pageMod = el('page-modules', content); pageMod.classList.add('page'); pageMod.classList.add('active');
const marketLink = mk('rail-market'); marketLink.setAttribute('data-page', 'market');
// VIEWS entries (views-rail adds one per ex-perspective surface). In the modular model
// THESE are the dock/window launchers for a workspace surface — never the Perspective link.
const vRes = mk('viv-view-resources'); vRes.setAttribute('data-page', 'resources'); vRes.setAttribute('href', '#resources');
const vMod = mk('viv-view-modules'); vMod.setAttribute('data-page', 'modules'); vMod.setAttribute('href', '#modules');
const byId = { 'viv-content': content, 'page-resources': page, 'rail-resources': link, 'rail-modules': link2, 'page-modules': pageMod, 'rail-market': marketLink, 'viv-view-resources': vRes, 'viv-view-modules': vMod };
const bySel = { '.viv-layout': layout };
globalThis.document = { body: el('body'), getElementById: (i) => byId[i] || null,
  createElement: (tag) => el('', null),
  querySelector: (s) => bySel[s] || byId[s.replace(/^#/, '')] || null };
const made = [];
globalThis.VivPanelDock = { make(o) { made.push(o); return { toggle() {}, open() {} }; }, popout() {} };
let switched = 0; globalThis._switchPage = () => switched++;

const S = require('../../vivarium_workbench/static/viv-surface.js');
S.register({ id: 'resources', el: page, group: 'workspace', launcherSel: '#rail-resources', defaultMode: 'page' });
S.register({ id: 'modules', el: pageMod, group: 'workspace', launcherSel: '#rail-modules', defaultMode: 'page' });
S.register({ id: 'market', el: stray, group: 'workspace', launcherSel: '#rail-market', defaultMode: 'page' });

// dock override: a page-only workspace surface has no panel, so one is BUILT around the page
// (made() gets the built .vp-panel wrapper, not the raw #page-* section), page markers stripped.
S.place('resources', 'dock');
assert.strictEqual(made.length, 1);
assert.notStrictEqual(made[0].panel, page, 'the built wrapper is docked, not the raw page section');
assert(made[0].panel.classList.contains('viv-plugin-panel'));
assert.strictEqual(made[0].panel.parentNode, layout, 'built panel attached under .viv-layout');
assert.strictEqual(page.parentNode.parentNode, made[0].panel, 'the page is moved into the built panel body');
assert(page.parentNode.classList.contains('viv-plugin-panel-body'), 'page sits in a scrollable body');
assert(made[0].resizeHandle, 'the built panel has a resize grip');
assert(!page.classList.contains('page') && !page.classList.contains('active'));
assert.strictEqual(page.getAttribute('data-page'), null);
// The PERSPECTIVE link is untouched (stays a perspective switcher); the VIEWS entry is
// the launcher that gets demoted.
assert(link.classList.contains('menu-link'), 'Perspective link stays a switcher');
assert.strictEqual(link.getAttribute('data-page'), 'resources', 'Perspective link keeps data-page');
assert(!vRes.classList.contains('menu-link'), 'the VIEWS entry is demoted (the dock launcher)');
assert.strictEqual(vRes.getAttribute('data-page'), null);

// window override: the VIEWS entry becomes the popout button; the Perspective link is untouched.
S.place('modules', 'window');
assert(!pageMod.classList.contains('page') && !pageMod.classList.contains('active'));
assert(link2.classList.contains('menu-link'), 'Perspective link stays a switcher');
assert.strictEqual(link2.getAttribute('data-page'), 'modules', 'Perspective link keeps data-page');
assert.notStrictEqual(link2.getAttribute('role'), 'button');
assert(!vMod.classList.contains('menu-link'), 'the VIEWS entry is demoted');
assert.strictEqual(vMod.getAttribute('role'), 'button', 'the VIEWS entry becomes the popout button');

// hardening: workspace page with misplaced el never gets a viv-surface click handler
S.place('market', 'page');
assert.strictEqual(marketLink._l.click, undefined);
assert.strictEqual(switched, 0);
console.log('ok test_viv_surface_override');
