// tests/js/test_about_pop.js — run with: node tests/js/test_about_pop.js
// About is a compact popover anchored to the rail button (not a page).
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..', '..', 'vivarium_workbench');

function el(id) {
  return {
    id, hidden: true, attrs: {}, style: {}, focused: false, listeners: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
    contains(n) { return n === this; },
    focus() { this.focused = true; },
    getBoundingClientRect() { return { top: 700, bottom: 740, left: 0, right: 220, width: 220, height: 40 }; },
    offsetHeight: 200, offsetWidth: 300,
  };
}
function setup() {
  const btn = el('viv-rail-about'), pop = el('viv-about-pop');
  pop.contains = (n) => n === pop;
  const doc = { listeners: {}, getElementById: (i) => ({ 'viv-rail-about': btn, 'viv-about-pop': pop }[i]),
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); } };
  const win = { innerWidth: 1200, innerHeight: 800 };
  require(path.join(root, 'static', 'about-pop.js')).init(doc, win);
  const fire = (o, t, e) => (o.listeners[t] || []).forEach((f) => f(e || {}));
  return { btn, pop, doc, fire };
}

// opens on click
let s = setup();
s.fire(s.btn, 'click', { preventDefault() {}, stopPropagation() {} });
assert.strictEqual(s.pop.hidden, false, 'popover opens');
assert.strictEqual(s.btn.getAttribute('aria-expanded'), 'true');
assert.ok(parseInt(s.pop.style.left) >= 220, 'positioned right of the rail');
assert.ok(parseInt(s.pop.style.top) >= 0, 'on screen');

// click again toggles closed
s.fire(s.btn, 'click', { preventDefault() {}, stopPropagation() {} });
assert.strictEqual(s.pop.hidden, true);

// Escape closes and returns focus
s = setup();
s.fire(s.btn, 'click', { stopPropagation() {} });
s.fire(s.doc, 'keydown', { key: 'Escape' });
assert.strictEqual(s.pop.hidden, true);
assert.strictEqual(s.btn.getAttribute('aria-expanded'), 'false');
assert.ok(s.btn.focused, 'focus returns to button');

// outside click closes; inside click does not
s = setup();
s.fire(s.btn, 'click', { stopPropagation() {} });
s.fire(s.doc, 'click', { target: s.pop });
assert.strictEqual(s.pop.hidden, false, 'inside click keeps open');
s.fire(s.doc, 'click', { target: {} });
assert.strictEqual(s.pop.hidden, true, 'outside click closes');
assert.strictEqual(s.btn.getAttribute('aria-expanded'), 'false', 'aria-expanded false after outside click');

// template: popover markup + links, page gone
const tpl = fs.readFileSync(path.join(root, 'templates', 'index.html.j2'), 'utf8');
const m = tpl.match(/<div id="viv-about-pop"[\s\S]*?<!-- \/viv-about-pop -->/);
assert.ok(m, 'popover block present');
assert.ok(m[0].includes('href="https://vivaworkbench.org"'));
assert.ok(m[0].includes('href="https://vivariumlab.com"'));
assert.ok(!/id="page-about"/.test(tpl), 'page-about removed');
assert.ok(!/data-page="about"/.test(tpl), 'no about page nav');
console.log('test_about_pop: ok');
