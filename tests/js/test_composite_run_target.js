// tests/js/test_composite_run_target.js — run with: node tests/js/test_composite_run_target.js
//
// A card's "Runs: Cloud" badge is the workspace's answer. For an inferred compose-api environment and a signed-in caller,
// each card also asks /api/remote-dispatch-preflight?composite=<id> (compose-api refuses a class no registered simulator
// provides, only after a run is sent), and a refusal replaces that card's badge, not the other cards'. The real
// functions are lifted out of the IIFE (like test_run_target_badge.js), run over a fake document and fetch.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const SRC = fs.readFileSync(
  path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'composite-card.js'), 'utf8');

function extract(name) {
  const start = SRC.indexOf('function ' + name + '(');
  assert.ok(start !== -1, name + ' not found in composite-card.js');
  let depth = 0, i = SRC.indexOf('{', start);
  for (; i < SRC.length; i++) {
    if (SRC[i] === '{') depth++;
    else if (SRC[i] === '}' && --depth === 0) break;
  }
  return SRC.slice(start, i + 1);
}

function badge(id) {
  const attrs = { 'data-composite': id };
  return { textContent: '', title: '', style: {}, getAttribute: (k) => attrs[k] || null, setAttribute: (k, v) => { attrs[k] = v; } };
}

function world(badges, answers) {
  const calls = [];
  const win = { _compositePreflight: {}, __BASE_PATH__: '' };
  const doc = { querySelectorAll: (sel) => (/pcard-runtarget/.test(sel) ? badges : []) };
  const fetch = (url) => {
    calls.push(url);
    const id = decodeURIComponent(url.split('composite=')[1]);
    return Promise.resolve({ ok: true, json: () => Promise.resolve(answers[id] || null) });
  };
  // eslint-disable-next-line no-new-func
  const api = new Function('window', 'document', 'fetch',
    ['_selectedBuildTip', '_computeRunTarget', '_runTargetClickable', '_signInOffered', '_nextStepsHtml', '_applyNextSteps', '_applyRunTargetBadges',
      '_checkCompositeRunTargets'].map(extract).join('\n') +
    '\nreturn {apply: _applyRunTargetBadges, check: _checkCompositeRunTargets};')(win, doc, fetch);
  return { api, win, calls };
}

const inferred = { target: 'deployment', dispatch: 'compose-api', ok: true, reason: 'inferred', signed_in: true,
  message: 'compose-api infers one' };
const refusal = { composite: 'bad', target: 'deployment', dispatch: 'compose-api', ok: false, reason: 'not-in-environment',
  message: "compose-api cannot run composite 'bad': local:x.Y: module `x` is not provided by any registered simulator" };

(async () => {
  const good = badge('good'), bad = badge('bad');
  const w = world([good, bad], { bad: refusal, good: Object.assign({}, inferred) });
  w.api.apply(inferred);
  assert.strictEqual(good.textContent, 'Runs: Cloud');
  assert.strictEqual(bad.textContent, 'Runs: Cloud', 'before the composite is asked, the workspace answer stands');

  w.api.check(inferred, '');
  await new Promise((r) => setTimeout(r, 10));
  assert.deepStrictEqual(w.calls.sort(), ['/api/remote-dispatch-preflight?composite=bad',
    '/api/remote-dispatch-preflight?composite=good'], 'one request per composite');
  assert.strictEqual(bad.textContent, 'Runs: Cloud · not ready ⚠', 'a refused composite says so on its own card');
  assert.ok(/not provided by any registered simulator/.test(bad.title), 'with the reason in the tooltip');
  assert.strictEqual(good.textContent, 'Runs: Cloud', 'another composite is untouched');

  w.api.check(inferred, '');
  await new Promise((r) => setTimeout(r, 10));
  assert.strictEqual(w.calls.length, 2, 'a composite already asked is not asked again');

  // Only this composite's refusal sticks: any other ok:false body (compose-api briefly unreachable) is the
  // workspace's, already on the badge, and is not cached as the card's.
  const t = badge('bad');
  const w3 = world([t], { bad: { target: 'deployment', dispatch: 'compose-api', ok: false, reason: 'backend error',
    composite: 'other', message: 'unreachable' } });
  w3.api.apply(inferred);
  w3.api.check(inferred, '');
  await new Promise((r) => setTimeout(r, 10));
  assert.strictEqual(t.textContent, 'Runs: Cloud', 'a transient workspace failure does not stick to the card');
  assert.deepStrictEqual(w3.win._compositePreflight, {}, 'and is not cached');

  // Not asked at all: signed out (private entries would read as missing), a named environment, not ready, local.
  for (const pf of [Object.assign({}, inferred, { signed_in: false }), Object.assign({}, inferred, { reason: 'environment' }),
    Object.assign({}, inferred, { ok: false }), { target: 'local', ok: true, reason: 'local' }, null]) {
    const w2 = world([badge('bad')], { bad: refusal });
    w2.api.check(pf, '');
    await new Promise((r) => setTimeout(r, 5));
    assert.strictEqual(w2.calls.length, 0, 'no per-composite request for ' + JSON.stringify(pf));
  }
  console.log('ok: per-composite run target');
})().catch((e) => { console.error(e); process.exit(1); });
