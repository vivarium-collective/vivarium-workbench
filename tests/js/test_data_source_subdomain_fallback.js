// tests/js/test_data_source_subdomain_fallback.js — run: node tests/js/test_data_source_subdomain_fallback.js
//
// A migrated hub repo's github.io/<repo>/workbench bundle 301s to a dead subdomain
// subpath. When ?data= points there, DataSource must fall back to the subdomain root
// (recorded as altBasePath at boot) and promote it for subsequent fetches — while a
// genuinely non-migrated github.io bundle (no alt) is never redirected.
const assert = require("assert");

const GH = "https://vivarium-collective.github.io/viva-mgen/workbench";
const SUB = "https://viva-mgen.vivaworkbench.org";

// Mock fetch: anything under the github.io /workbench origin "fails" (as the 301→404
// does, surfaced to fetch as not-ok); the subdomain root serves 200 JSON.
const calls = [];
global.fetch = async function (url) {
  calls.push(url);
  if (url.indexOf(GH) === 0) return { ok: false, status: 404, headers: { get: () => null } };
  if (url.indexOf(SUB) === 0) return { ok: true, status: 200, json: async () => ({ name: "viva-mgen" }) };
  return { ok: false, status: 500, headers: { get: () => null } };
};
global.window = global;                 // the module is an IIFE invoked with `window`
global.__DASH_CONFIG__ = { mode: "snapshot", basePath: GH, altBasePath: SUB };

require("../../vivarium_workbench/static/data-source.js");
const DataSource = global.DataSource;   // the module assigns itself onto `window`

(async () => {
  const ws = await DataSource.loadWorkspace();
  assert.strictEqual(ws.name, "viva-mgen", "loaded from the subdomain fallback");
  // It tried github.io first, then the subdomain.
  assert.ok(calls.some((u) => u.indexOf(GH) === 0), "tried the github.io origin first");
  assert.ok(calls.some((u) => u.indexOf(SUB) === 0), "fell back to the subdomain");
  // Fallback is promoted: basePath is now the subdomain, alt cleared.
  assert.strictEqual(DataSource.config().basePath, SUB, "basePath promoted to the subdomain");
  assert.strictEqual(DataSource.config().altBasePath, "", "altBasePath cleared after promotion");
  console.log("ok test_data_source_subdomain_fallback");
})().catch((e) => { console.error(e); process.exit(1); });
