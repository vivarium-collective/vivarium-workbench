// tests/js/test_rerun_link.js — run: node tests/js/test_rerun_link.js
// static/rerun-link.js: a published study page links each re-run unit in snapshot.json to compose-api's run page. The
// link's names are compose-api's (compose-api docs/webapp.md, "Re-run links"); what it must not do is offer a link
// that cannot work (no address, a document not at https, a unit without its digest), run outside a snapshot, or turn
// anything the snapshot says into markup. It reads snapshot.json through the real data-source.js.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { fakeDocument, host, texts, anchors, all } = require('./fake_dom');

const STATIC = path.join(__dirname, '../../vivarium_workbench/static');
const DATA_SOURCE = fs.readFileSync(path.join(STATIC, 'data-source.js'), 'utf8');
const RERUN = fs.readFileSync(path.join(STATIC, 'rerun-link.js'), 'utf8');

const SHA = 'a'.repeat(64);
const UNIT = {
  id: 'one-configuration', label: 'One configuration, NF-kB intact', cost: 'about 17 minutes',
  document: 'studies/nfkb/rerun/one-configuration.pbg', sha256: SHA,
  environment: { name: 'mash-bb433b1002', version: 3 }, interval_time: 86400.0, tags: ['nfkb-s3-distance-rerun'],
};
const SNAPSHOT = { studies: [{ slug: 'other' }, { slug: 'nfkb', rerun: [UNIT] }] };
const CONFIG = { mode: 'snapshot', basePath: '/repo', composeApiUrl: 'https://compose.example' };

/** `answers`: what the host replies to each fetch, in order, the last one repeating: a status and a body, or an error. */
function load({ config, answers, origin }) {
  const calls = [];
  const queue = (answers || [{ body: SNAPSHOT }]).slice();
  const win = {
    __DASH_CONFIG__: config,
    location: { origin: origin || 'https://org.github.io' },
    setTimeout: (fn) => fn(),   // DataSource backs off between retries; not here
    fetch(url, opts) {
      calls.push([url, opts]);
      const next = queue.length > 1 ? queue.shift() : queue[0];
      if (next.throw) return Promise.reject(next.throw);
      const status = next.status || 200;
      return Promise.resolve({
        ok: status < 400, status, headers: { get: () => null },
        json: () => Promise.resolve(next.body),
      });
    },
  };
  win.window = win;
  win.document = fakeDocument();
  win.console = { warn(...a) { win.warned = (win.warned || []).concat([a.join(' ')]); } };
  vm.createContext(win);
  vm.runInContext(DATA_SOURCE, win);
  vm.runInContext(RERUN, win);
  return { RL: win.RerunLink, calls, document: win.document, win };
}

const tests = [];
function test(name, fn) { tests.push([name, fn]); }

const base = () => load({ config: { mode: 'snapshot' } }).RL;
const parse = (href) => new URL(href).searchParams;

// ---- the link ------------------------------------------------------------------------------------------------------

test('the link carries the document, its digest and the run settings under compose-api\'s names', () => {
  const href = base().href('https://compose.example', 'https://org.github.io/repo/studies/nfkb/rerun/one.pbg', UNIT);
  assert.strictEqual(href,
    'https://compose.example/ui/simulations/new?document=https%3A%2F%2Forg.github.io%2Frepo%2Fstudies%2Fnfkb%2Frerun%2Fone.pbg'
    + '&sha256=' + SHA + '&environment=mash-bb433b1002&environment_version=3&interval_time=86400'
    + '&tags=nfkb-s3-distance-rerun&description=One%20configuration%2C%20NF-kB%20intact');
});

test('each tag is its own parameter, and every value is encoded', () => {
  const href = base().href('https://compose.example/', 'https://h/x.pbg',
    { ...UNIT, tags: ['a b', 'c&d=e', 'v1.0+x'], label: 'x&y' });
  const q = parse(href);
  assert.deepStrictEqual(q.getAll('tags'), ['a b', 'c&d=e', 'v1.0+x']);
  assert.strictEqual(q.get('description'), 'x&y');
  assert.strictEqual(q.get('document'), 'https://h/x.pbg');
  assert.ok(href.startsWith('https://compose.example/ui/'), 'a trailing slash on the address is not doubled');
});

