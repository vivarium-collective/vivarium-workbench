// tests/js/test_viv_surface_page_dock.js — run with: node tests/js/test_viv_surface_page_dock.js
// A WORKSPACE page-only surface (a #page-* section in #viv-content, no dedicated dock panel)
// placed in 'dock' mode must have its panel representation BUILT (spec: "the missing
// representation is built for each so both always work"). Regression for the bug where a
// page placed as Panel stayed the center page with a reserved dock-lane margin, because
// placeDock docked the in-content #page-* section itself instead of a real panel.
const assert = require('assert');
const store = {};
globalThis.localStorage = { getItem(k) { return k in store ? store[k] : null; }, setItem(k, v) { store[k] = String(v); }, removeItem(k) { delete store[k]; } };

function makeDoc() {
  function cls(initial) {
    const s = new Set(String(initial || '').split(/\s+/).filter(Boolean));
    return { add: (c) => s.add(c), remove: (c) => s.delete(c), contains: (c) => s.has(c),
      toggle: (c, on) => { if (on === undefined) { s.has(c) ? s.delete(c) : s.add(c); } else { on ? s.add(c) : s.delete(c); } },
      _s: s };
  }
  function el(tag) {
    const attrs = {};
    const node = {
      tagName: (tag || 'div').toUpperCase(), id: '', dataset: {},
      children: [], parentNode: null, classList: cls(''), hidden: false, style: {},
      offsetHeight: 20, clientHeight: 20, textContent: '', _attrs: attrs, _listeners: {},
      ownerDocument: null,
      setAttribute(k, v) { attrs[k] = String(v); if (k === 'class') { this.classList = cls(v); } if (k === 'id') { this.id = String(v); } if (k.indexOf('data-') === 0) this.dataset[k.slice(5)] = String(v); },
      getAttribute(k) { return k in attrs ? attrs[k] : null; },
      removeAttribute(k) { delete attrs[k]; if (k.indexOf('data-') === 0) delete this.dataset[k.slice(5)]; },
      appendChild(c) { c.parentNode = this; const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); this.children.push(c); return c; },
      insertBefore(c) { c.parentNode = this; this.children.unshift(c); return c; },
      removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentNode = null; return c; },
      querySelector(sel) { return find(this, sel)[0] || null; },
      querySelectorAll(sel) { return find(this, sel); },
      addEventListener(t, fn) { (this._listeners[t] = this._listeners[t] || []).push(fn); },
      click() { (this._listeners.click || []).forEach((f) => f({ preventDefault() {} })); },
      get firstChild() { return this.children[0] || null; },
    };
    Object.defineProperty(node, 'className', {
      get() { return [...this.classList._s].join(' '); },
      set(v) { this.classList = cls(v); },
    });
    node.ownerDocument = d;
    return node;
  }
  function walk(n, acc) { (n.children || []).forEach((c) => { acc.push(c); walk(c, acc); }); return acc; }
  function matchOne(n, sel) {
    sel = sel.trim();
    const idM = sel.match(/#([A-Za-z0-9_-]+)/);
    let idOk = true;
    if (idM) { idOk = n.id === idM[1]; sel = sel.replace(idM[0], ''); }
    const clsM = sel.match(/\.[A-Za-z0-9_-]+/g) || [];
    const clsOk = clsM.every((c) => n.classList.contains(c.slice(1)));
    const tagM = sel.match(/^[a-z]+/);
    const tagOk = !tagM || n.tagName === tagM[0].toUpperCase();
    return idOk && clsOk && tagOk;
  }
  function find(root, sel) {
    return sel.split(',').map((s) => s.trim()).reduce((acc, part) => {
      walk(root, []).forEach((n) => { if (matchOne(n, part) && acc.indexOf(n) < 0) acc.push(n); });
      return acc;
    }, []);
  }
  const root = el('html');
  var d = {
    _root: root, createElement: el,
    getElementById(id) { return find(root, '#' + id)[0] || null; },
    querySelector(sel) { return find(root, sel)[0] || null; },
    querySelectorAll(sel) { return find(root, sel); },
    body: root, el, find,
  };
  return d;
}

const doc = makeDoc();
globalThis.document = doc;
globalThis.location = { hash: '', search: '' };

