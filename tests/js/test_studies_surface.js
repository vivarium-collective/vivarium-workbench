// tests/js/test_studies_surface.js — run with: node tests/js/test_studies_surface.js
// VivSurface support for a DUAL-REPRESENTATION study tool (studies): both a #page-studies
// section and a #viv-studies-panel panel, eager placement giving a synchronous ctl, and a
// dockOpts passthrough into VivPanelDock.make. Plus: studies-panel.js no longer makes directly.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};

// --- DOM stub (supports #id, .class, tag, [attr="v"] + compounds) ---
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
    _root: root, readyState: 'complete',
    createElement: el,
    getElementById(id) { return find(root, '#' + id)[0] || null; },
    querySelector(sel) { return find(root, sel)[0] || null; },
    querySelectorAll(sel) { return find(root, sel); },
    body: root, el, find,
  };
  return d;
}

// Build the studies DOM: .viv-layout / .viv-main, a #page-studies section, a separate
// #viv-studies-panel panel, and the #viv-studies-toggle rail launcher.
function buildDom() {
  const doc = makeDoc();
  const layout = doc.el('div'); layout.setAttribute('class', 'viv-layout');
  const main = doc.el('div'); main.setAttribute('class', 'viv-main');
  const content = doc.el('main'); content.id = 'viv-content'; main.appendChild(content);
  const page = doc.el('section'); page.id = 'page-studies'; page.setAttribute('class', 'page'); page.setAttribute('data-page', 'studies');
  content.appendChild(page);
  const panel = doc.el('aside'); panel.id = 'viv-studies-panel';
  main.appendChild(panel);
  const toggle = doc.el('a'); toggle.id = 'viv-studies-toggle'; toggle.setAttribute('class', 'viv-rail-link'); toggle.setAttribute('role', 'button');
  main.appendChild(toggle);
  layout.appendChild(main);
  doc._root.appendChild(layout);
  return { doc, layout, main, content, page, panel, toggle };
}

function fakeDock() {
  const made = [];
  const ctl = { _open: false, open() { this._open = true; }, close() { this._open = false; }, toggle() { this._open = !this._open; }, isOpen() { return this._open; }, didDrag() { return false; } };
  return { made, ctl, make(o) { made.push(o); return ctl; }, popout(id) { this._popped = id; return { closed: false }; } };
}

// Fresh viv-surface module against a fresh DOM (eager placement needs window+document ready).
function setup() {
  Object.keys(store).forEach((k) => delete store[k]);
  delete globalThis._workspaceName;
  const dom = buildDom();
  globalThis.document = dom.doc;
  globalThis.window = globalThis;
  globalThis.location = { hash: '', search: '' };
  const dock = fakeDock();
  globalThis.VivPanelDock = dock;
  globalThis.__vivPluginPages = [];
  const p = path.join(__dirname, '../../vivarium_workbench/static/viv-surface.js');
  delete require.cache[require.resolve(p)];
  const S = require(p);
  return { S, dom, dock };
}

const studiesDesc = (dock) => ({
  id: 'studies', group: 'study-tools', defaultMode: 'dock', allowedModes: ['page', 'dock', 'window'],
  pageSel: '#page-studies', panelSel: '#viv-studies-panel',
  launcherSel: '#viv-studies-toggle', label: 'Studies',
  dockOpts: dock,
});

let n = 0;
function t(name, fn) { fn(); n++; console.log('ok - ' + name); }

