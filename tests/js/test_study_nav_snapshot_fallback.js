// tests/js/test_study_nav_snapshot_fallback.js — run: node tests/js/test_study_nav_snapshot_fallback.js
//
// Prev/next study navigation (StudyPanel.navStudy) resolves the open
// investigation's ordered study list to find neighbours. On a PUBLISHED static
// bundle there is no DS.loadInvestigation and the API is served ONLY at
// /api/investigation/<id>.json — the un-suffixed path 404s. Regression: the raw
// fetch fallback requested only the un-suffixed path, so on a published hub the
// neighbour list came back empty and prev/next did nothing (buttons disabled).
//
// This loads the real study-panel.js, stubs fetch so the plain path 404s and the
// .json path succeeds (exactly the published-bundle shape), opens a middle study,
// and asserts navStudy(+1)/(-1) open the real neighbours.
const assert = require('assert');
const path = require('path');
const SRC = path.join(__dirname, '../../vivarium_workbench/static/study-panel.js');

function mkEl(id) {
  const n = { id: id || '', children: [], style: {}, dataset: {}, textContent: '', _cls: new Set(),
    setAttribute() {}, getAttribute() { return null; }, appendChild(c) { return c; },
    querySelector() { return null; }, querySelectorAll() { return []; }, addEventListener() {},
    getBoundingClientRect() { return { height: 100 }; } };
  n.classList = { add: (c) => n._cls.add(c), remove: (c) => n._cls.delete(c), contains: (c) => n._cls.has(c), toggle() {} };
  return n;
}
function fakeCtl() {
  return { _o: false, opens: 0, expands: 0, close() { this._o = false; }, open() { this._o = true; this.opens++; },
    toggle() { this._o = !this._o; }, expand() { this.expands++; }, isOpen() { return this._o; },
    getDock() { return 'bottom'; }, openDockMenu() {} };
}

// Load study-panel.js fresh with a just-enough DOM and a controllable fetch.
function load(fetchImpl, investigation, order) {
  const byId = {};
  ['viv-study-panel', 'viv-study-frame', 'viv-study-name', 'viv-study-prev', 'viv-study-next'].forEach((i) => { byId[i] = mkEl(i); });
  const head = mkEl('head');
  byId['viv-study-panel'].querySelector = (s) => (s === '.viv-study-head' ? head : null);
  const layout = mkEl('layout'), main = mkEl('main');
  globalThis.document = { readyState: 'complete', body: mkEl('body'),
    getElementById: (i) => byId[i] || null,
    querySelector: (s) => (s === '.viv-layout' ? layout : s === '.viv-main' ? main : null),
    addEventListener() {}, removeEventListener() {} };
  globalThis.window = globalThis;
  globalThis.innerHeight = 900;
  globalThis.fetch = fetchImpl;
  globalThis._wsInvestigation = investigation;     // _currentInvestigation() reads this
  delete globalThis._wsStudyTabs;
  delete globalThis.DS;                             // published bundle: no DS.loadInvestigation
  delete globalThis.__BASE_PATH__;
  let opened = null;
  globalThis._openStudyEmbeddedNewTab = (slug) => { opened = slug; };
  delete globalThis.StudyPanel; delete globalThis._openStudyPanel;
  globalThis.VivPanelDock = { make() { throw new Error('make must not be called'); } };
  globalThis.VivSurface = { register() { return { id: 'study', ctl: fakeCtl() }; } };
  delete require.cache[require.resolve(SRC)];
  require(SRC);
  return { get opened() { return opened; } };
}

// Published-bundle fetch: un-suffixed path 404s, the .json snapshot path serves it.
function snapshotFetch(order) {
  const urls = [];
  return {
    urls,
    fetch(url) {
      urls.push(url);
      if (/\.json$/.test(url)) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ studies: order }) });
      }
      return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve(null) });
    },
  };
}

const flush = () => new Promise((r) => setTimeout(r, 30));
let n = 0;
async function t(name, fn) { await fn(); n++; console.log('ok - ' + name); }

(async () => {
  await t('navStudy(+1) opens the next study via the .json snapshot fallback', async () => {
    const order = ['s1', 's2', 's3'];
    const sf = snapshotFetch(order);
    const h = load(sf.fetch, 'inv1', order);
    StudyPanel.open('s2');
    assert.strictEqual(StudyPanel.current(), 's2');
    await flush();                // let the open investigation's order resolve (as in the UI)
    StudyPanel.navStudy(1);
    await flush();
    assert.strictEqual(h.opened, 's3', 'next neighbour opened (got ' + h.opened + ')');
    assert.ok(sf.urls.some((u) => /\.json$/.test(u)), 'the .json snapshot path was requested');
  });

  await t('navStudy(-1) opens the previous study', async () => {
    const order = ['s1', 's2', 's3'];
    const sf = snapshotFetch(order);
    const h = load(sf.fetch, 'inv1', order);
    StudyPanel.open('s2');
    await flush();
    StudyPanel.navStudy(-1);
    await flush();
    assert.strictEqual(h.opened, 's1', 'previous neighbour opened (got ' + h.opened + ')');
  });

  await t('no neighbour past the ends (first study has no previous)', async () => {
    const order = ['s1', 's2', 's3'];
    const sf = snapshotFetch(order);
    const h = load(sf.fetch, 'inv1', order);
    StudyPanel.open('s1');
    await flush();
    StudyPanel.navStudy(-1);
    await flush();
    assert.strictEqual(h.opened, null, 'nothing opened past the first study');
  });

  console.log(n + ' passed');
})().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
