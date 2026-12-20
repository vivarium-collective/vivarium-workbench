// tests/js/test_plugins_market.js — run: node tests/js/test_plugins_market.js
// static/plugins-market.js: the Catalog "Plugins" artifact type — cards from /api/plugins-catalog,
// one-click Enable/Disable (POST {name}) + a restart notice.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(
  path.join(__dirname, '../../vivarium_workbench/static/plugins-market.js'), 'utf8');

const PLUGINS = [
  { name: 'viva-parsimony', display_name: 'Parsimony 3D', description: 'Parsimonious 3D viewer.',
    adds: ['3D viewer panel', 'Graph panel'], requires: ['viva-cpm', 'numpy'], repo: 'https://github.com/vivarium-collective/viva-parsimony',
    installed: true, enabled: true },
  { name: 'viva-other', display_name: 'Other Plugin', description: 'Does other things.',
    adds: ['a tab'], requires: [], repo: 'https://github.com/vivarium-collective/viva-other',
    installed: false, enabled: false },
];

function load(responses, extra) {
  const calls = [];
  const toasts = [];
  const win = {
    fetch(url, opts) {
      calls.push({ url, opts });
      const r = responses[(opts && opts.method) === 'POST' ? url : 'GET'];
      const res = typeof r === 'function' ? r(opts) : r;
      const out = { ok: res.ok !== false, status: res.status || 200, json: () => Promise.resolve(res.body) };
      return res.gate ? res.gate.then(() => out) : Promise.resolve(out);
    },
    _showToast(msg, o) { toasts.push({ msg, o }); },
  };
  win.window = win;
  Object.assign(win, extra || {});
  vm.createContext(win);
  vm.runInContext(SRC, win);
  return { PM: win.PluginsMarket, calls, toasts, win };
}
function makeHost() {
  const h = { innerHTML: '', handlers: {}, addEventListener(t, f) { this.handlers[t] = f; } };
  return h;
}
function clickBtn(host, name, act) {
  const btn = { getAttribute: (k) => ({ 'data-plugin-act': act, 'data-plugin-name': name })[k] };
  const target = { closest: (sel) => (sel.indexOf('data-plugin-act') !== -1 ? btn : null) };
  return host.handlers.click({ target, preventDefault() {}, stopPropagation() {} });
}

const tests = [];
function test(name, fn) { tests.push([name, fn]); }

test('renders one card per plugin with badge, button, description, requires, repo link', async () => {
  const { PM, calls } = load({ GET: { body: { plugins: PLUGINS } } });
  const host = makeHost();
  await PM.render(host);
  assert.strictEqual(calls[0].url, '/api/plugins-catalog');
  const cards = host.innerHTML.split('class="market-card plugin-card').length - 1;
  assert.strictEqual(cards, 2);
  const [a, b] = host.innerHTML.split('class="market-card plugin-card').slice(1);
  assert.ok(a.includes('Parsimony 3D') && a.includes('Parsimonious 3D viewer.') && a.includes('3D viewer panel, Graph panel'));
  assert.ok(a.includes('viva-cpm') && a.includes('numpy'));
  assert.ok(a.includes('href="https://github.com/vivarium-collective/viva-parsimony"'));
  assert.ok(a.includes('plugin-badge-enabled') && a.includes('Enabled here'));
  assert.ok(a.includes('data-plugin-act="disable"') && a.includes('>Disable<'));
  assert.ok(b.includes('plugin-badge-available') && b.includes('data-plugin-act="enable"') && b.includes('>Enable<'));
  assert.ok(!b.includes('data-plugin-act="disable"'));
});

test('installed-but-disabled shows installed badge + Enable', () => {
  const { PM } = load({});
  const h = PM.html([{ name: 'x', display_name: 'X', installed: true, enabled: false, requires: [] }]);
  assert.ok(h.includes('plugin-badge-installed') && h.includes('data-plugin-act="enable"'));
});

test('escapes markup in plugin fields', () => {
  const { PM } = load({});
  const h = PM.html([{ name: 'x', display_name: '<img src=x>', description: '<b>', requires: [] }]);
  assert.ok(!h.includes('<img') && !h.includes('<b>'));
});

test('Enable POSTs {name}, shows restart notice, refreshes state', async () => {
  const state = { enabled: false };
  const { PM, calls, toasts } = load({
    GET: () => ({ body: { plugins: [Object.assign({}, PLUGINS[1], { installed: state.enabled, enabled: state.enabled })] } }),
    '/api/plugin-enable': () => { state.enabled = true; return { body: { ok: true, name: 'viva-other', restart_required: true } }; },
  });
  const host = makeHost();
  await PM.render(host);
  await clickBtn(host, 'viva-other', 'enable');
  const post = calls.find((c) => c.url === '/api/plugin-enable');
  assert.ok(post, 'POSTed enable');
  assert.deepStrictEqual(JSON.parse(post.opts.body), { name: 'viva-other' });
  assert.ok(/restart the workbench/i.test(toasts[0].msg));
  assert.ok(host.innerHTML.includes('data-plugin-act="disable"'));
});

