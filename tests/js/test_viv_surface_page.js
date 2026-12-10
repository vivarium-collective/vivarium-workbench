// tests/js/test_viv_surface_page.js — run with: node tests/js/test_viv_surface_page.js
// VivSurface.place(id,'page'): relocate/rename a panel into #viv-content, wire the rail launcher.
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
      tagName: (tag || 'div').toUpperCase(), className: '', id: '', dataset: {},
      children: [], parentNode: null, classList: cls(''), hidden: false, style: {},
      offsetHeight: 20, clientHeight: 20, textContent: '', _attrs: attrs, _listeners: {},
      setAttribute(k, v) { attrs[k] = String(v); if (k === 'class') { this.className = v; this.classList = cls(v); } if (k.indexOf('data-') === 0) this.dataset[k.slice(5)] = String(v); },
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
    return node;
  }
  function walk(n, acc) { (n.children || []).forEach((c) => { acc.push(c); walk(c, acc); }); return acc; }
  function matchOne(n, sel) {
    sel = sel.trim();
    // split a compound like  tag#id.cls[attr="v"]
    const attrM = sel.match(/\[([a-z-]+)="([^"]*)"\]/);
    let attrOk = true;
    if (attrM) { attrOk = n.getAttribute(attrM[1]) === attrM[2]; sel = sel.replace(attrM[0], ''); }
    const idM = sel.match(/#([A-Za-z0-9_-]+)/);
    let idOk = true;
    if (idM) { idOk = n.id === idM[1]; sel = sel.replace(idM[0], ''); }
    const clsM = sel.match(/\.[A-Za-z0-9_-]+/g) || [];
    const clsOk = clsM.every((c) => n.classList.contains(c.slice(1)));
    const tagM = sel.match(/^[a-z]+/);
    const tagOk = !tagM || n.tagName === tagM[0].toUpperCase();
    return attrOk && idOk && clsOk && tagOk;
  }
  function find(root, sel) {
    return sel.split(',').map((s) => s.trim()).reduce((acc, part) => {
      walk(root, []).forEach((n) => { if (matchOne(n, part) && acc.indexOf(n) < 0) acc.push(n); });
      return acc;
    }, []);
  }
  const root = el('html');
  const d = {
    _root: root,
    createElement: el,
    getElementById(id) { return find(root, '#' + id)[0] || null; },
    querySelector(sel) { return find(root, sel)[0] || null; },
    querySelectorAll(sel) { return find(root, sel); },
    body: root,
    el, find,
  };
  return d;
}

const doc = makeDoc();
globalThis.document = doc;
globalThis.location = { hash: '' };
const switched = [];
globalThis._switchPage = (id) => switched.push(id);
delete globalThis.__vivPluginPages;

const main = doc.el('div');
const content = doc.el('main'); content.id = 'viv-content'; main.appendChild(content);
const panel = doc.el('aside'); panel.id = 'viv-cycle-panel'; panel.classList.add('vp-has-titlebar');
const tb = doc.el('div'); tb.classList.add('vp-titlebar'); panel.appendChild(tb);
main.appendChild(panel);
const toggle = doc.el('a'); toggle.id = 'viv-cycle-toggle'; main.appendChild(toggle);
const pageStudies = doc.el('section'); pageStudies.id = 'page-studies'; pageStudies.classList.add('page'); content.appendChild(pageStudies);
const link = doc.el('a'); link.id = 'studies-link'; main.appendChild(link);
doc._root.appendChild(main);

const S = require('../../vivarium_workbench/static/viv-surface.js');
S.register({ id: 'cycle', el: panel, launcherSel: '#viv-cycle-toggle', defaultMode: 'page' });
S.register({ id: 'studies', el: pageStudies, launcherSel: '#studies-link', defaultMode: 'page' });

S.place('cycle', 'page');
assert.strictEqual(panel.id, 'page-cycle');
assert.strictEqual(panel.parentNode, content);
assert.strictEqual(panel.dataset.page, 'cycle');
assert(panel.classList.contains('page'));
assert(!panel.classList.contains('vp-has-titlebar'));
assert(!panel.children.includes(tb));
assert(globalThis.__vivPluginPages.includes('cycle'));
assert.strictEqual(toggle.dataset.page, 'cycle');
assert(toggle.classList.contains('menu-link'));
toggle.click();
assert.deepStrictEqual(switched, ['cycle']);
assert.strictEqual(globalThis.location.hash, '#cycle');

// idempotent: re-place must not duplicate allowlist entry or double-bind click
S.place('cycle', 'page');
assert.strictEqual(globalThis.__vivPluginPages.filter((x) => x === 'cycle').length, 1);
switched.length = 0;
toggle.click();
assert.deepStrictEqual(switched, ['cycle']);

// attrs stripped (e.g. by setRailAsToggle) are restored on re-place; click still fires once
toggle.removeAttribute('data-page');
toggle.classList.remove('menu-link');
S.place('cycle', 'page');
assert.strictEqual(toggle.dataset.page, 'cycle');
assert(toggle.classList.contains('menu-link'));
switched.length = 0;
toggle.click();
assert.deepStrictEqual(switched, ['cycle']);
switched.length = 0;

// already a #page-* section: left in place, still wired + allowlisted
S.place('studies', 'page');
assert.strictEqual(pageStudies.id, 'page-studies');
assert.strictEqual(pageStudies.parentNode, content);
assert.strictEqual(content.children.filter((c) => c === pageStudies).length, 1);
assert(globalThis.__vivPluginPages.includes('studies'));
assert.strictEqual(link.dataset.page, 'studies');
link.click();
assert.deepStrictEqual(switched, ['cycle', 'studies']);

// non-page modes still record
S.place('cycle', 'dock');
assert.deepStrictEqual(S._placed[S._placed.length - 1], ['cycle', 'dock']);
console.log('ok test_viv_surface_page');
