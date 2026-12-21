// static/cloud-run-progress.js — what a study page shows while a Cloud (compose-api) run is going, and when it is done.
//
// The page polls GET /api/remote-run-chain-progress for the run (study-detail.js); for a compose-api run the answer is
// {phase, terminal, detail: {stage, elapsed_s, generation, generations_done, generations_total, current_fill}} built by
// lib/remote_run_compose.py from the run's own events. This file turns that answer into what is drawn:
//   model(body)   -> the bar (finished generations solid, the running one pulsing and, once an earlier generation gives
//                    a length to measure against, filled by estimate), a one-line label, the Runs-table chip, and
//                    whether the run is over (finished: results still to land; failed);
//   segmentsHtml / patchRow  -> the DOM the page puts those in.
// Honest by construction: the generation counts and elapsed time are facts from the events; a fill is only drawn when
// it can be estimated and is worded "about"; the bar is never full before compose-api says the run is done.
// No blocking dialogs, nothing here talks to the server.
(function (root) {
  'use strict';

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // 872 -> "14:32"; 3725 -> "1:02:05"; null/negative -> "".
  function fmtElapsed(s) {
    if (typeof s !== 'number' || !isFinite(s) || s < 0) return '';
    var t = Math.floor(s), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = t % 60;
    var two = function (n) { return (n < 10 ? '0' : '') + n; };
    return h ? h + ':' + two(m) + ':' + two(sec) : m + ':' + two(sec);
  }

  function pct(x) { return Math.round(Math.max(0, Math.min(1, x)) * 100); }

  // The answer of /api/remote-run-chain-progress for a compose-api run -> what to draw.
  //   kind: 'text' (a line only) | 'bar' (segments) | 'indeterminate' (a pulsing track)
  //   donePct / liveLeftPct / liveWidthPct: the segmented track, in percent of its width
  //   liveIndeterminate: the running segment pulses unfilled (no earlier generation to estimate from)
  //   label: the line under the bar; chip: {status, text} for the Runs-table row; finished / failed: the run is over
  function model(body) {
    var b = body || {};
    var d = (b.detail && typeof b.detail === 'object') ? b.detail : null;
    var phase = String(b.phase || '');
    var out = { kind: 'text', donePct: 0, liveLeftPct: 0, liveWidthPct: 0, liveIndeterminate: false,
                failPct: 0, label: '', chip: { status: 'running', text: '' }, finished: false, failed: false, terminal: !!b.terminal,
                steps: [], statusText: '', elapsedS: null, updates: null, waiting: false };
    var elapsed = d ? fmtElapsed(d.elapsed_s) : '';
    var gen = d && d.generation > 0 ? d.generation : null;
    var done = d && d.generations_done > 0 ? d.generations_done : 0;
    var total = d && d.generations_total > 0 ? d.generations_total : null;
    var settled = !d || d.settled !== false;   // false: the events have not caught up with the finished status yet
    out.updates = d && d.updates > 0 ? d.updates : null;
    var saving = !!(total && done >= total && gen === done);
    var running = phase === 'running' && !!d && d.stage === 'running';
    out.steps = stepsFor(phase, total, gen, done, saving, settled, d ? d.stage : null);

    if (phase === 'done') {
      out.finished = true;
      out.chip = { status: 'completed', text: 'finished — land results' };
      out.label = 'Finished' + (elapsed && settled ? ' in ' + elapsed : '') +
                  (done && settled ? ' · ' + done + ' generation' + (done === 1 ? '' : 's') : '') +
                  ' — the results are still on the cluster';
      if (done || total) { out.kind = 'bar'; out.donePct = 100; }
      return out;
    }
    if (phase === 'failed') {
      out.failed = true;
      out.chip = { status: 'failed', text: 'failed' };
      out.label = 'Failed' + (elapsed && settled ? ' after ' + elapsed : '') + (b.error ? ' — ' + b.error : '');
      if (total && done && settled) {
        out.kind = 'bar';
        out.donePct = pct(done / total);
        out.liveLeftPct = out.donePct;
        out.failPct = Math.max(0, Math.min(100 - out.donePct, 100 / total));
      }
      return out;
    }
    out.waiting = !!(phase === 'queued' || (d && (d.stage === 'queued' || d.stage === 'starting')));
    if (phase === 'queued' || (d && d.stage === 'queued')) {
      out.chip = { status: 'queued', text: 'queued' };
      out.label = 'Queued: compose-api has not started the job yet';
      return out;
    }
    if (!d) {
      out.label = 'Running';
      out.chip = { status: 'running', text: 'running' };
      return out;
    }
    if (d.stage === 'starting') {
      out.label = 'Starting: the job has been accepted';
      out.chip = { status: 'running', text: 'starting' };
      out.kind = 'indeterminate';
      return out;
    }
    // running
    var bits = [];
    if (gen) {
      bits.push('generation ' + gen + (total ? ' of ' + total : ''));
      if (d.current_fill != null) bits.push('about ' + pct(d.current_fill) + '% of it');
    }
    if (elapsed) bits.push('elapsed ' + elapsed);
    out.label = bits.length ? bits.join(' · ') : 'Running';
    out.statusText = bits.filter(function (x) { return x.indexOf('elapsed') !== 0; }).join(' · ') || 'running';
    if (running && d.elapsed_s != null && d.elapsed_s >= 0) out.elapsedS = d.elapsed_s;
    out.chip = { status: 'running', text: gen ? 'running · gen ' + gen + (total ? '/' + total : '') : 'running' };
    if (total && done >= total && gen === done) {   // none still open
      // every generation has ended but compose-api has not said the run is over (it is saving the results): the bar
      // stops short of full and keeps pulsing until the status says done
      out.kind = 'bar';
      out.donePct = 98;
      out.liveLeftPct = 98;
      out.liveWidthPct = 2;
      out.liveIndeterminate = true;
      out.label = 'all ' + total + ' generation' + (total === 1 ? '' : 's') + ' finished · saving the results' +
                  (elapsed ? ' · elapsed ' + elapsed : '');
      out.statusText = 'all ' + total + ' generation' + (total === 1 ? '' : 's') + ' finished · saving the results';
      out.chip = { status: 'running', text: 'running · saving results' };
      return out;
    }
    if (gen && total) {
      out.kind = 'bar';
      out.donePct = pct(Math.min(done, total) / total);
      out.liveLeftPct = out.donePct;
      out.liveWidthPct = Math.max(0, Math.min(100 - out.donePct, (100 / total) * (d.current_fill != null ? d.current_fill : 1)));
      out.liveIndeterminate = d.current_fill == null;
      if (gen > total) out.label = 'generation ' + gen + ' (more than the ' + total + ' declared)' + (elapsed ? ' · elapsed ' + elapsed : '');
    } else {
      out.kind = 'indeterminate';
    }
    return out;
  }

  // The segmented track's three layers from a model (the DOM study-detail.js builds once: .chain-progress-seg-*).
  // The run as labelled steps, each a measured fact: one per generation (collapsed to a count past 8), then saving the
  // results, then finished. state: done | current | todo | failed. `settled` false: the counts may lag the status.
  function stepsFor(phase, total, gen, done, saving, settled, stage) {
    var over = phase === 'done', failed = phase === 'failed';
    var notStarted = !over && !failed && stage !== 'running';          // queued, or accepted and not yet started
    var steps = [];
    // index of the open step (none once saving, finished, or before the job has started)
    var at = over || saving || notStarted ? -1 : failed ? Math.min(done, total || done) : (gen ? gen - 1 : 0);
    if (total && total <= 8) {
      for (var i = 0; i < total; i++) {
        var st = over || i < done || saving ? 'done' : i === at ? (failed ? 'failed' : 'current') : 'todo';
        steps.push({ text: 'Generation ' + (i + 1), state: st });
      }
    } else {
      var n = Math.min(done, total || done);
      var text = total ? 'Generations ' + n + ' of ' + total : (gen ? 'Generation ' + gen : 'Run');
      steps.push({ text: text, state: over || saving ? 'done' : notStarted ? 'todo' : failed ? 'failed' : 'current' });
    }
    steps.push({ text: 'Saving results', state: over ? 'done' : failed ? 'todo' : saving ? 'current' : 'todo' });
    steps.push({ text: 'Finished', state: over ? 'current-done' : 'todo' });
    if (failed) steps[steps.length - 1] = { text: 'Failed', state: 'failed' };
    return steps;
  }

  // Keep a node's text at (base + seconds since now) as an elapsed time, once a second. `env` gives the clock and the
  // timers (a test passes fakes). Returns a function that stops it. A caller stops it when the run is over or the
  // polls stop answering, so the time never ticks on for a run nobody is hearing about.
  function tickElapsed(node, base, env) {
    env = env || {};
    var now = env.now || Date.now, set = env.setInterval || setInterval, clear = env.clearInterval || clearInterval;
    var at = now(), id = null;
    var paint = function () { node.textContent = fmtElapsed(base + (now() - at) / 1000); };
    paint();
    id = set(paint, 1000);
    return function () { if (id !== null) { clear(id); id = null; } };
  }

  function segmentStyles(m) {
    return {
      done: { left: '0%', width: m.donePct + '%' },
      fail: { left: m.liveLeftPct + '%', width: m.failPct + '%' },
      live: { left: m.liveLeftPct + '%', width: (m.kind === 'indeterminate' ? 100 : m.liveWidthPct) + '%',
              pulse: m.kind === 'indeterminate' || m.liveIndeterminate || (!m.finished && !m.failed && m.kind === 'bar') },
    };
  }

  // The chip HTML for a Runs-table row, in the table's own colours (SimTable.statusMeta) with this text.
  function chipHtml(m, statusMeta) {
    var meta = statusMeta ? statusMeta(m.chip.status) : { bg: '#e5e7eb', fg: '#374151' };
    return '<span style="background:' + esc(meta.bg) + ';color:' + esc(meta.fg) +
      ';padding:2px 8px;border-radius:10px;font-size:12px;white-space:nowrap;">' + esc(m.chip.text) + '</span>';
  }

  // Put the model's chip into the placeholder row of run `runId` (`remote-pending-<runId>`), if the table shows it.
  // `doc` is the document (a stub in tests). Returns whether a row was patched.
  function patchRow(doc, runId, m, statusMeta) {
    if (!doc || !runId) return false;
    var tr = doc.querySelector('tr[data-run-id="remote-pending-' + String(runId).replace(/["\\]/g, '') + '"]');
    var host = tr && tr.querySelector('.run-status-live');
    if (!host) return false;
    host.innerHTML = chipHtml(m, statusMeta);
    return true;
  }

  // The run ids of the table's still-pending compose-api placeholder rows (`remote-pending-compose-<n>` -> `compose-<n>`).
  function pendingRunIds(rows) {
    var out = [];
    (rows || []).forEach(function (r) {
      var id = r && r.run_id;
      if (typeof id === 'string' && /^remote-pending-compose-\d+$/.test(id)) out.push(id.slice('remote-pending-'.length));
    });
    return out;
  }

  // A landing's progress (POST /api/remote-run-land answers 202 {files, files_done, bytes, bytes_done}) -> {pct, text}.
  function landing(p) {
    var q = p || {};
    var frac = q.bytes > 0 ? q.bytes_done / q.bytes : (q.files > 0 ? q.files_done / q.files : 0);
    var gb = function (n) { return ((n || 0) / 1e9).toFixed(1); };
    return { pct: pct(frac),
             text: 'landing ' + gb(q.bytes_done) + ' of ' + gb(q.bytes) + ' GB · ' + (q.files_done || 0) + ' of ' + (q.files || 0) + ' files' };
  }

  var api = { fmtElapsed: fmtElapsed, model: model, stepsFor: stepsFor, tickElapsed: tickElapsed, segmentStyles: segmentStyles, chipHtml: chipHtml, patchRow: patchRow,
              pendingRunIds: pendingRunIds, landing: landing };
  root.CloudRunProgress = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