// ── 1. Default (dock): eager make with the panel element + dockOpts passthrough + synchronous ctl ──
t('default dock: eager make(panel, dockOpts...) and synchronous h.ctl', () => {
  const { S, dom, dock } = setup();
  let popped = 0;
  const dragH = dom.panel;
  const popout = function () { popped++; };
  const h = S.register(studiesDesc({
    ghostIcon: 'X', route: 'investigations',
    docks: ['left', 'right', 'bottom', 'top'], resizeHandle: 'viv-studies-resize-handle',
    dragHandles: [dragH], popout: popout,
    defaultDock: 'left', defaultSize: { side: 300, bottom: 280 },
    onOpen: function () {}, onClose: function () {},
  }));
  // eager — ctl is set the moment register returns (document ready, window present)
  assert.strictEqual(h.ctl, dock.ctl, 'h.ctl is the made ctl, synchronously after register');
  assert.strictEqual(dock.made.length, 1, 'make called exactly once on register');
  const o = dock.made[0];
  assert.strictEqual(o.key, 'studies');
  assert.strictEqual(o.panel, dom.panel, 'make got the #viv-studies-panel element (panelSel), not the page');
  assert.strictEqual(o.layout, dom.layout);
  assert.strictEqual(o.mainEl, dom.main);
  assert.strictEqual(o.label, 'Studies');
  assert.strictEqual(o.launcher, dom.toggle);
  // dockOpts keys flowed through
  assert.strictEqual(o.ghostIcon, 'X');
  assert.strictEqual(o.route, 'investigations');
  assert.strictEqual(o.resizeHandle, 'viv-studies-resize-handle');
  assert.deepStrictEqual(o.dragHandles, [dragH]);
  assert.deepStrictEqual(o.defaultSize, { side: 300, bottom: 280 });
  assert.strictEqual(o.defaultDock, 'left');
  assert.strictEqual(o.popout, popout, 'the module popout overrides the default popout');
});

// ── 2. studies → dock: #page-studies not left active/routable; launcher stays a toggle ──
t('dock: #page-studies neutralized, launcher is a dock toggle (not a page link)', () => {
  const { S, dom } = setup();
  S.register(studiesDesc({ popout: function () {} }));
  // the separate page section must not stay a routable/active competing page
  assert.ok(!dom.page.classList.contains('active'), '#page-studies not active');
  assert.ok(!dom.page.classList.contains('page'), '#page-studies no longer a routable .page in dock mode');
  assert.strictEqual(dom.page.getAttribute('data-page'), null, '#page-studies data-page stripped');
  // launcher is a dock toggle: viv-surface did not turn it into a page link, and (dockOpts
  // present) did not bind its own competing toggle — the module owns the launcher.
  assert.strictEqual(dom.toggle.getAttribute('data-page'), null, 'launcher is not a page link');
  assert.ok(!dom.toggle.classList.contains('menu-link'), 'launcher is not a page link');
  assert.ok(!dom.toggle._vivSurfaceDockBound, 'viv-surface did not bind a competing toggle (module owns it)');
});

// ── 3. studies → page (override): shows #page-studies; does NOT make the panel (no twin) ──
t('page override: #page-studies wired as a page, panel NOT made (no docked twin)', () => {
  const { S, dom, dock } = setup();
  store['viv.rail.placement.default'] = JSON.stringify({ studies: 'page' });
  S.register(studiesDesc({ popout: function () {} }));
  assert.strictEqual(dock.made.length, 0, 'page mode must NOT call VivPanelDock.make (no panel twin)');
  assert.strictEqual(dom.page.dataset.page, 'studies', '#page-studies wired as the page');
  assert.ok((globalThis.__vivPluginPages || []).includes('studies'), 'studies registered as an SPA page');
  assert.strictEqual(dom.toggle.dataset.page, 'studies', 'launcher becomes a page link');
  assert.ok(dom.toggle.classList.contains('menu-link'), 'launcher becomes a page link');
});

