// tests/js/_compose_build_bridge.js — not a test (run_js_tests.sh runs only test_*.js): lets a pytest test hand the
// server's REAL answers to the real static/compose-build.js and read back what the page would show.
//   {"op": "views", "pf": <readiness check>, "statuses": [<build status>...]}  ->  [{kind, view, html}] (view: the page's
//       whole view object, html: its markup)
//   {"op": "confirm", "changes": <GET /api/compose-build/changes>, "route": "source" | "image"}  ->  {text}
const fs = require('fs');
const path = require('path');

const CB = require(path.join(__dirname, '..', '..', 'vivarium_workbench', 'static', 'compose-build.js'));
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
let out;
if (input.op === 'views') {
  out = input.statuses.map((st) => {
    const v = CB.view(input.pf, st, {});
    return { kind: v.kind, view: v, html: CB.markup(v, false) };
  });
} else if (input.op === 'confirm') {
  out = { text: CB.confirmText(input.changes, input.route) };
} else {
  throw new Error('unknown op ' + input.op);
}
process.stdout.write(JSON.stringify(out));
