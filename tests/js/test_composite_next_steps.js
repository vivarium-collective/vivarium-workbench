// tests/js/test_composite_next_steps.js — run with: node tests/js/test_composite_next_steps.js
//
// When the readiness check refuses a Cloud Run because no ready version records the checkout's commit (`not-built`,
// remote_run_compose._recorded_version), every composite card shows what to do next: each step's text, and its command
// in the card's copyable command chip. Any other answer hides the panel. The real functions are lifted out of the IIFE
// (like test_composite_run_target.js) and run over a fake document.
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

assert.ok(/class="pcard-next-steps" data-role="next-steps"/.test(SRC), 'the card has the panel the steps fill');

const panels = [{ innerHTML: 'stale', style: { display: 'block' } }, { innerHTML: '', style: { display: 'none' } }];
const doc = { querySelectorAll: (sel) => (/pcard-next-steps/.test(sel) ? panels : []) };
// eslint-disable-next-line no-new-func
const apply = new Function('window', 'document',
  ['_esc', '_runCmdChip', '_nextStepsHtml', '_applyNextSteps'].map(extract).join('\n') +
  '\nreturn _applyNextSteps;')({}, doc);

const checkout = "git -C '/tmp/my ws' checkout 5cd5cd9946d099e65dcfa0a5747b75589368b41f";
const create = "compose-api environments create mash-66ce760a00 --note 'vivarium-tyssue at abc1234'";
const notBuilt = { target: 'deployment', ok: false, reason: 'not-built', environment: 'mash-66ce760a00',
  head: 'abc1234def', next_steps: [
    { text: 'Run version 2 (built from 5cd5cd9): check out its commit, then run again:', command: checkout },
    { text: 'Or run this commit <here>:', command: create }] };

apply(notBuilt);
panels.forEach((p) => {
  assert.strictEqual(p.style.display, 'block', 'every card shows the steps');
  assert.ok(p.innerHTML.indexOf('no ready version of mash-66ce760a00') !== -1, 'it names the environment');
  assert.ok(p.innerHTML.indexOf('(abc1234)') !== -1, "and the checkout's short commit");
  assert.ok(p.innerHTML.indexOf('Or run this commit &lt;here&gt;:') !== -1, 'step text is escaped, not markup');
  const cmds = [...p.innerHTML.matchAll(/data-cmd="([^"]*)"/g)].map((m) => m[1]);
  // the attribute is double-quoted, so the commands' single quotes stand as they are: what the copy button copies
  assert.deepStrictEqual(cmds, [checkout, create], 'each command is in a copy chip, in order');
});

for (const other of [null, { target: 'deployment', ok: true, reason: 'environment' },
  { target: 'deployment', ok: false, reason: 'unknown-environment' },
  { target: 'local', reason: 'not-built', next_steps: [] }]) {
  apply(other);
  panels.forEach((p) => {
    assert.strictEqual(p.style.display, 'none', 'hidden for ' + JSON.stringify(other));
    assert.strictEqual(p.innerHTML, '');
  });
}

console.log('test_composite_next_steps.js: all assertions passed');
