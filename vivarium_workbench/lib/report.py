"""Render reports/index.html for the workspace dashboard.

v0.3.0: workspace IS the model. Single dashboard only — no per-model deep dives.
v0.4.1: imports moved to Registry tab; _pending_entries() removed (dead code).

Public API:
  render_workspace_report(ws_root=None, *, today=None) -> Path
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import warnings
from datetime import date
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

from viva_core._root import workspace_root
from viva_core.workspace_paths import WorkspacePaths

from vivarium_workbench.lib import perspective_views as _perspective_views


def _ws_root() -> Path:
    return workspace_root()


# _next_step_hint() removed in v0.4.4. Each tab's page-lead + the workstream
# strip + Build Model's per-phase action buttons carry the "what next" signal
# contextually; a separate top-of-page banner duplicated the information and
# accumulated stale wording.


def _env(template_dir: Path) -> Environment:
    return Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html"]),
        keep_trailing_newline=True,
    )


def _copy_assets(target_dir: Path) -> None:
    """Copy bundled static assets (css, js, images) into ``reports/assets/``.

    After extraction from pbg-template, asset sources live inside the
    installed ``vivarium_workbench`` package — not under the workspace's
    ``scripts/`` tree. We copy the flat top-level files in
    ``vivarium_workbench/static/`` plus a small allowlist of nested asset dirs
    (currently ``vendor/`` — the vendored KaTeX the offline report needs). The
    heavy nested ``bigraph-loom/`` viewer is still skipped (the server streams
    it directly).
    """
    import vivarium_workbench as _pkg
    static_dir = Path(_pkg.__file__).parent / "static"
    # Nested static subdirs that must ship in the published bundle (recursively).
    _VENDORED_SUBDIRS = {"vendor"}
    target_dir.mkdir(parents=True, exist_ok=True)
    if static_dir.is_dir():
        for path in static_dir.iterdir():
            if path.name.startswith("."):
                continue  # dotfiles
            if path.is_dir():
                if path.name in _VENDORED_SUBDIRS:
                    shutil.copytree(path, target_dir / path.name, dirs_exist_ok=True)
                continue  # other nested dirs (e.g. bigraph-loom/) are streamed live
            shutil.copy2(path, target_dir / path.name)


def _resolve_branding(
    ws: dict, ws_root: Path, assets_dir: Path
) -> tuple[str | None, str | None]:
    """Resolve per-workspace dashboard branding from ``workspace.yaml``.

    Reads the optional ``dashboard:`` block::

        dashboard:
          name: "sms-ecoli dashboard"
          logo: assets/sms-ecoli-logo.png   # workspace-relative

    Returns ``(dashboard_name, dashboard_logo_src)`` for the template context:
      * ``dashboard_name`` — brand/title text, or ``None`` (template falls back
        to the default "Vivarium / dashboard").
      * ``dashboard_logo_src`` — the ``assets/``-relative ``src`` to use in the
        rail ``<img>``, or ``None`` (template falls back to the bundled
        ``assets/vivarium-logo.png``). When ``dashboard.logo`` points at an
        existing file, it is copied into ``reports/assets/`` (preserving its
        suffix as ``workspace-logo.<ext>``) so the served page can load it.

    Never raises — any failure degrades to the default branding.
    """
    dash = ws.get("dashboard") if isinstance(ws, dict) else None
    if not isinstance(dash, dict):
        return None, None

    name = dash.get("name")
    dashboard_name = str(name).strip() or None if name else None

    dashboard_logo_src: str | None = None
    logo_rel = dash.get("logo")
    if logo_rel:
        try:
            src = (ws_root / str(logo_rel)).resolve()
            if src.is_file():
                suffix = src.suffix or ".png"
                dest_name = f"workspace-logo{suffix}"
                assets_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, assets_dir / dest_name)
                dashboard_logo_src = f"assets/{dest_name}"
            else:
                warnings.warn(
                    f"dashboard.logo not found: {src} — using default logo",
                    stacklevel=2,
                )
        except OSError as e:
            warnings.warn(f"dashboard.logo copy failed: {e}", stacklevel=2)

    return dashboard_name, dashboard_logo_src


def _report_core_via_worker(ws_root: Path, package_path: str | None) -> dict:
    """Registry snapshot (process/type names) + the workspace document for the
    report render, via the env worker (no in-process workspace import). Soft-
    degrade: an unavailable worker yields an empty registry + document."""
    from vivarium_workbench.lib.env_worker_client import EnvWorkerUnavailable
    from vivarium_workbench.lib.env_worker_pool import get_pool
    try:
        r = get_pool().call(ws_root, "report_core_snapshot", {"package_path": package_path})
        if not isinstance(r, dict):
            raise EnvWorkerUnavailable("bad response")
        return {"registry": r.get("registry") or {"processes": [], "types": []},
                "registry_warning": r.get("registry_warning"),
                "document": r.get("document") or {}}
    except EnvWorkerUnavailable:
        return {"registry": {"processes": [], "types": []},
                "registry_warning": None, "document": {}}


def _count_bib_entries(ws_root: Path) -> int:
    """Count @-entries in references/papers.bib."""
    bib_file = WorkspacePaths.load(ws_root).references / "papers.bib"
    if not bib_file.exists():
        return 0
    try:
        text = bib_file.read_text(encoding="utf-8")
        return sum(1 for line in text.splitlines() if line.strip().startswith("@"))
    except Exception:
        return 0


def _parse_bib_entries(ws_root: Path) -> list[dict]:
    """Parse references/papers.bib into a flat list of {key, type, fields}.

    Deliberately a minimal parser — doesn't handle every BibTeX nicety, just
    enough to render entries in the dashboard. Supports @article{key, k=v,...}
    with quoted "..." or brace {...} values. Comments (% ...) at line start
    are skipped.

    Returns one dict per entry:
        {
          key:      "Schmidt2016NatBiotechnol",
          type:     "article",
          title:    "...",
          author:   "...",        # raw text from the file
          journal:  "...",
          year:     "2016",
          volume:   "34",
          number:   "1",
          pages:    "104--110",
          doi:      "10.1038/nbt.3418",
          url:      "https://www.nature.com/articles/nbt.3418",
          note:     "...",
          has_notes_md: bool,     # whether references/notes/<key>.md exists
        }
    """
    references_dir = WorkspacePaths.load(ws_root).references
    bib_file = references_dir / "papers.bib"
    if not bib_file.exists():
        return []
    text = bib_file.read_text(encoding="utf-8")

    import re

    # Strip line-comments (lines beginning with %).
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("%"))

    entries: list[dict] = []
    # Match each @<type>{<key>, ... }. Brace-balanced extraction: starting at
    # the opening { after the type, scan forward counting braces.
    i = 0
    n = len(text)
    while i < n:
        m = re.search(r"@(\w+)\s*\{", text[i:])
        if not m:
            break
        etype = m.group(1).lower()
        entry_start = i + m.start()  # position of the leading '@'
        start = i + m.end()
        depth = 1
        j = start
        while j < n and depth > 0:
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            j += 1
        body = text[start : j - 1] if depth == 0 else text[start:n]
        entry_src = text[entry_start:j].strip()  # full '@type{...}' source text
        i = j

        # Split into key, then key=value pairs.
        first_comma = body.find(",")
        if first_comma < 0:
            continue
        key = body[:first_comma].strip()
        rest = body[first_comma + 1:]

        fields: dict[str, str] = {}
        # Split fields by top-level commas, respecting brace/quote nesting.
        buf = []
        depth = 0
        in_q = False
        for ch in rest:
            if ch == "{" and not in_q:
                depth += 1
                buf.append(ch)
            elif ch == "}" and not in_q:
                depth -= 1
                buf.append(ch)
            elif ch == '"' and depth == 0:
                # Only a top-level '"' delimits a value; a '"' inside {…} is literal
                # (e.g. the LaTeX umlaut \"o), so it must not toggle the quote state —
                # otherwise every field after an author like E{\"o}rs bleeds together.
                in_q = not in_q
                buf.append(ch)
            elif ch == "," and depth == 0 and not in_q:
                _absorb_kv("".join(buf), fields)
                buf = []
            else:
                buf.append(ch)
        if buf:
            _absorb_kv("".join(buf), fields)

        # Check for an accompanying reading-notes markdown file.
        notes_md = references_dir / "notes" / f"{key}.md"

        entry = {
            "key": key,
            "type": etype,
            "title": fields.get("title", ""),
            "author": fields.get("author", ""),
            "journal": fields.get("journal", ""),
            "year": fields.get("year", ""),
            "volume": fields.get("volume", ""),
            "number": fields.get("number", ""),
            "pages": fields.get("pages", ""),
            "doi": fields.get("doi", ""),
            "url": fields.get("url", ""),
            "note": fields.get("note", ""),
            "bibtex": entry_src,
            "has_notes_md": notes_md.is_file(),
            "notes_md_path": str(notes_md.relative_to(ws_root)) if notes_md.is_file() else "",
        }
        entries.append(entry)
    return entries


# Common BibTeX accent commands → the combining diacritic they apply to the next
# letter, plus the standalone special letters. Lets the references view show
# "Wołos" / "Szathmáry" / "Dörr" instead of raw LaTeX ("Wo\los", "Szathm\'ary").
_LATEX_ACCENTS = {
    '"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302", "~": "\u0303",
    "=": "\u0304", ".": "\u0307", "u": "\u0306", "v": "\u030c", "c": "\u0327",
    "H": "\u030b", "k": "\u0328", "r": "\u030a", "b": "\u0331", "d": "\u0323",
}
_LATEX_SPECIAL = {
    r"\l": "ł", r"\L": "Ł", r"\o": "ø", r"\O": "Ø", r"\ss": "ß", r"\aa": "å",
    r"\AA": "Å", r"\ae": "æ", r"\AE": "Æ", r"\oe": "œ", r"\OE": "Œ", r"\i": "ı", r"\j": "ȷ",
}


def _delatex(s: str) -> str:
    """Convert common BibTeX/LaTeX accent escapes to Unicode for display.

    Handles ``\\"o`` → ö, ``\\'a`` → á, ``\\.Z`` → Ż, ``\\k{a}`` / ``\\k a`` → ą,
    ``\\l`` → ł, ``\\ss`` → ß, etc. A no-op when there is no backslash; recognised
    patterns only, so plain text and URLs pass through unchanged."""
    import re
    import unicodedata
    if not s or "\\" not in s:
        return s

    def _acc(m: "re.Match") -> str:
        return unicodedata.normalize("NFC", m.group(2) + _LATEX_ACCENTS[m.group(1)])

    s = re.sub(r"\\([\"'`^~=.uvcHkrbd])\s*\{?([A-Za-z])\}?", _acc, s)
    for cmd in sorted(_LATEX_SPECIAL, key=len, reverse=True):
        s = s.replace(cmd + "{}", _LATEX_SPECIAL[cmd]).replace(cmd, _LATEX_SPECIAL[cmd])
    return s


def _absorb_kv(chunk: str, fields: dict) -> None:
    """Internal: parse a single 'key = {value}' chunk into the fields dict."""
    if "=" not in chunk:
        return
    k, v = chunk.split("=", 1)
    k = k.strip().lower()
    v = v.strip()
    # Strip outer braces or quotes.
    if v.startswith("{") and v.endswith("}"):
        v = v[1:-1]
    elif v.startswith('"') and v.endswith('"'):
        v = v[1:-1]
    # Convert LaTeX accents to Unicode, then collapse internal braces + whitespace.
    import re
    v = _delatex(v)
    v = re.sub(r"\s+", " ", v.replace("{", "").replace("}", "")).strip()
    if k and v:
        fields[k] = v


_SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")


def _human_size(n: int) -> str:
    """Render a byte count as e.g. '314 KB' or '1.2 MB'."""
    size = float(n)
    for unit in _SIZE_UNITS:
        if size < 1024.0 or unit == _SIZE_UNITS[-1]:
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}" if size < 10 else f"{int(size)} {unit}"
        size /= 1024.0
    return f"{int(size)} TB"


def _enrich_with_file_info(entries: list[dict], ws_root: Path) -> list[dict]:
    """For each entry with a 'path' field, attach file_exists / size_bytes / size_human / sha256_valid.

    Used to render datasets, expert_docs, references_pdfs with file-presence indicators
    instead of plain links the user has to click to verify.
    """
    out = []
    for raw in entries:
        if not isinstance(raw, dict):
            out.append(raw)
            continue
        e = dict(raw)  # don't mutate the original
        path = e.get("path")
        if not path:
            e["file_exists"] = None
            e["size_human"] = None
            e["sha256_valid"] = None
            out.append(e)
            continue
        abs_path = (ws_root / path) if not Path(path).is_absolute() else Path(path)
        if not abs_path.exists():
            e["file_exists"] = False
            e["size_human"] = None
            e["sha256_valid"] = None
            out.append(e)
            continue
        try:
            size = abs_path.stat().st_size
            e["file_exists"] = True
            e["size_bytes"] = size
            e["size_human"] = _human_size(size)
        except OSError:
            e["file_exists"] = None
            e["size_human"] = None
        # sha256 check is optional — only validate if metadata declares one.
        declared = e.get("sha256")
        if declared and e.get("file_exists"):
            try:
                import hashlib as _hashlib
                h = _hashlib.sha256()
                with abs_path.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                e["sha256_valid"] = h.hexdigest() == declared
            except OSError:
                e["sha256_valid"] = None
        else:
            e["sha256_valid"] = None
        out.append(e)
    return out


def _detect_github_repo(ws_root: Path) -> str | None:
    """Parse `git remote get-url origin` and return 'owner/repo' if GitHub, else None."""
    try:
        r = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=ws_root, capture_output=True, text=True, check=True,
        )
        url = r.stdout.strip()
        # SSH: git@github.com:owner/repo.git
        import re
        m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
        if m:
            return m.group(1)
    except Exception:
        pass
    return None


def _base_path_shim(base_path: str) -> str:
    """The runtime ``<script>`` that prefixes root-absolute app URLs with *base_path*.

    Patches ``fetch`` / ``EventSource`` / ``XMLHttpRequest`` so raw requests the
    SPA (or a third-party bundle) builds as ``/api/…`` resolve under the prefix.
    Idempotent: a URL already starting with the prefix is left alone.
    """
    bpj = json.dumps(base_path)
    prefixes = json.dumps(["/api/", "/bigraph-loom/", "/loom-explore", "/studies/", "/health", "/assets/", "/reports/"])
    return (
        "<script>(function(){var BP=" + bpj + ";window.__BASE_PATH__=BP;if(!BP)return;"
        "var P=" + prefixes + ";"
        "function fix(u){if(typeof u!=='string')return u;"
        "if(u.charAt(0)!=='/'||u.charAt(1)==='/')return u;"
        "if(u.indexOf(BP+'/')===0||u===BP)return u;"
        "for(var i=0;i<P.length;i++){if(u.indexOf(P[i])===0)return BP+u;}return u;}"
        "var of=window.fetch;if(of)window.fetch=function(x,o){return of.call(this,typeof x==='string'?fix(x):x,o);};"
        "var OE=window.EventSource;if(OE){var NE=function(u,c){return new OE(fix(u),c);};NE.prototype=OE.prototype;window.EventSource=NE;}"
        "var xo=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u){var a=[].slice.call(arguments);a[1]=fix(u);return xo.apply(this,a);};"
        "})();</script>"
    )


def inject_base_path_shim(html: str, base_path: str) -> str:
    """Insert the base-path URL shim EARLY into an HTML document's ``<head>``.

    For bundles the workbench *serves but does not render* — notably the
    **bigraph-loom** viewer, a third-party build whose JS issues root-absolute
    ``/api/composite-test-run``. Those requests escape the prefix, and in the
    co-tenant ALB deployment ``/api/*`` routes to **sms-api**, which 404s. The
    workbench's own pages get the shim via :func:`_apply_live_base_path`; the loom's
    static ``index.html`` never passed through it.

    Injected immediately after ``<head>`` so ``fetch``/``XHR`` are patched *before*
    the bundle's module scripts run. No-op when *base_path* is empty (local dev).
    """
    if not base_path or not html:
        return html
    shim = _base_path_shim(base_path)
    m = re.search(r"<head[^>]*>", html, re.IGNORECASE)
    if m:
        return html[: m.end()] + shim + html[m.end():]
    return shim + html


def shell_host_bundle_js(html: str, baked_assets_prefix: str, shell_assets_base: str) -> str:
    """Make a published bundle load its workbench JS from the always-latest hub shell,
    falling back to the baked copy offline.

    A published bundle ships a *copy* of the frontend JS under ``<prefix>/assets/*.js``;
    a framework change then forces re-publishing every bundle just to ship new code. This
    rewrites the bundle's own ``<script src="<prefix>/assets/<name>.js">`` tags into ONE
    ordered loader that: probes ``shell_assets_base`` once (a cross-origin HEAD the hub's
    GitHub Pages CORS-allows), loads every file from the shell when it's reachable (so a
    framework fix is live after a shell rebuild, no republish), and falls back to the
    baked ``<prefix>/assets/<name>.js`` per-file otherwise — chained via ``onload`` so the
    original script ORDER is preserved. CSS and external/CDN/api URLs are untouched; the
    baked assets stay in the bundle as the offline fallback.

    ``baked_assets_prefix``: the in-bundle assets URL (e.g. ``/viva-x/workbench/assets``).
    ``shell_assets_base``:  the hub shell assets URL (e.g.
    ``https://vivaworkbench.org/app/assets``). A no-op when neither is set or the bundle
    has no such scripts.
    """
    if not html or not baked_assets_prefix or not shell_assets_base:
        return html
    baked = baked_assets_prefix.rstrip("/")
    shell = shell_assets_base.rstrip("/")
    pat = re.compile(
        r'[ \t]*<script\s+src="' + re.escape(baked)
        + r'/([A-Za-z0-9_.\-]+\.js)"\s*>\s*</script>\n?'
    )
    matches = list(pat.finditer(html))
    if not matches:
        return html
    names = [m.group(1) for m in matches]
    loader = (
        "<script>(function(){"
        "var SHELL=" + json.dumps(shell + "/") + ",BAKED=" + json.dumps(baked + "/") + ";"
        "var F=" + json.dumps(names) + ",base=SHELL;"
        # One cross-origin HEAD probe: shell reachable → load from it; else baked.
        "try{var x=new XMLHttpRequest();x.open('HEAD',SHELL+F[0],false);x.send();"
        "if(!(x.status>=200&&x.status<400))base=BAKED;}catch(e){base=BAKED;}"
        # Sequential (onload-chained) load preserves the original script order.
        "(function nx(i){if(i>=F.length)return;var s=document.createElement('script');"
        "s.src=base+F[i];s.onload=function(){nx(i+1);};"
        "s.onerror=function(){if(base!==BAKED){var b=document.createElement('script');"
        "b.src=BAKED+F[i];b.onload=function(){nx(i+1);};b.onerror=function(){nx(i+1);};"
        "document.head.appendChild(b);}else{nx(i+1);}};document.head.appendChild(s);})(0);"
        "})();</script>\n"
    )
    out, last = [], 0
    for i, m in enumerate(matches):
        out.append(html[last:m.start()])
        out.append(loader if i == 0 else "")
        last = m.end()
    out.append(html[last:])
    return "".join(out)


def _apply_live_base_path(html: str, base_path: str) -> str:
    """Rewrite the rendered dashboard HTML to be served under *base_path* (e.g.
    ``/workbench``) behind a shared reverse proxy / ALB.

    - Prefixes static asset refs (relative ``assets/…`` and absolute
      ``/assets/…`` / ``/bigraph-loom/…`` / ``/reports/…``). The ``/reports/``
      case covers a study's ``embed_visualizations`` (interactive figure
      iframes/links) so they resolve to this service under the prefix rather
      than the ALB root — which, in the sms-api co-tenant deploy, is PTools.
    - Injects ``basePath`` into ``__DASH_CONFIG__`` and, early in ``<head>`` (via
      :func:`inject_base_path_shim`, same as the bigraph-loom entry point below),
      a small runtime shim that prepends the prefix to root-absolute app URLs used
      by ``fetch`` / ``EventSource`` / ``XMLHttpRequest`` (the SPA builds many raw
      requests that don't route through DataSource).

    The shim must patch ``window.fetch`` before ``session.js`` runs — it's the
    first ``<script>`` in ``<head>`` and fires a synchronous ``fetch`` on load
    (its ``?build=``/``?workspace=`` spawn-bind). Appending the shim at the
    ``__DASH_CONFIG__`` marker (near the end of the document) let that bind
    request go out unprefixed and 404 against the ALB's ``/api/*`` -> sms-api
    rule — the same class of bug ``inject_base_path_shim`` was already written
    to avoid for the bigraph-loom bundle; this just applies it here too.

    No-op when *base_path* is empty (root hosting). Known gap: URLs assigned via
    an element's ``.src``/``.href`` in JS (e.g. the bigraph-loom iframe) are not
    caught by the request shim and rely on the reverse proxy also routing those
    top-level paths (e.g. ``/bigraph-loom/*``) to this service.
    """
    if not base_path:
        return html
    import re as _re
    bp = base_path
    html = _re.sub(r'(\b(?:src|href)=")assets/', rf'\1{bp}/assets/', html)
    html = _re.sub(r'(\b(?:src|href)=")(/(?:assets|bigraph-loom|reports)/)', rf'\1{bp}\2', html)
    bpj = json.dumps(bp)
    html = html.replace(
        '<script>window.__DASH_CONFIG__ = { mode: "local-server" };</script>',
        '<script>window.__DASH_CONFIG__ = { mode: "local-server", basePath: ' + bpj + ' };</script>',
    )
    return inject_base_path_shim(html, bp)


def _normalize_asset_urls(html: str) -> str:
    """Rewrite ``src``/``href`` JS/CSS asset URLs to root-absolute
    ``/assets/<basename>`` so both template conventions are normalised.

    Rules:
    - ``src="assets/foo.js"`` (relative, home template) → ``src="/assets/foo.js"``
    - ``src="/foo.js"`` (root-relative, study-detail template) → ``src="/assets/foo.js"``
    - External CDN URLs (``https://...``), ``/api/...``, and already-correct
      ``/assets/...`` URLs are **left untouched**.
    - The plotly CDN ``<script src="https://cdn.plot.ly/...">`` has an absolute
      URL → skipped automatically.

    Shared by ``publish.py`` (static bundle export) and ``lib.study_page``
    (live-server ``/studies/<slug>`` route) so both code paths normalize
    asset refs identically before any base-path prefixing is applied.
    """
    def _replace(m: re.Match) -> str:
        attr = m.group(1)   # "src" or "href"
        url  = m.group(2)   # full URL value

        # Skip externals and already-correct bundle URLs
        if url.startswith(("https://", "http://", "/api/", "/assets/")):
            return m.group(0)

        # Split off any query string (e.g. a ?v= cache-bust stamp), normalize the
        # path, then RE-APPEND the query. Dropping it defeated the asset_version
        # cache-busting and left browsers running stale JS/CSS after a server
        # update (e.g. the Edit toggle vanishing).
        url_no_qs, sep, qs = url.partition("?")
        # A ref already under assets/ (the home-template convention, flat OR nested —
        # e.g. the vendored assets/vendor/katex/katex.min.css) keeps its full subpath;
        # only the root-relative study-detail convention (/study-detail.js) is a bare
        # file that must be relocated to /assets/<basename>. Flattening the nested
        # vendored tree to /assets/<basename> 404s the published bundle.
        stripped = url_no_qs.lstrip("./")
        if stripped.startswith("assets/"):
            return f'{attr}="/{stripped}{sep}{qs}"'
        basename = url_no_qs.rsplit("/", 1)[-1]
        return f'{attr}="/assets/{basename}{sep}{qs}"'

    return re.sub(
        r'\b(src|href)="([^"]+\.(?:js|css)[^"]*)"',
        _replace,
        html,
    )


def _inline_avatar_data_uri(ws_root: Path, rel: str) -> str:
    """Inline a workspace-relative image (the workspace `avatar:`/`icon:`) as a
    data URI, so the rail avatar renders the same in the live server and the
    published static bundle. Returns "" (→ monogram fallback) if the path escapes
    the workspace, is missing, isn't an image, or is too large (>256 KiB)."""
    import base64
    import mimetypes
    try:
        root = Path(ws_root).resolve()
        path = (root / rel).resolve()
        if root not in path.parents and path != root:
            return ""
        if not path.is_file() or path.stat().st_size > 256 * 1024:
            return ""
        mime = mimetypes.guess_type(str(path))[0]
        if not mime:
            mime = "image/svg+xml" if path.suffix.lower() == ".svg" else ""
        if not mime.startswith("image/"):
            return ""
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except Exception:
        return ""


def render_workspace_report(ws_root: Path | None = None, *, today: str | None = None, base_path: str = "") -> Path:
    """Build <ws_root>/reports/index.html from workspace.yaml + pending branches."""
    ws_root = ws_root or _ws_root()
    wp = WorkspacePaths.load(ws_root)
    today = today or date.today().isoformat()
    ws = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8"))
    decisions_file = wp.docs / "decisions.yaml"
    decisions = (
        (yaml.safe_load(decisions_file.read_text(encoding="utf-8")) or {}).get("decisions", [])
        if decisions_file.exists() else []
    )
    import vivarium_workbench as _pkg
    template_dir = Path(_pkg.__file__).parent / "templates"
    env = _env(template_dir)
    tpl = env.get_template("index.html.j2")
    out = wp.reports / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    _copy_assets(wp.reports / "assets")

    # Per-workspace dashboard branding (workspace.yaml::dashboard.{name, logo}).
    # All optional; missing → default "Vivarium dashboard" + bundled logo.
    dashboard_name, dashboard_logo = _resolve_branding(ws, ws_root, wp.reports / "assets")

    references_count = _count_bib_entries(ws_root)
    bib_entries = _parse_bib_entries(ws_root)
    # Merge cached enrichment data (DOI / publisher URL / OA PDF URL) into
    # each entry so the rendered cards can surface "Open ↗" + "OA PDF ↗" links.
    try:
        from viva_core.references_fetch import (
            load_cache as _load_refs_cache, enrich_entries as _enrich_refs,
        )
        bib_entries = _enrich_refs(bib_entries, _load_refs_cache(ws_root))
    except Exception:
        # Cache failures must never break the report render.
        pass
    datasets = _enrich_with_file_info(ws.get("datasets") or [], ws_root)
    expert_docs = _enrich_with_file_info(ws.get("expert_docs") or [], ws_root)
    references_pdfs = _enrich_with_file_info(ws.get("references_pdfs") or [], ws_root)
    imports = ws.get("imports") or {}
    observables = ws.get("observables") or []
    visualizations = ws.get("visualizations") or []
    simulations = ws.get("simulations") or []
    package_path = ws.get("package_path")

    # Load registry snapshot + document from the workspace package — in the env
    # worker, so the HTTP process imports no workspace Python for the report.
    _snap = _report_core_via_worker(ws_root, package_path)
    registry, registry_warning = _snap["registry"], _snap["registry_warning"]
    pbg_doc = _snap["document"]

    # Active investigation: when the workspace has exactly one
    # investigation declared at investigations/<name>/investigation.yaml,
    # surface its name alongside the workspace name in the dashboard
    # chrome (so e.g. `v2ecoli:colonies` instead of just `v2ecoli`).
    # Multiple investigations → leave blank; the workspace switcher
    # already exposes a per-investigation selector.
    active_investigation_name = ""
    inv_root = wp.investigations
    if inv_root.is_dir():
        inv_dirs = sorted(
            d for d in inv_root.iterdir()
            if d.is_dir() and (d / "investigation.yaml").is_file()
        )
        if len(inv_dirs) == 1:
            try:
                inv_spec = yaml.safe_load((inv_dirs[0] / "investigation.yaml").read_text(encoding="utf-8")) or {}
                active_investigation_name = inv_spec.get("name") or inv_dirs[0].name
            except Exception:
                active_investigation_name = inv_dirs[0].name

    # Cache-bust for the live dashboard assets. Browsers happily serve a
    # stale walkthrough.js / style.css if the URL doesn't change, even
    # when the plugin ships a newer version. Computing a version stamp
    # from the asset mtimes makes the URL change whenever the file does.
    assets_dir = wp.reports / "assets"
    def _mtime(rel: str) -> str:
        p = assets_dir / rel
        try:
            return str(int(p.stat().st_mtime))
        except OSError:
            return "0"
    # Fold the resolved per-workspace logo's mtime into the version stamp so
    # the rail <img> URL changes whenever a workspace swaps its branding logo.
    # Without this, the shared destination name (assets/workspace-logo.<ext>)
    # would resolve to the same URL across workspaces, and a cached image from
    # a previous workspace could survive a switch back.
    _logo_rel = (dashboard_logo or "").removeprefix("assets/")
    # The chat + dockable-panel assets (docs/ai-chat.md) ride on the same stamp:
    # their URLs must change when any of them does, or an edit to chat.js /
    # panel-dock.js / process-code.js alone would be served stale from the cache.
    _chat_stamp = max(int(_mtime(f)) for f in (
        "chat.js", "chat-core.js", "chat.css", "ai-login.js", "ai-models.js",
        "panel-dock.js", "process-code.js", "server-reload.js",
        "rail-customize.js", "rail-tabs.js", "rail-overflow.js",
        "rail-placement.js", "rail-placement-ui.js",
        "viv-surface.js", "rail-surface-bootstrap.js",
        # Phone navigation: the manifest + bottom bar + drawer are one coupled set
        # (mobile-panels.js hard-depends on mobile-destinations.js); bust together.
        "mobile-destinations.js", "mobile-panels.js", "mobile-nav.js",
    ))
    asset_version = (
        _mtime("walkthrough.js") + "_" + _mtime("style.css") + "_" + str(_chat_stamp)
        + ("_" + _mtime(_logo_rel) if _logo_rel else "")
    )

    # Workspace owner — resolved from GitHub CLI (`gh api user`) so the
    # rail footer + profile links route to the right person. Falls back
    # to `git config user.{name,email}` for users without `gh` set up.
    # Result is cached in memory on the module so re-renders within the
    # same process don't re-hit the network.
    owner = _resolve_workspace_owner()

    # GitHub repository this workspace is associated with (from `git remote
    # origin`) — rendered as a link in the rail header.
    _repo_slug = _detect_github_repo(ws_root)
    # Per-workspace identity shown in the rail (expanded + collapsed): an optional
    # profile picture (`avatar:`/`icon:` in workspace.yaml, a URL) and the home
    # page the workspace name links to (`homepage:` else the GitHub repo). With no
    # avatar the rail falls back to a name-derived monogram (client-side), which
    # distinguishes workspaces better than the shared org avatar would.
    _ws_avatar = str(ws.get("avatar") or ws.get("icon") or "").strip()
    # A workspace-relative image path (not an http/data URL) is inlined as a data
    # URI so it renders identically in the live server and the published static
    # bundle — no extra file-serving/bundling needed. http(s)/data URIs pass through.
    if _ws_avatar and not _ws_avatar.lower().startswith(("http://", "https://", "data:")):
        _ws_avatar = _inline_avatar_data_uri(ws_root, _ws_avatar)
    _ws_home = str(ws.get("homepage") or "").strip() or (
        f"https://github.com/{_repo_slug}" if _repo_slug else "")
    # Rail-chip subtitle describing the ACTIVE source. A session build (a
    # materialized remote build, .../build-cache/sim<id>-<commit>; the provider
    # recorded its branch/commit/id at switch time, backends.session_build) isn't
    # a git repo; a local workspace uses its git branch. `workspace_is_remote`
    # flags the build case so the chip can render a distinct dot + "remote build #<id>".
    from vivarium_workbench.lib import backends as _backends

    _workspace_subtitle = ""
    _workspace_is_remote = False
    _build = _backends.session_build(ws_root)
    if _build is not None:
        _workspace_is_remote = True
        if not _build.readable:
            _workspace_subtitle = "remote build"
        else:
            _parts = []
            if _build.branch:
                _parts.append(str(_build.branch))
            if _build.commit:
                _parts.append("@ " + str(_build.commit)[:10])
            _parts.append("· remote build #" + ("?" if _build.id is None else str(_build.id)))
            _workspace_subtitle = " ".join(_parts)
    else:
        try:
            import subprocess as _sp
            _br = _sp.run(["git", "-C", str(ws_root), "rev-parse", "--abbrev-ref", "HEAD"],
                          capture_output=True, text=True, timeout=2)
            _b = _br.stdout.strip() if _br.returncode == 0 else ""
            _workspace_subtitle = "" if _b == "HEAD" else _b
        except Exception:
            _workspace_subtitle = ""
    _html = tpl.render(
        workspace_name=ws["name"],
        workspace_branch=_workspace_subtitle,
        workspace_is_remote=_workspace_is_remote,
        repo_url=(f"https://github.com/{_repo_slug}" if _repo_slug else ""),
        workspace_avatar=_ws_avatar,
        workspace_home=_ws_home,
        dashboard_name=dashboard_name,
        dashboard_logo=dashboard_logo,
        active_investigation_name=active_investigation_name,
        workspace_description=ws.get("description", ""),
        generated_at=today,
        imports=imports,
        datasets=datasets,
        references_count=references_count,
        references_pdfs=references_pdfs,
        bib_entries=bib_entries,
        decisions=decisions,
        expert_docs=expert_docs,
        observables=observables,
        visualizations=visualizations,
        simulations=simulations,
        package_path=package_path,
        registry=registry,
        registry_warning=registry_warning,
        pbg_doc_json=json.dumps(pbg_doc, indent=2, default=str),
        # Workspace-shared perspective→views defaults (.pbg/ui/perspectives.json),
        # injected as window._perspectiveViewsShared and consumed by the frontend
        # resolver (static/perspective-views.js). {} when the file is absent/invalid.
        perspective_views_shared=_perspective_views.read_shared(ws_root),
        asset_version=asset_version,
        owner_login=owner.get("login") or "",
        owner_name=owner.get("name") or "",
        owner_email=owner.get("email") or "",
        owner_avatar_url=owner.get("avatar_url") or "",
        owner_html_url=owner.get("html_url") or "",
        owner_initials=owner.get("initials") or "",
        owner_source=owner.get("source") or "",
    )
    if base_path:
        _html = _apply_live_base_path(_html, base_path)
    out.write_text(_html, encoding="utf-8")
    return out


# In-process cache for the workspace owner; `gh api user` is a network
# call so we don't want to repeat it on every report render.
_OWNER_CACHE: dict | None = None


def _resolve_workspace_owner() -> dict:
    """Return ``{login, name, email, avatar_url, html_url, initials, source}``.

    Order:
      1. ``gh api user`` (preferred — gives login + avatar)
      2. ``git config user.{name,email}`` (fallback)
      3. Empty defaults

    Cached in module memory after the first successful call.
    """
    global _OWNER_CACHE
    if _OWNER_CACHE is not None:
        return _OWNER_CACHE

    import subprocess
    import shutil

    out = {"login": "", "name": "", "email": "", "avatar_url": "",
           "html_url": "", "initials": "", "source": ""}

    if shutil.which("gh"):
        try:
            r = subprocess.run(
                ["gh", "api", "user"],
                capture_output=True, text=True, timeout=4, check=False,
            )
            if r.returncode == 0 and r.stdout.strip():
                data = json.loads(r.stdout)
                out["login"] = data.get("login") or ""
                out["name"] = data.get("name") or ""
                out["email"] = data.get("email") or ""
                out["avatar_url"] = data.get("avatar_url") or ""
                out["html_url"] = data.get("html_url") or ""
                out["source"] = "github"
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
            pass

    # Fall back to git config for missing name/email.
    for field, key in (("user.name", "name"), ("user.email", "email")):
        if out[key]:
            continue
        try:
            r = subprocess.run(
                ["git", "config", "--get", field],
                capture_output=True, text=True, timeout=2, check=False,
            )
            if r.returncode == 0:
                out[key] = r.stdout.strip()
                if not out["source"]:
                    out["source"] = "git-config"
        except (subprocess.SubprocessError, OSError):
            pass

    # Derive initials from name → fall back to login → fall back to email
    src = out["name"] or out["login"] or out["email"]
    if src:
        parts = [p for p in src.replace("@", " ").replace(".", " ").split() if p]
        if len(parts) >= 2:
            out["initials"] = (parts[0][0] + parts[1][0]).upper()
        elif parts:
            out["initials"] = parts[0][:2].upper()

    _OWNER_CACHE = out
    return out


def render_dashboard(ws_root: Path | str, *, write_all: bool = True, base_path: str = "") -> Path:
    """CLI-facing alias for :func:`render_workspace_report`.

    ``write_all`` is accepted for forward-compatibility with multi-page
    renderers but currently ignored (we only render the workspace dashboard).
    ``base_path`` serves the dashboard under a URL prefix (see
    :func:`_apply_live_base_path`).
    """
    return render_workspace_report(Path(ws_root), base_path=base_path)
