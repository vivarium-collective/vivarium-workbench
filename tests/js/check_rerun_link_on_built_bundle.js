// node tests/js/check_rerun_link_on_built_bundle.js <bundle> <study slug> <origin>
// Not a test of its own (scripts/run_js_tests.sh runs test_*.js): tests/test_published_study.py builds a real bundle and
// runs this over it. It takes nothing from the workbench source tree: the study shell's own config, the scripts the
// shell loads (in its order) and the bundle's own snapshot.json, which a static host would serve, are all it uses.
// Prints the links the page would show, as JSON.
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { fakeDocument, host, texts, anchors } = require('./fake_dom');

const [bundle, slug, origin] = process.argv.slice(2);
const html = fs.readFileSync(path.join(bundle, 'studies', slug, 'index.html'), 'utf8');

const config = html.match(/window\.__DASH_CONFIG__ = \{[^\n]*?\};/);
if (!config) throw new Error('the study shell has no __DASH_CONFIG__ script');
const scripts = [...html.matchAll(/<script src="([^"]+)"/g)].map((m) => m[1]);

const win = {
  location: { origin },
  setTimeout: (fn) => fn(),
  console,
  fetch(url) {
    const prefix = (win.__DASH_CONFIG__ && win.__DASH_CONFIG__.basePath) || '';
    const file = path.join(bundle, url.slice(prefix.length));
    if (!url.startsWith(prefix) || !fs.existsSync(file)) {
      return Promise.resolve({ ok: false, status: 404, headers: { get: () => null }, json: () => Promise.reject(new Error('404')) });
    }
    return Promise.resolve({ ok: true, status: 200, headers: { get: () => null }, json: () => Promise.resolve(JSON.parse(fs.readFileSync(file, 'utf8'))) });
  },
};
win.window = win;
win.document = fakeDocument();
vm.createContext(win);
vm.runInContext(config[0], win);

// the scripts the shell loads, from where the shell says they are
const prefix = win.__DASH_CONFIG__.basePath || '';
for (const src of scripts.filter((s) => /\/(data-source|rerun-link)\.js$/.test(s))) {
  if (!src.startsWith(prefix + '/assets/')) throw new Error(src + ' is not under the base path');
  vm.runInContext(fs.readFileSync(path.join(bundle, src.slice(prefix.length)), 'utf8'), win);
}
if (!win.DataSource || !win.RerunLink) throw new Error('the shell does not load data-source.js and rerun-link.js: ' + scripts.join(' '));

const h = host(win.document);
win.RerunLink.mount(h, slug).then(() => {
  console.log(JSON.stringify({
    shown: h.style.display !== 'none', links: anchors(h).map((a) => a.href), texts: texts(h), scripts,
    config: win.__DASH_CONFIG__,
  }));
});
