/* inline-edit.js — click-to-edit prose fields on the LIVE workbench.
 *
 * Any element tagged with data-edit-field becomes click-to-edit: click it, edit
 * the text, Save, and the value is written back into the workspace YAML
 * (study.yaml / investigation.yaml) on disk via POST /api/prose-edit — so it
 * shows up in `git diff` and you commit it yourself. No auto-commit.
 *
 * Tagging contract (added by the server-rendered templates / SPA renderers):
 *   data-edit-field="<yaml path>"       e.g. "question", "hypothesis",
 *                                        "findings[F-01].statement",
 *                                        "executive.what_is_this"
 *   data-edit-kind="study"|"investigation"
 *   data-edit-slug="<slug>"             (optional — else resolved from globals)
 *   data-edit-multiline                 (optional — present → textarea, tall)
 *   data-edit-label="<human label>"     (optional — shown in the editor header)
 *
 * LIVE ONLY: disabled in snapshot / published bundles (no backend to save to).
 */
(function () {
  "use strict";
  if (window.__vivaInlineEditLoaded) return;
  window.__vivaInlineEditLoaded = true;

  function isSnapshot() {
    try {
      if (document.body && document.body.classList.contains("snapshot")) return true;
      if (window.__DASH_CONFIG__ && window.__DASH_CONFIG__.mode === "snapshot") return true;
    } catch (e) {}
    return false;
  }
  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  // Set styles with !important. The toggle gets re-parented out of <head>'s reach
  // at runtime (the #ie-mode-toggle stylesheet rule silently stops applying), so
  // its position AND its pill look are set inline here to stay robust.
  function imp(el, styles) {
    for (var k in styles) { try { el.style.setProperty(k, styles[k], "important"); } catch (e) {} }
  }
  function studySlug() {
    return (window._study && (window._study.name || window._study.slug)) || window._studyName || "";
  }
  function investigationSlug() {
    var d = window._currentIsetData;
    return (d && (d.slug || d.name)) || window._currentIset || window._currentIsetSlug || "";
  }
  function slugFor(el, kind) {
    var s = el.getAttribute("data-edit-slug");
    if (s) return s;
    return kind === "investigation" ? investigationSlug() : studySlug();
  }

  function toast(msg, ok) {
    if (window.Toast && typeof window.Toast.show === "function") {
      window.Toast.show(msg, ok === false ? "error" : "success");
      return;
    }
    var t = document.createElement("div");
    t.className = "ie-toast" + (ok === false ? " err" : "");
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(function () { t.classList.add("in"); }, 10);
    setTimeout(function () { t.classList.remove("in"); setTimeout(function () { t.remove(); }, 300); }, 2800);
  }

  // ── decoration ────────────────────────────────────────────────────────────────
  function decorate(el) {
    if (!el || el.__ieDecorated) return;
    if (!el.getAttribute("data-edit-field")) return;
    el.__ieDecorated = true;
    el.classList.add("ie-editable");
    // An EMPTY editable field (no authored value yet) collapses to a zero-size box,
    // so in edit mode there is nothing to click to START adding content. Mark it
    // (measured BEFORE the ✎ is appended, which would add "✎" text) so the
    // stylesheet can give it a clickable "click to add" placeholder box. General:
    // applies to every editable surface (investigation brief, study page, …).
    if (!((el.textContent || "").trim())) el.classList.add("ie-empty");
    // A corner button needs a real box: an inline element's absolute child
    // anchors to its first line box (→ the ✎ lands mid-text on wrapped spans).
    // Promote truly-inline fields to inline-block so top:4px/right lands at the
    // text block's actual top-right. Block fields are untouched.
    try {
      if (getComputedStyle(el).display === "inline") el.style.display = "inline-block";
    } catch (e) {}
    var pencil = document.createElement("button");
    pencil.type = "button";
    pencil.className = "ie-pencil";
    pencil.title = "Edit " + (el.getAttribute("data-edit-label") || "this field");
    pencil.setAttribute("aria-label", pencil.title);
    pencil.textContent = "✎";
    el.appendChild(pencil);
  }
  function decorateAll(root) {
    var scope = root && root.querySelectorAll ? root : document;
    var nodes = scope.querySelectorAll("[data-edit-field]");
    for (var i = 0; i < nodes.length; i++) decorate(nodes[i]);
  }

  var activeEditor = null;

  function openEditor(el) {
    if (activeEditor) return; // one at a time
    var kind = el.getAttribute("data-edit-kind") || "study";
    var field = el.getAttribute("data-edit-field");
    var slug = slugFor(el, kind);
    var label = el.getAttribute("data-edit-label") || field;
    var multiline = el.hasAttribute("data-edit-multiline");
    if (!slug) { toast("Could not resolve which " + kind + " to save to", false); return; }

    // Edit the RAW yaml value (data-edit-value) when provided — several fields
    // render through transforms (markdown, whitespace-collapse, first-paragraph
    // only), so the displayed text is lossy. Fall back to the element's text.
    var original;
    if (el.hasAttribute("data-edit-value")) {
      original = el.getAttribute("data-edit-value") || "";
    } else {
      var clone = el.cloneNode(true);
      var p = clone.querySelector(".ie-pencil"); if (p) p.remove();
      original = (clone.textContent || "").replace(/\s+\n/g, "\n").trim();
    }

    var savedHTML = el.innerHTML; // restore on cancel
    el.classList.add("ie-editing");

    var wrap = document.createElement("div");
    wrap.className = "ie-editor";
    wrap.innerHTML =
      '<div class="ie-editor-h">Editing: ' + esc(label) + "</div>" +
      (multiline
        ? '<textarea class="ie-input" rows="6"></textarea>'
        : '<textarea class="ie-input" rows="2"></textarea>') +
      '<div class="ie-editor-foot">' +
      '<span class="ie-hint">⌘/Ctrl+Enter to save · Esc to cancel</span>' +
      '<span class="ie-spacer"></span>' +
      '<button type="button" class="ie-cancel">Cancel</button>' +
      '<button type="button" class="ie-save">Save</button>' +
      "</div>";
    el.innerHTML = "";
    el.appendChild(wrap);
    var ta = wrap.querySelector(".ie-input");
    ta.value = original;
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
    activeEditor = { el: el, savedHTML: savedHTML, field: field, kind: kind, slug: slug };

    function cancel() {
      el.innerHTML = savedHTML;
      el.classList.remove("ie-editing");
      activeEditor = null;
      // re-add pencil (innerHTML restore kept it; __ieDecorated stays true)
    }
    function doSave() {
      var value = ta.value;
      var saveBtn = wrap.querySelector(".ie-save");
      saveBtn.disabled = true; saveBtn.textContent = "Saving…";
      save(kind, slug, field, value).then(function (res) {
        if (res.ok && res.j && res.j.saved) {
          // show the new value as plain text + keep the raw value in sync + restore the pencil
          el.classList.remove("ie-editing");
          el.textContent = value;
          if (el.hasAttribute("data-edit-value")) el.setAttribute("data-edit-value", value);
          var pencil = document.createElement("button");
          pencil.type = "button"; pencil.className = "ie-pencil";
          pencil.title = "Edit " + esc(label); pencil.textContent = "✎";
          el.appendChild(pencil);
          activeEditor = null;
          toast("Saved to " + (res.j.file || "workspace") + " — commit when ready");
        } else {
          saveBtn.disabled = false; saveBtn.textContent = "Save";
          toast((res.j && res.j.error) || "Save failed", false);
        }
      }).catch(function (err) {
        saveBtn.disabled = false; saveBtn.textContent = "Save";
        toast("Save failed: " + err, false);
      });
    }
    wrap.querySelector(".ie-cancel").addEventListener("click", cancel);
    wrap.querySelector(".ie-save").addEventListener("click", doSave);
    ta.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { ev.preventDefault(); cancel(); }
      else if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") { ev.preventDefault(); doSave(); }
    });
  }

  // ── edit-mode capability: one toggle gates every field's ✎ ──────────────────
  // The ✎ pencils used to be always-on, cluttering every field. Now they live
  // behind an "Edit" toggle (a study capability that sits beside Feedback's
  // "Give feedback"): OFF by default → a clean read-only page; ON → every
  // [data-edit-field] shows its ✎ and the fields read as editable. The state is
  // a body class (ie-edit-on) the CSS keys off; it always starts OFF on load
  // (no persistence) so a study page never silently opens in edit mode.
  var EDIT_ON = false;
  function applyEditMode() {
    try { document.body.classList.toggle("ie-edit-on", EDIT_ON); } catch (e) {}
    var t = document.getElementById("ie-mode-toggle");
    if (t) {
      t.classList.toggle("on", EDIT_ON);
      t.innerHTML = EDIT_ON
        ? '✎ Editing <span class="ie-mode-hint" style="font-weight:400;opacity:.9;">— click any field</span>'
        : "✎ Edit fields";
      t.title = EDIT_ON
        ? "Edit mode on — click any field to change it; turn off to lock"
        : "Turn on edit mode to change study fields";
      // On/off look set inline (the stylesheet .on rule may not reach the pill):
      // white when off, filled blue when on — a clear, distinct control.
      imp(t, EDIT_ON
        ? { background: "#2d6cdf", border: "1px solid #2d6cdf", color: "#fff", "box-shadow": "0 4px 18px rgba(45,108,223,.45)" }
        : { background: "#fff", border: "1px solid #d6d9e0", color: "#111", "box-shadow": "0 2px 10px rgba(0,0,0,.14)" });
    }
    // Header Edit toggle(s) [data-ie-btn] (investigation + study headers). When one
    // exists the floating pill is retired (body.ie-has-header-btn, CSS). Idempotent
    // writes so the header's own re-render observer can't ping-pong off them.
    try {
      var hb = document.querySelectorAll("[data-ie-btn]");
      if (document.body.classList.contains("ie-has-header-btn") !== (hb.length > 0))
        document.body.classList.toggle("ie-has-header-btn", hb.length > 0);
      var want = EDIT_ON ? "✎ Editing" : "✎ Edit";
      var pressed = EDIT_ON ? "true" : "false";
      for (var i = 0; i < hb.length; i++) {
        if (hb[i].classList.contains("on") !== EDIT_ON) hb[i].classList.toggle("on", EDIT_ON);
        if (hb[i].getAttribute("aria-pressed") !== pressed) hb[i].setAttribute("aria-pressed", pressed);
        if (hb[i].innerHTML !== want) hb[i].innerHTML = want;
      }
    } catch (e) {}
  }
  function setEditMode(on) {
    EDIT_ON = !!on;
    applyEditMode();
    if (EDIT_ON) toast("Edit on — click any field to change it; saves to the workspace YAML");
  }
  function buildToggle() {
    if (document.getElementById("ie-mode-toggle")) return;
    // Only the study detail page carries the toggle — not stray iframes/other docs.
    if (!document.querySelector("main.study-page")) return;
    EDIT_ON = false; // always start OFF on load (no persistence) — a clean read-only page
    var b = document.createElement("button");
    b.id = "ie-mode-toggle";
    b.type = "button";
    b.addEventListener("click", function () { setEditMode(!EDIT_ON); });
    document.body.appendChild(b);
    // Float + full pill look set inline (robust against the runtime isolation that
    // drops the #ie-mode-toggle stylesheet rule) so it's a proper, distinct button.
    // Sits on the SAME bottom row as "Give feedback", immediately to its left
    // (feedback is right:19 + ~131px wide → clear it at right:160).
    imp(b, {
      position: "fixed", right: "160px", bottom: "19px", "z-index": "99999",
      padding: "10px 15px", "border-radius": "22px", cursor: "pointer",
      "font-family": "inherit", "font-size": "13px", "font-weight": "600",
      "line-height": "1", "white-space": "nowrap",
    });
    applyEditMode();
  }

  function save(kind, slug, field, value) {
    var url = "/api/prose-edit";
    try {
      // apiUrl only prefixes the base path for an absolute "/api/..." path; a
      // bare name is returned unchanged and would resolve relative to the page.
      if (window.DataSource && typeof window.DataSource.apiUrl === "function") url = window.DataSource.apiUrl("/api/prose-edit");
    } catch (e) {}
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: kind, slug: slug, field: field, value: value }),
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); });
  }

  function injectStyle() {
    if (document.getElementById("ie-style")) return;
    var css = [
      ".ie-editable{position:relative;}",
      // Corner ✎ button mirroring the feedback 💬 (.fb-corner), parked one slot
      // to its LEFT (right:30px vs 4px) so the two sit side-by-side when a field
      // is also a feedback region; reveals on hover of the field.
      ".ie-pencil{position:absolute;top:4px;right:30px;z-index:6;width:26px;height:26px;padding:0;border:none;border-radius:7px;",
      "  background:var(--card,#fff);box-shadow:0 1px 4px rgba(0,0,0,.18);color:#2d6cdf;cursor:pointer;font-size:13px;line-height:26px;text-align:center;",
      // Visible by default (issue #1618 a11y): the ✎ used to be opacity:0 until
      // hover, so a new user had no way to discover a field was editable. Keep
      // it subtle at rest and full-strength on hover/focus.
      "  opacity:.5;transform:none;transition:opacity .12s,transform .12s;}",
      ".ie-editable:hover>.ie-pencil,.ie-pencil:focus{opacity:.95;transform:none;}",
      ".ie-pencil:hover{opacity:1;box-shadow:0 2px 8px rgba(0,0,0,.28);}",
      ".ie-editing>.ie-pencil{display:none;}",
      // STUDY PAGE: no per-field ✎ at all — editing is driven by the Edit toggle,
      // and in edit mode the FIELD ITSELF is the click target (direct edit). The
      // pencil is only kept for other surfaces (e.g. the always-editable
      // investigation brief, which has no toggle) where it stays the trigger.
      "main.study-page .ie-pencil{display:none !important;}",
      // In edit mode every editable field reads as editable (dashed ring + text
      // cursor) and clicking anywhere in it opens the editor (see the handler).
      "body.ie-edit-on main.study-page .ie-editable{outline:1px dashed rgba(45,108,223,.35);outline-offset:3px;border-radius:5px;cursor:text;}",
      "body.ie-edit-on main.study-page .ie-editable:hover{outline-color:rgba(45,108,223,.75);background:rgba(45,108,223,.05);}",
      // INVESTIGATION BRIEF: same model as the study page — edit is gated behind the
      // header "✎ Edit" toggle (no always-on pencils), and in edit mode the field
      // itself is the direct click target.
      ".inv-brief .ie-pencil{display:none !important;}",
      "body.ie-edit-on .inv-brief .ie-editable{outline:1px dashed rgba(45,108,223,.35);outline-offset:3px;border-radius:5px;cursor:text;}",
      "body.ie-edit-on .inv-brief .ie-editable:hover{outline-color:rgba(45,108,223,.75);background:rgba(45,108,223,.05);}",
      // EMPTY editable field in edit mode: without a value it collapses to nothing,
      // so give it a real click target — a dashed box with a muted "Click to add
      // <label>" placeholder — on EVERY editable surface, so a never-filled field
      // (e.g. an investigation's background intro) can still be opened to add content.
      "body.ie-edit-on .ie-editable.ie-empty{display:block;min-height:1.5em;outline:1px dashed rgba(45,108,223,.35);outline-offset:3px;border-radius:5px;cursor:text;}",
      "body.ie-edit-on .ie-editable.ie-empty:hover{outline-color:rgba(45,108,223,.75);background:rgba(45,108,223,.05);}",
      "body.ie-edit-on .ie-editable.ie-empty::after{content:'Click to add ' attr(data-edit-label);color:#94a3b8;font-style:italic;pointer-events:none;}",
      // While the editor is open the textarea fills the box — drop the placeholder.
      "body.ie-edit-on .ie-editable.ie-empty.ie-editing::after{content:none;}",
      // When a header hosts the Edit toggle (investigation + study), retire the
      // floating pill — edit lives in the header now, like Feedback stays the pill.
      "body.ie-has-header-btn #ie-mode-toggle{display:none !important;}",
      // Active state for the header Edit button (filled blue, matching the pill).
      ".viva-ie-btn.on{background:#2d6cdf !important;border-color:#2d6cdf !important;color:#fff !important;}",
      // The capability toggle — mirrors #fb-review-toggle, stacked above it.
      "#ie-mode-toggle{position:fixed;right:160px;bottom:19px;z-index:99998;padding:10px 15px;border:1px solid var(--line,#d6d9e0);",
      "  border-radius:22px;background:var(--card,#fff);color:var(--ink,#111);box-shadow:0 2px 10px rgba(0,0,0,.12);cursor:pointer;",
      "  font-size:13px;font-weight:600;font-family:inherit;}",
      "#ie-mode-toggle.on{background:#2d6cdf;border-color:#2d6cdf;color:#fff;box-shadow:0 4px 18px rgba(45,108,223,.45);}",
      "#ie-mode-toggle .ie-mode-hint{font-weight:400;opacity:.9;font-size:12px;}",
      ".ie-editor{display:block;margin:2px 0;}",
      ".ie-editor-h{font-size:11px;color:var(--ink-2,#64748b);margin-bottom:4px;text-transform:uppercase;letter-spacing:.03em;}",
      ".ie-input{width:100%;box-sizing:border-box;border:1px solid #2d6cdf;border-radius:8px;padding:8px 10px;font:inherit;line-height:1.5;resize:vertical;",
      "  background:var(--bg,#fff);color:var(--ink,#111);}",
      ".ie-editor-foot{display:flex;align-items:center;gap:8px;margin-top:7px;}",
      ".ie-editor-foot .ie-spacer{flex:1;}",
      ".ie-hint{font-size:11px;color:var(--ink-2,#94a3b8);}",
      ".ie-editor-foot button{padding:6px 14px;border:1px solid var(--line,#ddd);border-radius:7px;background:var(--bg,#f2f2f4);cursor:pointer;font-size:12px;color:var(--ink,#111);}",
      ".ie-editor-foot .ie-save{background:#2d6cdf;border-color:#2d6cdf;color:#fff;font-weight:600;}",
      ".ie-editor-foot .ie-save:disabled{opacity:.6;cursor:default;}",
      ".ie-toast{position:fixed;left:50%;bottom:28px;transform:translateX(-50%) translateY(12px);z-index:100000;background:#1f9d55;color:#fff;",
      "  padding:9px 16px;border-radius:9px;font-size:13px;box-shadow:0 6px 20px rgba(0,0,0,.3);opacity:0;transition:opacity .25s,transform .25s;}",
      ".ie-toast.in{opacity:1;transform:translateX(-50%) translateY(0);}",
      ".ie-toast.err{background:#d23f3f;}",
      "@media print{.ie-pencil,#ie-mode-toggle{display:none !important;}}",
    ].join("\n");
    var st = document.createElement("style");
    st.id = "ie-style";
    st.textContent = css;
    (document.head || document.documentElement).appendChild(st);
  }

  var tmr = null;
  function schedule() { if (tmr) return; tmr = setTimeout(function () { tmr = null; decorateAll(); buildToggle(); }, 150); }

  function init() {
    if (isSnapshot()) return; // live only
    injectStyle();
    decorateAll();
    buildToggle();  // the study page may arrive later → schedule() retries it too
    var root = document.querySelector("main.study-page") || document.querySelector("#viv-content") || document.body;
    new MutationObserver(schedule).observe(root, { childList: true, subtree: true });
    // Drive the header "✎ Edit" toggle(s) from a real capture-phase listener here —
    // one handler, robust where a CSP / privacy extension strips inline onclick, and
    // stopPropagation keeps the click out of the direct-edit handler below.
    document.addEventListener("click", function (ev) {
      var hb = ev.target.closest && ev.target.closest("[data-ie-btn]");
      if (hb) { ev.preventDefault(); ev.stopPropagation(); setEditMode(!EDIT_ON); }
    }, true);
    document.addEventListener("click", function (ev) {
      // 1) An explicit ✎ click always opens the editor (brief + other surfaces).
      var pen = ev.target.closest(".ie-pencil");
      if (pen) {
        var pel = pen.closest(".ie-editable");
        if (pel && !pel.classList.contains("ie-editing")) { ev.preventDefault(); ev.stopPropagation(); openEditor(pel); }
        return;
      }
      // 2) In EDIT MODE the field itself is the target — click the text to edit it
      // directly (no pencil), on the study page AND the investigation brief. Off
      // edit mode the field text stays plain + selectable. Real controls inside a
      // field (links, the Q toggle, the open editor) are never hijacked.
      if (!document.body.classList.contains("ie-edit-on")) return;
      if (ev.target.closest("a,button,input,select,textarea,.ie-editor,[data-ie-btn]")) return;
      var el = ev.target.closest(".ie-editable");
      if (!el || el.classList.contains("ie-editing") ||
          !(el.closest("main.study-page") || el.closest(".inv-brief"))) return;
      ev.preventDefault();
      openEditor(el);
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