test('a non-ASCII label survives the round trip', () => {
  const label = 'Étude α — 実行';
  assert.strictEqual(parse(base().href('https://c.example', 'https://h/x.pbg', { ...UNIT, label })).get('description'), label);
});

test('a unit with no tags or label adds neither parameter, and a tags field that is not a list is ignored', () => {
  for (const over of [{ tags: [], label: '' }, { tags: 'not-a-list', label: '' }, { tags: undefined, label: '' }]) {
    const q = parse(base().href('https://c.example', 'https://h/x.pbg', { ...UNIT, ...over }));
    assert.strictEqual(q.has('tags'), false);
    assert.strictEqual(q.has('description'), false);
  }
});

test('a link that cannot work is not offered', () => {
  const RL = base();
  const doc = 'https://h/x.pbg';
  assert.strictEqual(RL.href('', doc, UNIT), null, 'no compose-api address');
  assert.strictEqual(RL.href('not an address', doc, UNIT), null);
  for (const bad of ['javascript:alert(1)', 'ftp://h.example', '//h.example', 'data:text/html,x']) {
    assert.strictEqual(RL.href(bad, doc, UNIT), null, bad);
  }
  assert.strictEqual(RL.href('https://c.example', 'http://localhost:8000/x.pbg', UNIT), null, 'a document not at https');
  assert.strictEqual(RL.href('https://c.example', '', UNIT), null);
  assert.strictEqual(RL.href('https://c.example', doc, { ...UNIT, sha256: '' }), null, 'no digest');
  assert.strictEqual(RL.href('https://c.example', doc, { ...UNIT, environment: undefined }), null);
  assert.strictEqual(RL.href('https://c.example', doc, { ...UNIT, interval_time: undefined }), null, 'no run length');
  assert.strictEqual(RL.href('https://c.example', doc, { ...UNIT, interval_time: '10' }), null);
});

test('the document is found under the bundle\'s base path, each path segment encoded', () => {
  const RL = base();
  assert.strictEqual(RL.documentUrl('https://org.github.io', '/repo', 'studies/a/rerun/x.pbg'),
    'https://org.github.io/repo/studies/a/rerun/x.pbg');
  assert.strictEqual(RL.documentUrl('https://org.github.io', '', 'studies/a/rerun/x.pbg'),
    'https://org.github.io/studies/a/rerun/x.pbg');
  assert.strictEqual(RL.documentUrl('https://org.github.io', '/repo/', 'studies/a/rerun/x.pbg'),
    'https://org.github.io/repo/studies/a/rerun/x.pbg');
  // a `#` or `?` in a study's directory name would otherwise end the path where compose-api's page parses the address
  const url = RL.documentUrl('https://org.github.io', '/repo', 'studies/a#b/rerun/c?d.pbg');
  assert.strictEqual(url, 'https://org.github.io/repo/studies/a%23b/rerun/c%3Fd.pbg');
  const parsed = new URL(url);
  assert.strictEqual(parsed.pathname, '/repo/studies/a%23b/rerun/c%3Fd.pbg');
  assert.strictEqual(parsed.hash, '');
});

// ---- the panel -----------------------------------------------------------------------------------------------------

test('mount shows the study\'s units, linking each to the document in this bundle', async () => {
  const { RL, calls, document } = load({ config: CONFIG });
  const h = host(document);
  await RL.mount(h, 'nfkb');
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0][0], '/repo/snapshot.json', 'read through DataSource, under the bundle\'s base path');
  assert.strictEqual(h.style.display, '');
  const [a] = anchors(h);
  const q = parse(a.href);
  assert.strictEqual(q.get('document'), 'https://org.github.io/repo/studies/nfkb/rerun/one-configuration.pbg');
  assert.strictEqual(q.get('sha256'), SHA);
  assert.strictEqual(a.target, '_blank');
  assert.strictEqual(a.rel, 'noopener');
  assert.ok(texts(h).includes('One configuration, NF-kB intact'));
  assert.ok(texts(h).some((t) => /Sign in there before sending/.test(t)), 'the reader is told to sign in first');
});