// Layout skeleton: .viv-layout holds .viv-main > #viv-content with the #page-resources section.
const layout = doc.el('div'); layout.classList.add('viv-layout');
const mainEl = doc.el('div'); mainEl.classList.add('viv-main'); layout.appendChild(mainEl);
const content = doc.el('main'); content.id = 'viv-content'; mainEl.appendChild(content);
const pageRes = doc.el('section'); pageRes.id = 'page-resources'; pageRes.classList.add('page');
pageRes.setAttribute('data-page', 'resources'); content.appendChild(pageRes);
const launcher = doc.el('a'); launcher.id = 'rail-resources';
launcher.classList.add('menu-link'); launcher.setAttribute('data-page', 'resources');
launcher.setAttribute('href', '#resources'); mainEl.appendChild(launcher);
// The VIEWS entry for this surface (views-rail adds one per ex-perspective surface).
// In the modular model THIS — not the Perspective link — is the dock launcher.
const viewLink = doc.el('a'); viewLink.id = 'viv-view-resources';
viewLink.classList.add('menu-link'); viewLink.classList.add('viv-rail-view-ex');
viewLink.setAttribute('data-page', 'resources'); viewLink.setAttribute('href', '#resources');
mainEl.appendChild(viewLink);
doc._root.appendChild(layout);

const made = [];
const ctl = { toggle() {}, open() {}, close() {}, isOpen() { return false; } };
globalThis.VivPanelDock = { make(o) { made.push(o); return ctl; }, popout() {} };

const S = require('../../vivarium_workbench/static/viv-surface.js');
// Registered exactly as rail-surface-bootstrap does for a WORKSPACE page: el = the page section.
S.register({ id: 'resources', el: pageRes, group: 'workspace', label: 'Resources',
  defaultMode: 'page', allowedModes: ['page', 'dock', 'window'], launcherSel: '#rail-resources' });

S.place('resources', 'dock');

// A real dock panel was BUILT (not the raw page section docked in place).
assert.strictEqual(made.length, 1, 'Dock.make must be called once');
const o = made[0];
assert.ok(o.panel, 'a panel element was passed to Dock.make');
assert.notStrictEqual(o.panel, pageRes, 'the docked panel is NOT the raw #page-resources section');
assert.ok(o.panel.classList.contains('viv-plugin-panel'), 'the built panel reuses the dockable-panel CSS');
assert.strictEqual(o.panel.parentNode, layout, 'the built panel is attached under .viv-layout');
assert.ok(o.panel.querySelectorAll('#page-resources').length === 1, 'the page element is moved INTO the built panel');
assert.ok(o.panel.querySelector('.viv-plugin-panel-body'), 'the built panel has a scrollable body');
assert.ok(o.resizeHandle, 'the built panel has a resize grip');
assert.strictEqual(o.key, 'resources');
assert.strictEqual(o.label, 'Resources');
// The launcher (open-highlight + demotion) is the VIEWS entry, NOT the Perspective link.
assert.strictEqual(o.launcher, viewLink, 'the dock launcher is the VIEWS entry, not the Perspective link');

// The inner page is neutralized so the SPA router no longer shows it as a center page.
assert.ok(!pageRes.classList.contains('page'), 'inner page loses the .page class');
assert.strictEqual(pageRes.dataset.page, undefined, 'inner page loses data-page');
// The PERSPECTIVE link is left untouched — it must stay a perspective switcher.
assert.ok(launcher.classList.contains('menu-link'), 'the Perspective link stays a page/perspective switcher');
assert.strictEqual(launcher.dataset.page, 'resources', 'the Perspective link keeps its data-page');
// The VIEWS-entry launcher IS demoted (it becomes the dock toggle, not a center page link).
assert.ok(!viewLink.classList.contains('menu-link'), 'the VIEWS-entry launcher is demoted');
// neutralizePage() hides the section (hidden=true); once it becomes the panel body it
// must be un-hidden, or the docked panel renders empty (regression w/ the dual-page hide).
assert.strictEqual(pageRes.hidden, false, 'the page inside the built panel is visible, not hidden');

// Idempotent: a second place must not build a second panel.
S.place('resources', 'dock');
assert.strictEqual(made.length, 2, 'Dock.make called again (place records), but...');
assert.strictEqual(made[1].panel, o.panel, '...the SAME built panel is reused (no duplicate wrapper)');
assert.strictEqual(doc.querySelectorAll('.vp-panel').length, 1, 'exactly one built panel exists');

console.log('ok test_viv_surface_page_dock');
