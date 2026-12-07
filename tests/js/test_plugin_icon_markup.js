// tests/js/test_plugin_icon_markup.js — run with: node tests/js/test_plugin_icon_markup.js
// A plugin dev can set a panel's `icon` to any easy form: a built-in name, an emoji/
// short glyph, a path to an SVG/PNG in the plugin's static dir (or a remote URL), or
// an inline <svg>. iconMarkup resolves each to rail-icon markup.
const assert = require('assert');

const { iconMarkup } = require('../../vivarium_workbench/static/plugin-loader.js');
assert.strictEqual(typeof iconMarkup, 'function', 'iconMarkup must be exported');

// 1. built-in name -> inline SVG using the named path
const board = iconMarkup('board');
assert.ok(/^<svg\b/.test(board), 'named icon renders an <svg>');
assert.ok(board.indexOf('rect') >= 0, 'named "board" uses its path');

// 2. inline SVG passes through unchanged
const raw = '<svg viewBox="0 0 24 24"><path d="M1 1h2"/></svg>';
assert.strictEqual(iconMarkup(raw), raw, 'inline <svg> passes through verbatim');

// 3. relative asset path -> <img> resolved against the plugin static base
const img = iconMarkup('icons/parsimony.svg', '/plugins/demo-plugin/');
assert.ok(/^<img\b/.test(img), 'asset path renders an <img>');
assert.ok(img.indexOf('src="/plugins/demo-plugin/icons/parsimony.svg"') >= 0,
  'relative asset path is prefixed with the plugin static base, got: ' + img);

// 3b. a leading-"./" relative path is normalised
assert.ok(iconMarkup('./a.png', '/plugins/x/').indexOf('src="/plugins/x/a.png"') >= 0,
  './-prefixed path normalised');

// 4. absolute / remote URL -> <img> used as-is
assert.ok(iconMarkup('https://ex.com/i.png').indexOf('src="https://ex.com/i.png"') >= 0,
  'remote URL used verbatim');
assert.ok(iconMarkup('/static/x.svg').indexOf('src="/static/x.svg"') >= 0,
  'root-absolute path used verbatim');

// 5. emoji / short glyph -> text span
const glyph = iconMarkup('🧩');
assert.ok(/viv-rail-link-glyph/.test(glyph) && glyph.indexOf('🧩') >= 0,
  'emoji renders a glyph span, got: ' + glyph);

// 6. unknown name -> default svg (never throws, never empty)
assert.ok(/^<svg\b/.test(iconMarkup('totally-unknown-name')), 'unknown name falls back to a default svg');
assert.ok(/^<svg\b/.test(iconMarkup('')), 'empty icon falls back to a default svg');
assert.ok(/^<svg\b/.test(iconMarkup(undefined)), 'missing icon falls back to a default svg');

// 7. an <img>/glyph escapes its attribute/text (no raw quotes/brackets injected)
assert.ok(iconMarkup('a"b.png').indexOf('a"b.png') < 0, 'img src is attribute-escaped');

console.log('ok - plugin icon markup forms');
