// GitHub OAuth Device Flow client (todo #8 Phase B-bis).
//
// On load: GET /api/auth/github/status; render the header chip
// (#viv-gh-chip). Unauthenticated → "Sign in with GitHub". Authenticated →
// "@<login>" + small "(via gh)" hint when source==gh_cli, with a click handler
// to log out.
//
// Click while unauthenticated: POST /api/auth/github/start → modal with the
// user_code + verification URL → opens the URL in a new tab → polls
// /api/auth/github/poll until ok/expired/denied. On success: refresh the chip.

(function () {
  const chip = document.getElementById('viv-gh-chip');
  if (!chip) return;

  let modal = null;
  let pollTimer = null;
  let currentFlowId = null;

  // -----------------------------------------------------------------------
  // Status & chip rendering
  // -----------------------------------------------------------------------

  async function fetchStatus() {
    try {
      const resp = await fetch('/api/auth/github/status');
      return await resp.json();
    } catch (_e) {
      return { authenticated: false };
    }
  }

  function renderChip(status) {
    chip.dataset.state = status.authenticated ? 'in' : 'out';
    chip.innerHTML = '';
    if (status.authenticated) {
      const label = document.createElement('span');
      label.textContent = '@' + (status.login || '?');
      chip.appendChild(label);
      if (status.source === 'gh_cli') {
        const src = document.createElement('span');
        src.className = 'viv-gh-source';
        src.textContent = '(via gh)';
        chip.appendChild(src);
      }
      chip.title = 'Click to sign out';
      chip.onclick = doLogout;
    } else if (chip.dataset.ghOwner) {
      // No dashboard-managed token/OAuth, but the server resolved a gh-CLI
      // identity (`gh api user`). You ARE operating as this user — show it
      // rather than implying you're signed out. Click still opens the flow so
      // you can add a token for browser-based push.
      chip.dataset.state = 'in';
      chip.classList.remove('viv-rail-footer-no-github');
      const who = document.createElement('span');
      who.textContent = '@' + chip.dataset.ghOwner;
      chip.appendChild(who);
      const src = document.createElement('span');
      src.className = 'viv-gh-source';
      src.textContent = '(via gh)';
      chip.appendChild(src);
      chip.title = 'Signed in via the gh CLI — click to add a token for browser push';
      chip.onclick = startFlow;
    } else {
      chip.textContent = 'Sign in with GitHub';
      chip.title = 'Start GitHub OAuth Device Flow';
      chip.onclick = startFlow;
    }
    // Whatever the state, clicking the identity opens the sign-in panel — clear
    // and discoverable — rather than silently logging out (the old gh-CLI
    // behavior) or erroring on a device flow that isn't configured.
    chip.onclick = toggleSigninPanel;
    chip.title = 'Manage GitHub sign-in';
    updateSigninPanel(status);
  }

  // Sign-in panel (#viv-gh-signin): the two working ways to connect to GitHub —
  // browser OAuth (when an OAuth App client_id is set) and a personal access
  // token — each leading to a real GitHub page. Hidden until opened.
  function toggleSigninPanel(force) {
    const panel = document.getElementById('viv-gh-signin');
    if (!panel) return;
    const show = (force === true) || (force !== false && panel.hasAttribute('hidden'));
    if (show) panel.removeAttribute('hidden'); else panel.setAttribute('hidden', '');
  }

  function updateSigninPanel(status) {
    const lead = document.getElementById('viv-gh-signin-lead');
    const deviceRow = document.getElementById('viv-gh-act-device');
    const tokenRow = document.getElementById('viv-gh-act-token');
    const tokenDesc = tokenRow ? tokenRow.querySelector('.viv-act-desc') : null;
    const signoutRow = document.getElementById('viv-gh-act-signout');
    const manageBtn = document.getElementById('viv-gh-manage');
    const authed = !!status.authenticated;
    const viaGh = authed && status.source === 'gh_cli';
    const tokenAuthed = authed && status.source !== 'gh_cli';
    const deviceAvail = !!status.device_flow;  // OAuth App configured on server?

    // Capability-first, honest copy: when you can already push, say so and don't
    // ask for anything. The token/OAuth rows are only for when you genuinely
    // can't (a browser with no gh/git credentials).
    if (lead) {
      if (viaGh) {
        lead.textContent = 'You’re signed in as @' + (status.login || '?')
          + ' via the gh CLI — commit, push and publish work from this machine with no token needed.';
      } else if (authed) {
        lead.textContent = 'Signed in as @' + (status.login || '?')
          + ' with a token stored for this workbench — push and publish are ready.';
      } else {
        lead.textContent = 'On your own machine, commit & push already use your git or gh credentials — '
          + 'you usually don’t need to do anything here. The options below are for browser-based push '
          + 'when those credentials aren’t available.';
      }
    }
    // Hide "Sign in with GitHub" unless browser OAuth can actually work AND you
    // need it. A button that can only dead-end is worse than no button.
    if (deviceRow) { if (deviceAvail && !authed) deviceRow.removeAttribute('hidden'); else deviceRow.setAttribute('hidden', ''); }
    // Token: the universal fallback. Demote it to "different account" once you're
    // already connected, so it isn't presented as a step you must take.
    if (tokenRow) {
      if (authed && tokenDesc) {
        tokenDesc.innerHTML = 'Already connected. Paste a token only to act as a <em>different</em> GitHub account — '
          + '<a href="https://github.com/settings/tokens/new?scopes=repo&amp;description=vivarium-workbench" '
          + 'target="_blank" rel="noopener">create one on GitHub ↗</a>.';
      }
    }
    // Sign-out only applies to a dashboard-stored token; the gh CLI session is
    // managed outside the workbench and must not be "signed out" from here.
    if (signoutRow) { if (tokenAuthed) signoutRow.removeAttribute('hidden'); else signoutRow.setAttribute('hidden', ''); }
    if (manageBtn) manageBtn.textContent = authed ? 'Manage sign-in' : 'Connect';
  }

  async function refreshChip() {
    chip.dataset.state = 'loading';
    if (window.ProgressTrack) {
      window.ProgressTrack.loading(chip, 'Loading…');
      chip.firstElementChild.classList.add('viv-loading-compact');
    } else {
      chip.textContent = 'Loading…';
    }
    chip.onclick = null;
    const status = await fetchStatus();
    renderChip(status);
  }

  // -----------------------------------------------------------------------
  // Logout
  // -----------------------------------------------------------------------

  async function doLogout() {
    chip.dataset.state = 'loading';
    chip.textContent = 'Signing out…';
    chip.onclick = null;
    try {
      await fetch('/api/auth/github/logout', { method: 'POST' });
    } catch (_e) { /* best-effort */ }
    refreshChip();
  }

  // -----------------------------------------------------------------------
  // Device Flow modal
  // -----------------------------------------------------------------------

  function ensureModal() {
    if (modal) return;
    modal = document.createElement('div');
    modal.className = 'viv-gh-modal';
    modal.style.cssText = `
      display: none; position: fixed; inset: 0;
      background: rgba(0,0,0,0.45); z-index: 2000;
      align-items: center; justify-content: center;
    `;
    modal.innerHTML = `
      <div class="viv-gh-card" style="
        background: var(--panel, #fff); color: var(--text, #1a1a1a);
        border-radius: 8px; padding: 24px 28px;
        min-width: 380px; max-width: 520px;
        box-shadow: 0 8px 32px rgba(0,0,0,0.18);
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
      ">
        <h3 style="margin: 0 0 12px 0;">Sign in with GitHub</h3>
        <p class="viv-gh-instructions" style="margin: 0 0 16px 0; font-size: 14px; line-height: 1.5;">
          Enter this code on GitHub:
        </p>
        <div class="viv-gh-usercode" style="
          font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
          font-size: 28px; font-weight: 700; letter-spacing: 4px;
          text-align: center; padding: 14px;
          background: var(--page, #f7f7f8);
          border: 1px dashed var(--border, #d0d0d4);
          border-radius: 6px; cursor: pointer; user-select: all;
          margin-bottom: 16px;
        " title="Click to copy">······</div>
        <p style="margin: 0 0 16px 0; font-size: 13px;">
          <a class="viv-gh-link" href="#" target="_blank" rel="noopener" style="color: var(--accent, #2563eb); font-weight: 600;">
            Open github.com/login/device →
          </a>
        </p>
        <p class="viv-gh-poll-status" style="margin: 0 0 16px 0; font-size: 13px; color: var(--muted, #666);">
          Waiting for you to authorize…
        </p>
        <div style="display: flex; gap: 8px; justify-content: flex-end;">
          <button type="button" class="viv-gh-cancel" style="
            appearance: none; padding: 8px 16px; border-radius: 6px;
            border: 1px solid var(--border, #d0d0d4); background: var(--panel, #fff);
            color: var(--text, #1a1a1a); font-size: 14px; cursor: pointer;
          ">Cancel</button>
        </div>
      </div>
    `;
    document.body.appendChild(modal);
    modal.addEventListener('click', (e) => { if (e.target === modal) closeModal(); });
    modal.querySelector('.viv-gh-cancel').addEventListener('click', closeModal);
    modal.querySelector('.viv-gh-usercode').addEventListener('click', (e) => {
      const txt = e.currentTarget.textContent;
      navigator.clipboard?.writeText(txt).catch(() => { /* no-op */ });
    });
  }

  function openModal(payload) {
    ensureModal();
    modal.querySelector('.viv-gh-usercode').textContent = payload.user_code;
    const link = modal.querySelector('.viv-gh-link');
    const verifyUrl = payload.verification_uri_complete || payload.verification_uri;
    link.href = verifyUrl;
    link.textContent = 'Open ' + payload.verification_uri + ' →';
    modal.querySelector('.viv-gh-poll-status').textContent = 'Waiting for you to authorize…';
    modal.style.display = 'flex';
    // Open the verification URL in a new tab so the user doesn't have to
    // copy/paste. Browsers block popups outside trusted gestures — startFlow
    // *is* a trusted gesture (the chip click), but the await before this
    // breaks that chain in some browsers. We try anyway; the link in the
    // modal is the fallback.
    try { window.open(verifyUrl, '_blank', 'noopener'); } catch (_e) { /* ignored */ }
  }

  function closeModal() {
    if (modal) modal.style.display = 'none';
    if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
    currentFlowId = null;
  }

  // -----------------------------------------------------------------------
  // Flow start + polling
  // -----------------------------------------------------------------------

  async function startFlow() {
    let resp;
    try {
      resp = await fetch('/api/auth/github/start', { method: 'POST' });
    } catch (e) {
      window.alert('Network error: ' + e.message);
      return;
    }
    const body = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      // Device flow needs an OAuth App client_id on the server. When it's not
      // configured, don't dead-end with an alert — point to the token path,
      // which always works, and open its field.
      if (body.error === 'no_client_id') {
        const desc = document.getElementById('viv-gh-device-desc');
        if (desc) desc.textContent = 'Browser sign-in isn’t set up on this server — use a personal access token below instead.';
        const box = document.getElementById('viv-gh-token-box');
        if (box) box.style.display = 'block';
        const input = document.getElementById('viv-gh-token-input');
        if (input) input.focus();
        toggleSigninPanel(true);
        return;
      }
      const hint = body.hint ? ` — ${body.hint}` : '';
      const detail = body.detail ? ` (${body.detail})` : '';
      window.alert(`Could not start sign-in: ${body.error || resp.status}${detail}${hint}`);
      return;
    }
    currentFlowId = body.flow_id;
    openModal(body);
    schedulePoll(body.interval || 5);
  }

  function schedulePoll(intervalSeconds) {
    pollTimer = setTimeout(() => poll(intervalSeconds), Math.max(1, intervalSeconds) * 1000);
  }

  async function poll(prevInterval) {
    if (!currentFlowId) return;
    let resp;
    try {
      resp = await fetch('/api/auth/github/poll?flow_id=' + encodeURIComponent(currentFlowId));
    } catch (_e) {
      schedulePoll(prevInterval);
      return;
    }
    const body = await resp.json().catch(() => ({}));
    const setStatus = (msg) => {
      if (modal) modal.querySelector('.viv-gh-poll-status').textContent = msg;
    };
    if (body.status === 'ok') {
      setStatus('Signed in as @' + body.login + '. You can close this dialog.');
      currentFlowId = null;
      setTimeout(closeModal, 800);
      refreshChip();
      return;
    }
    if (body.status === 'pending') {
      schedulePoll(body.interval || prevInterval);
      return;
    }
    if (body.status === 'expired') {
      setStatus('Code expired. Close this dialog and try again.');
      currentFlowId = null;
      return;
    }
    if (body.status === 'denied') {
      setStatus('Access denied on GitHub. Close this dialog.');
      currentFlowId = null;
      return;
    }
    setStatus('Error: ' + (body.detail || resp.status));
    currentFlowId = null;
  }

  // -----------------------------------------------------------------------
  // Token paste fallback — the universal sign-in path (no gh session, no
  // device-flow OAuth App required). POST /api/auth/github/token.
  // -----------------------------------------------------------------------

  function wireTokenFallback() {
    const toggle = document.getElementById('viv-gh-token-toggle');
    const box = document.getElementById('viv-gh-token-box');
    const input = document.getElementById('viv-gh-token-input');
    const submit = document.getElementById('viv-gh-token-submit');
    const msg = document.getElementById('viv-gh-token-msg');
    if (!toggle || !box || !input || !submit) return;

    toggle.onclick = function (e) {
      e.preventDefault();
      box.style.display = (box.style.display === 'none') ? 'block' : 'none';
      if (box.style.display === 'block') input.focus();
    };

    async function doSubmit() {
      const token = (input.value || '').trim();
      if (!token) { if (msg) msg.textContent = 'Paste a token first.'; return; }
      submit.disabled = true;
      if (msg) { msg.style.color = '#666'; msg.textContent = 'Verifying…'; }
      let resp, body;
      try {
        resp = await fetch('/api/auth/github/token', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: token }),
        });
        body = await resp.json().catch(() => ({}));
      } catch (err) {
        if (msg) { msg.style.color = '#b91c1c'; msg.textContent = 'Network error.'; }
        submit.disabled = false;
        return;
      }
      submit.disabled = false;
      if (resp.ok && body.authenticated) {
        input.value = '';
        if (msg) { msg.style.color = '#15803d'; msg.textContent = 'Signed in as @' + body.login; }
        box.style.display = 'none';
        refreshChip();
        if (window._loadGithubOrgs) window._loadGithubOrgs();
      } else {
        if (msg) {
          msg.style.color = '#b91c1c';
          msg.textContent = (body.hint || body.detail || body.error || ('HTTP ' + resp.status));
        }
      }
    }

    submit.onclick = doSubmit;
    input.onkeydown = function (e) { if (e.key === 'Enter') { e.preventDefault(); doSubmit(); } };
  }

  // -----------------------------------------------------------------------
  // Boot
  // -----------------------------------------------------------------------

  // Discoverable controls: "Manage sign-in" (and the identity chip) open the
  // panel; the device button starts OAuth; the sign-out button forgets a token.
  const manageBtn = document.getElementById('viv-gh-manage');
  if (manageBtn) manageBtn.onclick = function () { toggleSigninPanel(); };
  const deviceBtn = document.getElementById('viv-gh-device-btn');
  if (deviceBtn) deviceBtn.onclick = startFlow;
  const signoutBtn = document.getElementById('viv-gh-signout-btn');
  if (signoutBtn) signoutBtn.onclick = doLogout;

  refreshChip();
  wireTokenFallback();
})();
