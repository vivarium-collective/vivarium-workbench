// tests/js/test_rail_placement.js — run with: node tests/js/test_rail_placement.js
// Per-tab placement: store (viv.rail.placement.<ws>) + a controller that realizes
// page / dock / window for a tab, as an OVERRIDE layer over today's default layout.
const assert = require('assert');

// --- localStorage stub ---
const store = {};
globalThis.localStorage = {
  getItem(k) { return k in store ? store[k] : null; },
  setItem(k, v) { store[k] = String(v); },
  removeItem(k) { delete store[k]; },
};

// --- tiny DOM stub: supports #id, .class, tag, [attr="v"] and compounds thereof ---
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

// --- fake VivPanelDock: records make/popout; make() stamps .vp-has-titlebar; panels()
//     returns a live registry so the controller can close a module-wired twin by key. ---
function fakeDock() {
  const calls = { make: [], popout: [], setOpen: [] };
  const registry = [];
  return {
    calls, registry,
    seed(key) { const p = { key, _open: true, setOpen(o) { this._open = o; calls.setOpen.push(key + ':' + o); } }; registry.push(p); return p; },
    make(opts) { calls.make.push(opts.key); if (opts.panel && opts.panel.classList) opts.panel.classList.add('vp-has-titlebar'); const h = { open() {}, close() {}, setOpen() {} }; return h; },
    popout(id) { calls.popout.push(id); },
    panels() { return registry; },
  };
}

function build(doc) {
  const main = doc.el('div'); main.setAttribute('class', 'viv-main');
  const content = doc.el('main'); content.id = 'viv-content'; content.setAttribute('class', 'viv-content pages'); main.appendChild(content);
  const rail = doc.el('aside'); rail.setAttribute('class', 'viv-rail');
  const scroll = doc.el('div'); scroll.setAttribute('class', 'viv-rail-scroll');
  rail.appendChild(scroll);
  // #page-simulations (WORKSPACE, default page) + its rail link
  const pageSim = doc.el('section'); pageSim.id = 'page-simulations'; pageSim.setAttribute('class', 'page'); pageSim.setAttribute('data-page', 'simulations');
  content.appendChild(pageSim);
  const simLink = doc.el('a'); simLink.setAttribute('class', 'viv-rail-link'); simLink.setAttribute('data-page', 'simulations');
  scroll.appendChild(simLink);
  // studies: BOTH #page-studies and #viv-studies-panel + a toggle
  const pageStudies = doc.el('section'); pageStudies.id = 'page-studies'; pageStudies.setAttribute('class', 'page'); pageStudies.setAttribute('data-page', 'studies');
  content.appendChild(pageStudies);
  const panelStudies = doc.el('aside'); panelStudies.id = 'viv-studies-panel';
  main.appendChild(panelStudies);
  const studiesToggle = doc.el('a'); studiesToggle.id = 'viv-studies-toggle'; studiesToggle.setAttribute('class', 'viv-rail-link');
  scroll.appendChild(studiesToggle);
  // cycle: panel-only study tool (no #page-cycle) + a toggle
  const panelCycle = doc.el('aside'); panelCycle.id = 'viv-cycle-panel';
  main.appendChild(panelCycle);
  const cycleToggle = doc.el('a'); cycleToggle.id = 'viv-cycle-toggle'; cycleToggle.setAttribute('class', 'viv-rail-link');
  scroll.appendChild(cycleToggle);
  doc._root.appendChild(main); doc._root.appendChild(rail);
  return { main, content, rail, pageSim, simLink, pageStudies, panelStudies, studiesToggle, panelCycle, cycleToggle };
}

const doc = makeDoc();
globalThis.document = doc;
globalThis.VivPanelDock = fakeDock();
globalThis.window = globalThis;
const P = require('../../vivarium_workbench/static/rail-placement.js');

// --- store round-trip + modeOf default == today ---
globalThis._workspaceName = 'wsA';
assert.strictEqual(P.modeOf('simulations'), 'page', 'default simulations=page (today)');
assert.strictEqual(P.modeOf('studies'), 'dock', 'default studies=dock (today)');
P.save('wsA', { simulations: 'dock' });
assert.strictEqual(P.modeOf('simulations'), 'dock', 'override applies');
assert.strictEqual(P.load('wsB').simulations, undefined, 'per-workspace isolation');
P.reset('wsA');
assert.strictEqual(P.modeOf('simulations'), 'page', 'reset -> default');

// --- zero-change default: apply() on empty store leaves #page-simulations unwrapped ---
const dom = build(doc);
P.apply(dom.rail);
assert.ok(!dom.pageSim.classList.contains('vp-has-titlebar'), 'default: page not wrapped as panel');
assert.strictEqual(globalThis.VivPanelDock.calls.make.length, 0, 'default: no make() for default tabs');

// --- override: simulations -> dock wraps the page element exactly once ---
P.save('wsA', { simulations: 'dock' });
P.apply(dom.rail);
assert.ok(dom.pageSim.classList.contains('vp-has-titlebar'), 'simulations dock: page wrapped as panel');
assert.ok(globalThis.VivPanelDock.calls.make.indexOf('simulations') >= 0, 'make() called with key simulations');
assert.strictEqual(dom.simLink.getAttribute('data-page'), null, 'rail entry no longer a page link');
// idempotent: second apply does not wrap twice
const madeBefore = globalThis.VivPanelDock.calls.make.length;
P.apply(dom.rail);
assert.strictEqual(globalThis.VivPanelDock.calls.make.length, madeBefore, 'idempotent: no re-make on second apply');

// --- heterogeneous: studies -> page shows #page-studies AND closes the docked twin ---
// studies' panel is wired by its own module (studies-panel.js), so it is in the dock
// registry but has no controller handle; the controller must close it by key.
globalThis.VivPanelDock.seed('studies');          // module-wired, currently open
P.save('wsA', { simulations: 'dock', studies: 'page' });
P.apply(dom.rail);
assert.strictEqual(dom.studiesToggle.getAttribute('data-page'), 'studies', 'studies rail entry becomes a page link');
assert.ok(globalThis.VivPanelDock.calls.make.indexOf('studies') < 0, 'studies never wrapped (it has a page)');
assert.ok(globalThis.VivPanelDock.calls.setOpen.indexOf('studies:false') >= 0, 'docked studies twin is closed when switching to page (C3)');

// --- panel-only study tool -> page: register it as a routable SPA page (C1) ---
globalThis.__vivPluginPages = [];
P.save('wsA', { cycle: 'page' });
P.apply(dom.rail);
assert.strictEqual(dom.panelCycle.id, 'page-cycle', 'cycle panel gets a #page-<id> so the SPA can resolve it');
assert.ok((globalThis.__vivPluginPages || []).indexOf('cycle') >= 0, 'cycle registered as a valid SPA page');
assert.strictEqual(dom.cycleToggle.getAttribute('data-page'), 'cycle', 'cycle rail entry navigates to the page');
assert.strictEqual(dom.panelCycle.parentNode && dom.panelCycle.parentNode.id, 'viv-content', 'cycle page lives in #viv-content');

// --- window: simulations -> window pops out ---
P.save('wsA', { simulations: 'window' });
globalThis.VivPanelDock.calls.popout.length = 0;
P.apply(dom.rail);
assert.ok(globalThis.VivPanelDock.calls.popout.indexOf('simulations') >= 0, 'window mode pops out');

console.log('ok test_rail_placement');