test('what the snapshot says is shown as text, never as markup', async () => {
  const hostile = '<img src=x onerror=alert(1)>';
  const snapshot = { studies: [{ slug: 'nfkb', rerun: [{ ...UNIT, label: hostile, cost: '<b>x</b>' }] }] };
  const { RL, document } = load({ config: CONFIG, answers: [{ body: snapshot }] });
  const h = host(document);
  await RL.mount(h, 'nfkb');
  assert.ok(texts(h).includes(hostile) && texts(h).includes('<b>x</b>'));
  assert.deepStrictEqual(all(h).map((n) => n.tag).filter((t) => !['div', 'strong', 'span', 'a'].includes(t)), []);
});

test('a document that is not at https gets the reason, not a link, and no sign-in advice', async () => {
  const { RL, document } = load({ config: CONFIG, origin: 'http://localhost:8000' });
  const h = host(document);
  await RL.mount(h, 'nfkb');
  assert.deepStrictEqual(anchors(h), []);
  assert.ok(texts(h).some((t) => /https address/.test(t)));
  assert.ok(!texts(h).some((t) => /Sign in there/.test(t)));
});

test('a study with no units shows nothing', async () => {
  const { RL, document } = load({ config: CONFIG });
  const h = host(document);
  await RL.mount(h, 'other');
  assert.strictEqual(h.style.display, 'none');
  assert.strictEqual(h.children.length, 0);
  await RL.mount(h, 'not-in-the-snapshot');
  assert.strictEqual(h.style.display, 'none');
});

test('nothing is fetched or shown outside a snapshot, or without a compose-api address', async () => {
  for (const config of [{ mode: 'local-server', composeApiUrl: 'https://compose.example' }, { mode: 'snapshot' }]) {
    const { RL, calls, document } = load({ config });
    const h = host(document);
    await RL.mount(h, 'nfkb');
    assert.strictEqual(calls.length, 0);
    assert.strictEqual(h.style.display, 'none');
  }
});

test('a snapshot.json that cannot be read, or is not in the shape the workbench writes, leaves the page as it was, with a warning', async () => {
  // a 404 whose body would be well-formed: only the status says there is no snapshot
  for (const answers of [[{ status: 404, body: SNAPSHOT }], [{ throw: new Error('network') }],
                         [{ body: { studies: 'x' } }], [{ body: { studies: [{ slug: 'nfkb', rerun: 'x' }] } }]]) {
    const { RL, document, win } = load({ config: CONFIG, answers });
    const h = host(document);
    await RL.mount(h, 'nfkb');
    assert.strictEqual(h.style.display, 'none', JSON.stringify(answers));
    assert.strictEqual(h.children.length, 0);
    assert.ok(win.warned && win.warned.length, 'said: ' + JSON.stringify(answers));
  }
});

test('a snapshot with no studies, or entries that are not studies, is a study with no units, not a fault', async () => {
  for (const answers of [[{ body: null }], [{ body: {} }], [{ body: { studies: [] } }], [{ body: { studies: [null, 3] } }]]) {
    const { RL, document, win } = load({ config: CONFIG, answers });
    const h = host(document);
    await RL.mount(h, 'nfkb');
    assert.strictEqual(h.style.display, 'none', JSON.stringify(answers));
    assert.strictEqual(h.children.length, 0);
    assert.ok(!win.warned, JSON.stringify(answers));
  }
});

test('a rate-limited host is retried, as for the bundle\'s other files', async () => {
  const { RL, calls, document } = load({ config: CONFIG, answers: [{ status: 429 }, { status: 503 }, { body: SNAPSHOT }] });
  const h = host(document);
  await RL.mount(h, 'nfkb');
  assert.strictEqual(calls.length, 3);
  assert.strictEqual(anchors(h).length, 1);
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); console.log('ok   ' + name); }
    catch (e) { failed++; console.log('FAIL ' + name + '\n' + e.stack); }
  }
  if (failed) { console.log(failed + ' failed'); process.exit(1); }
  console.log(tests.length + ' passed');
})();
