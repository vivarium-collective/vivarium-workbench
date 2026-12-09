// tests/js/test_mobile_panels_study_pin.js — run with: node tests/js/test_mobile_panels_study_pin.js
//
// E2: once a study is opened it must PIN to the phone bottom bar so the user can
// tap back into it, and switching to another panel (or Content) must only HIDE
// its sheet — not forget the study. mobile-panels.js treats the launcher-less
// 'study' panel as relevant while window.StudyPanel reports a current (pinned)
// study, and closes it via StudyPanel.hideSoft() (a non-forgetting hide) instead
// of the generic setOpen(false) that fires the panel's onClose (which clears the
// loaded study + graph marker). The explicit × on the study sheet still fully
// closes it, which clears current → it unpins on the next refresh.
const assert = require('assert');
const path = require('path');

globalThis.document = {
  readyState: 'loading', body: null,
  addEventListener() {}, getElementById() { return null; },
  querySelector() { return null; }, querySelectorAll() { return []; },
};
globalThis.window = globalThis;
globalThis.location = { hash: '' };

const shown = { hidden: false, getClientRects() { return [{}]; } };

function mk(key, launcher, open) {
  const p = { key, label: key, icon: '<svg/>', launcher, calls: [],
    isOpen() { return open; },
    setOpen(v) { this.calls.push(v); open = v; },
    _hide() { open = false; } };   // hide the sheet without recording a setOpen call
  return p;
}
const chat = mk('chat', shown, false);
const study = mk('study', null, false);   // launcher-less, starts CLOSED
const all = [chat, study];
globalThis.VivPanelDock = { panels() { return all; } };

// StudyPanel reports the currently-loaded (pinned) study and offers a soft hide:
// hideSoft() hides the sheet but KEEPS `current` (the study stays pinned).
let currentStudy = '';
let hideSoftCalls = 0;
globalThis.StudyPanel = {
  current() { return currentStudy; },
  hideSoft() { hideSoftCalls += 1; study._hide(); /* keeps `current` */ },
};

require(path.join(__dirname, '../../vivarium_workbench/static/mobile-panels.js'));
const M = globalThis.VivMobilePanels;

// 1) No study loaded yet → a closed, launcher-less study is NOT relevant.
assert.deepStrictEqual(M._relevant(all).map((p) => p.key), ['chat'], 'no study → only chat');

// 2) A study is loaded (pinned). Even though its sheet is CLOSED, it stays in the
//    bar so the user can tap back into it.
currentStudy = 'my-study';
assert.deepStrictEqual(M._relevant(all).map((p) => p.key), ['chat', 'study'],
  'pinned study stays relevant while closed');

// 3) With the study sheet open, switching to another panel must HIDE it via
//    hideSoft() (which keeps the pin), never the forgetting setOpen(false).
study.setOpen(true);       // sheet is showing
study.calls.length = 0;
hideSoftCalls = 0;
M._openOnly('chat');
assert.strictEqual(hideSoftCalls, 1, 'study hidden via hideSoft (pin preserved)');
assert.deepStrictEqual(study.calls, [], 'study NOT closed via setOpen(false)');
assert.deepStrictEqual(chat.calls.slice(-1), [true], 'chat opened');

// 4) Explicit close clears the loaded study → it unpins (drops from the bar).
currentStudy = '';
assert.deepStrictEqual(M._relevant(all).map((p) => p.key), ['chat'],
  'closed + no current → study unpinned');

console.log('ok test_mobile_panels_study_pin');
