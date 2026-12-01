// tests/js/test_study_detail_api_guard.js — run: node tests/js/test_study_detail_api_guard.js
// study-detail.js's api() helper parsed every response as JSON. A plain-text body (a proxy, a server older than its
// JSON error handler, an error after the response began) rejected with a SyntaxError, which the callers showed as
// "Run failed: network error — SyntaxError: Unexpected token 'I', "Internal S"... is not valid JSON".
// Runs the REAL api() from study-detail.js against a fake fetch.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const src = fs.readFileSync(path.join(__dirname, '../../vivarium_workbench/static/study-detail.js'), 'utf8');
const start = src.indexOf('function api(method, path, body) {');
assert.ok(start >= 0, 'api() not found in study-detail.js');
let depth = 0, end = -1;
for (let i = src.indexOf('{', start); i < src.length; i++) {
  if (src[i] === '{') depth++;
  else if (src[i] === '}' && --depth === 0) { end = i + 1; break; }
}
const apiSrc = src.slice(start, end);

function apiWith(response) {
  const fetch = () => Promise.resolve({
    status: response.status,
    text: () => Promise.resolve(response.text),
    json: () => Promise.reject(new SyntaxError('json() must not be used')),
  });
  return new Function('fetch', apiSrc + '; return api;')(fetch);
}

(async () => {
  let r = await apiWith({status: 200, text: '{"run_id": "r1"}'})('POST', '/api/x', {a: 1});
  assert.deepStrictEqual(r, {status: 200, body: {run_id: 'r1'}}, 'JSON is parsed as before');

  r = await apiWith({status: 500, text: 'Internal Server Error'})('POST', '/api/x', {});
  assert.strictEqual(r.status, 500);
  assert.deepStrictEqual(r.body, {error: 'Internal Server Error'}, 'plain text becomes the error, not a SyntaxError');

  r = await apiWith({status: 502, text: ''})('GET', '/api/x');
  assert.deepStrictEqual(r, {status: 502, body: {error: 'HTTP 502'}}, 'an empty failure still carries its status');

  r = await apiWith({status: 204, text: ''})('POST', '/api/x', {});
  assert.deepStrictEqual(r, {status: 204, body: {}}, 'an empty success is an empty body');

  r = await apiWith({status: 500, text: 'x'.repeat(1000)})('GET', '/api/x');
  assert.strictEqual(r.body.error.length, 300, 'a long page is cut');
  console.log('ok');
})().catch((e) => { console.error(e); process.exit(1); });
