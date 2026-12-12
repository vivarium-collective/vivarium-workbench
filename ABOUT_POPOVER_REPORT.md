# About popover report

## Changes
- Rail About: `<a data-page=about class=menu-link>` -> `<button id=viv-rail-about aria-haspopup=dialog aria-expanded aria-controls=viv-about-pop>` (same icon/label).
- Added `#viv-about-pop` (logo, title, tagline, links: vivaworkbench.org, User's guide, GitHub, footer "Built by Vivarium Lab" -> vivariumlab.com) right after `</aside>`.
- Deleted `#page-about` section entirely.
- Removed 'about' from both `validPages` arrays in walkthrough.js and from `HASH_TO_SECTION` in hub-url.js.
- New `static/about-pop.js` (open on click, position right of rail bottom-aligned and clamped on-screen, Escape closes + refocus, outside-click closes, resize reposition); script tag added after workspace-picker.js.
- CSS `.viv-about-pop*` + button reset for `#viv-rail-about` in style.css. Old `.about-*` CSS left in place (unused, harmless).
- Snapshot: no CSS hides `#viv-rail-about` or the popover (snapshot-readonly.css only hides `.viv-rail-footer-link`); comment updated.

## TDD
- RED: `node tests/js/test_about_pop.js` -> fails, Cannot find module about-pop.js.
- GREEN: `node tests/js/test_about_pop.js` -> `test_about_pop: ok`.
- `bash scripts/run_js_tests.sh` -> all 108 JS test file(s) passed.
- pytest render/template subset -> 393 passed, 21 skipped.

## Concerns
- Old `.about-*` CSS now dead; `#about` hash links (old bookmarks) fall through to default page.
- Visual check in a real browser not performed (DOM stub tests only).