// ── 4. studies-panel.js no longer makes VivPanelDock directly ──
t('studies-panel.js has NO direct VivPanelDock.make(', () => {
  const src = fs.readFileSync(path.join(__dirname, '../../vivarium_workbench/static/studies-panel.js'), 'utf8');
  assert.ok(!/VivPanelDock\.make\(/.test(src), 'no VivPanelDock.make( remains in studies-panel.js');
  assert.ok(/VivSurface\.register\(/.test(src), 'studies-panel.js registers a VivSurface surface');
});

// ── 5. studies-panel.js init(): the study-browser section is tucked into the panel at init
//      in DOCK mode (ctl present), not only on an open event — otherwise it stays stray in the
//      rail whenever the dock panel is closed (desktop K_USERSET + mobile default). In page/
//      window mode (ctl null) it must NOT be moved (the #page-studies section is the page). ──
// A studies DOM with the study-browser section living in the RAIL (not hidden), and a fake
// VivSurface whose register() returns a handle with the given ctl (dock = present, page = null).
function buildStudiesDom() {
  const doc = makeDoc();
  const layout = doc.el('div'); layout.setAttribute('class', 'viv-layout');
  const main = doc.el('div'); main.setAttribute('class', 'viv-main');
  const content = doc.el('main'); content.id = 'viv-content'; main.appendChild(content);
  const page = doc.el('section'); page.id = 'page-studies'; page.setAttribute('class', 'page'); page.setAttribute('data-page', 'studies'); content.appendChild(page);
  const panel = doc.el('aside'); panel.id = 'viv-studies-panel';
  const phead = doc.el('div'); phead.setAttribute('class', 'viv-studies-head'); panel.appendChild(phead);
  const body = doc.el('div'); body.id = 'viv-studies-body'; panel.appendChild(body);
  main.appendChild(panel);
  const toggle = doc.el('a'); toggle.id = 'viv-studies-toggle'; toggle.setAttribute('class', 'viv-rail-link'); toggle.setAttribute('role', 'button');
  const ticon = doc.el('span'); ticon.setAttribute('class', 'viv-rail-link-icon'); toggle.appendChild(ticon);
  main.appendChild(toggle);
  layout.appendChild(main);
  const rail = doc.el('aside'); rail.setAttribute('class', 'viv-rail');
  const section = doc.el('div'); section.id = 'viv-rail-studies-section'; section.hidden = false;   // NOT hidden by default
  const rhead = doc.el('div'); rhead.id = 'viv-rail-studies-head';
  const list = doc.el('div'); list.id = 'viv-rail-investigations';
  rail.appendChild(section); rail.appendChild(rhead); rail.appendChild(list);
  doc._root.appendChild(layout); doc._root.appendChild(rail);
  return { doc, layout, panel, body, toggle, section, rhead, list, rail, page };
}

function loadStudiesPanel(ctl) {
  Object.keys(store).forEach((k) => delete store[k]);
  const dom = buildStudiesDom();
  globalThis.document = dom.doc;
  globalThis.window = globalThis;
  globalThis.location = { hash: '', search: '' };
  globalThis.setInterval = () => 0;
  globalThis.setTimeout = () => 0;
  delete globalThis.MutationObserver;
  delete globalThis._renderRailStudyStepper;
  globalThis.VivPanelDock = { popout() { return { closed: false }; } };
  const registered = {};
  globalThis.VivSurface = { register(desc) { registered.desc = desc; return { id: desc.id, ctl: ctl }; } };
  const p = path.join(__dirname, '../../vivarium_workbench/static/studies-panel.js');
  delete require.cache[require.resolve(p)];
  require(p);                                  // IIFE runs init() at require time (readyState complete)
  return { dom, registered };
}

t('init dock (ctl present): section moved into the panel body at init, not left stray in the rail', () => {
  const ctl = { isOpen: () => false, open() {}, close() {}, toggle() {}, didDrag() { return false; } };
  const { dom, registered } = loadStudiesPanel(ctl);
  assert.ok(registered.desc && registered.desc.id === 'studies', 'studies registered its surface');
  assert.strictEqual(dom.section.parentNode, dom.body, 'section tucked into #viv-studies-body at init (dock), even with the panel closed');
});

t('init page/window (ctl null): section left in the rail, NOT moved into the panel', () => {
  const { dom } = loadStudiesPanel(null);
  assert.strictEqual(dom.section.parentNode, dom.rail, 'section stays in the rail (page mode); #page-studies is the representation');
  assert.notStrictEqual(dom.section.parentNode, dom.body, 'section NOT moved into the panel body when ctl is null');
});

console.log(n + ' passed');