test('failed call surfaces the returned error', async () => {
  const { PM, toasts } = load({
    GET: { body: { plugins: PLUGINS } },
    '/api/plugin-disable': { ok: false, status: 500, body: { ok: false, error: 'pip exploded' } },
  });
  const host = makeHost();
  await PM.render(host);
  await clickBtn(host, 'viva-parsimony', 'disable');
  assert.ok(toasts[0].msg.includes('pip exploded'));
  assert.strictEqual(toasts[0].o.danger, true);
});

test('failed enable appends the install log tail to the toast', async () => {
  const { PM, toasts } = load({
    GET: { body: { plugins: PLUGINS } },
    '/api/plugin-enable': { ok: false, status: 500, body: { ok: false, error: 'install failed',
      log: 'Resolved 0 packages\nerror: No solution found when resolving dependencies\n  Because viva-knowledge-layer was not found in the package registry' } },
  });
  const host = makeHost();
  await PM.render(host);
  await clickBtn(host, 'viva-other', 'enable');
  assert.ok(toasts[0].msg.includes('install failed'));
  assert.ok(toasts[0].msg.includes('not found in the package registry'), 'log tail is shown');
  assert.strictEqual(toasts[0].o.danger, true);
});

test('non-http repo URL is not linked', () => {
  const { PM } = load({});
  const h = PM.html([{ name: 'x', repo: 'javascript:alert(1)', requires: [] }]);
  assert.ok(!h.includes('javascript:') && !h.includes('plugin-repo-link'));
});

test('catalog fetch non-ok is not cached', async () => {
  let n = 0;
  const { PM } = load({ GET: () => (++n === 1 ? { ok: false, status: 500, body: {} } : { body: { plugins: PLUGINS } }) });
  const h1 = makeHost(); await PM.render(h1);
  assert.ok(h1.innerHTML.includes('unavailable'));
  const h2 = makeHost(); await PM.render(h2);
  assert.ok(h2.innerHTML.includes('Parsimony 3D'));
});

test('double-click does not fire a second POST while pending', async () => {
  let release; const gate = new Promise((r) => { release = r; });
  const { PM, calls } = load({ GET: { body: { plugins: PLUGINS } },
    '/api/plugin-enable': { gate, body: { ok: true } } });
  const host = makeHost(); await PM.render(host);
  const first = clickBtn(host, 'viva-other', 'enable');
  await clickBtn(host, 'viva-other', 'enable');
  release(); await first;
  assert.strictEqual(calls.filter((c) => c.url === '/api/plugin-enable').length, 1);
});

test('refetch failure after successful action shows no failure toast', async () => {
  let gets = 0;
  const { PM, toasts } = load({
    GET: () => (++gets === 1 ? { body: { plugins: PLUGINS } } : { ok: false, status: 500, body: {} }),
    '/api/plugin-enable': { body: { ok: true } },
  });
  const host = makeHost(); await PM.render(host);
  await clickBtn(host, 'viva-other', 'enable');
  assert.strictEqual(toasts.length, 1);
  assert.ok(/restart the workbench/i.test(toasts[0].msg));
});

test('snapshot mode reads the baked catalog URL from DataSource', async () => {
  const { PM, calls } = load(
    { GET: { body: { plugins: PLUGINS } } },
    {
      __DASH_CONFIG__: { mode: 'snapshot' },
      DataSource: { pluginsCatalogUrl: () => '/ws/api/plugins-catalog.json', apiUrl: (p) => p },
    });
  const host = makeHost();
  await PM.render(host);
  assert.strictEqual(calls[0].url, '/ws/api/plugins-catalog.json');
  assert.ok(host.innerHTML.includes('Parsimony 3D'), 'still lists plugins offline');
});

test('snapshot mode (read-only) hides Enable/Disable buttons', () => {
  const { PM } = load({}, { __DASH_CONFIG__: { mode: 'snapshot' } });
  const h = PM.html(PLUGINS);
  assert.ok(!h.includes('data-plugin-act'), 'no action buttons in read-only');
  assert.ok(!h.includes('plugin-act'));
  // still informative: badges and descriptions remain
  assert.ok(h.includes('plugin-badge-enabled') && h.includes('Parsimonious 3D viewer.'));
});

test('live mode keeps Enable/Disable buttons', () => {
  const { PM } = load({});  // no __DASH_CONFIG__ → not snapshot
  const h = PM.html(PLUGINS);
  assert.ok(h.includes('data-plugin-act="disable"') && h.includes('data-plugin-act="enable"'));
});

(async () => {
  for (const [name, fn] of tests) {
    try { await fn(); console.log('ok - ' + name); }
    catch (e) { console.error('FAIL - ' + name + '\n' + (e.stack || e)); process.exitCode = 1; }
  }
})();
