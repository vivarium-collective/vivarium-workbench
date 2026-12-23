"""vivarium_workbench.publish — narrative export / "publish" CLI.

Sub-project #2: exports a workspace's investigations and studies into a
self-contained static bundle (per-resource JSON + per-study shells + assets +
snapshot config) that can be served with any static HTTP server.

Bundle layout::

    bundle/
    ├── index.html                  (home SPA shell)
    ├── studies/<slug>/index.html   (per-study shell, one per study)
    ├── assets/  (data-source.js, study-detail.js, style.css, ...)
    ├── api/
    │   ├── workspace.json
    │   ├── iset/<id>.json
    │   └── study/<slug>.json
    ├── config.json
    └── snapshot.json               (which commit this is; re-run units: docs/published-study.md)

Usage::

    vivarium-dashboard-publish --workspace /path/to/workspace --out /tmp/bundle
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from vivarium_workbench.lib.report import _normalize_asset_urls, shell_host_bundle_js


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_json(path: Path, data) -> None:
    """Write *data* as JSON using the shared ``_json_default`` serializer.

    ``allow_nan=False`` keeps the bundle spec-compliant (the browser SPA parses
    it with ``JSON.parse``, which rejects the ``Infinity``/``NaN`` tokens
    ``allow_nan=True`` emits). This is STRICT on purpose: a non-finite float
    makes the write raise, which the composite-state loop catches per-composite
    to hide a broken composite from the loom Explorer (has_wiring=False) rather
    than ship a misleading null-patched state. Callers that legitimately carry
    non-finite values should sanitize via ``lib.json_serialize._json_sanitize`` first.
    """
    from vivarium_workbench.lib.json_serialize import _json_default
    path.write_text(
        json.dumps(data, default=_json_default, allow_nan=False),
        encoding="utf-8",
    )


def _write_hub_json(ws_root: Path, out_dir: Path) -> None:
    """Bake the ``workspace.yaml`` ``hub:`` block into ``<bundle>/hub.json`` — the
    owner-authored metadata the vivaworkbench.org directory reads for a polished
    listing (``name``, ``blurb``, ``tags``, ``avatar``) plus the ``publish: false``
    opt-out. No ``hub:`` block → no file written, and the directory falls back to the
    catalog ledger's metadata. Never aborts a publish.
    """
    try:
        import yaml
        wf = Path(ws_root) / "workspace.yaml"
        if not wf.exists():
            return
        ws = yaml.safe_load(wf.read_text(encoding="utf-8")) or {}
        hub = ws.get("hub")
        if not isinstance(hub, dict):
            return
        payload: dict = {}
        if "publish" in hub:
            payload["publish"] = bool(hub.get("publish"))
        for key in ("name", "blurb", "tags", "avatar"):
            val = hub.get(key)
            if val is not None:
                payload[key] = val
        if payload:
            _write_json(out_dir / "hub.json", payload)
    except Exception as exc:  # noqa: BLE001 — a bad hub: block must never abort the publish
        print(f"  warn: hub.json not written ({exc}); directory listing falls back to the catalog")


def _git_info(ws_root: Path) -> tuple:
    """Return ``(commit_sha, remote_url, branch_ref)``.  Tolerates non-git dirs
    (all three values become ``None``).
    """
    def _git(*args):
        try:
            r = subprocess.run(
                ["git", "-C", str(ws_root), *args],
                capture_output=True, text=True, timeout=5,
            )
            return r.stdout.strip() if r.returncode == 0 else None
        except Exception:
            return None

    commit = _git("rev-parse", "HEAD")
    remote = _git("remote", "get-url", "origin") or _git("config", "--get", "remote.origin.url")
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    return commit, remote, branch


def _inputs_download_base(ws_root: Path) -> str:
    """Base URL for input-file (expert-doc / dataset) downloads in a *published*
    bundle.

    Published bundles do not stage input binaries — they can be large (a paper
    PDF is often several MB) and are already committed to the source repo. So
    the read-only dashboard links each input's workspace-relative ``path`` to the
    committed file in the GitHub source repo via the ``raw`` endpoint, rather
    than to a bundle-relative path that was never copied in (which 404s on
    GitHub Pages).

    Returns ``https://github.com/<owner>/<repo>/raw/<branch>[/<prefix>]`` where
    ``<prefix>`` locates the workspace CONTENT root inside the repo, so
    ``<base>/<declared input path>`` is the file's canonical repo URL. The
    prefix has two parts, either of which may be empty:
      * the workspace directory relative to the repo root (e.g. ``workspace``
        when ``workspace.yaml`` lives in a subdir), and
      * the ``layout:`` content root — declared input paths
        (``investigation.yaml`` ``inputs.*.path``) are relative to the workspace
        content root, which a ``layout:`` map can push below ws_root (e.g.
        ``investigations -> workspace/investigations``). Without this part every
        input download 404s on a workspace whose ``workspace.yaml`` sits at the
        repo root but redirects content under ``workspace/``.
    Returns ``""`` when the workspace has no GitHub ``origin`` remote — the
    frontend then falls back to the live ``'/' + path``.
    """
    try:
        from vivarium_workbench.lib.report import _detect_github_repo
        repo = _detect_github_repo(ws_root)
    except Exception:
        repo = None
    if not repo:
        return ""

    def _git(*args) -> str:
        try:
            r = subprocess.run(
                ["git", "-C", str(ws_root), *args],
                capture_output=True, text=True, timeout=5,
            )
            return r.stdout.strip() if r.returncode == 0 else ""
        except Exception:
            return ""

    # Link to the branch the bundle is published FROM — that is the branch that
    # actually contains the committed input files (investigations are commonly
    # published from a per-investigation feature branch that is pushed to origin
    # but not yet merged to main, so a "main" link would 404). The published
    # snapshot is a point-in-time view of this branch.
    branch = _git("rev-parse", "--abbrev-ref", "HEAD") or "main"

    # Workspace directory relative to the repo root (e.g. "workspace" when the
    # workspace lives in a subdir; "" when workspace.yaml is the repo root).
    prefix = ""
    top = _git("rev-parse", "--show-toplevel")
    if top:
        try:
            rel = Path(ws_root).resolve().relative_to(Path(top).resolve())
            prefix = "" if str(rel) == "." else rel.as_posix()
        except Exception:
            prefix = ""

    # `layout:` content root: declared input paths are relative to the workspace
    # content root, which a layout map can push below ws_root. Derive it from the
    # canonical resolver — the parent of the investigations layout dir, relative
    # to ws_root (e.g. "workspace/investigations" -> "workspace"; flat -> "").
    layout_prefix = ""
    try:
        from viva_core.workspace_paths import WorkspacePaths
        inv_rel = (
            WorkspacePaths.load(ws_root).dir("investigations").resolve()
            .relative_to(Path(ws_root).resolve())
        )
        layout_prefix = inv_rel.parent.as_posix()
        if layout_prefix == ".":
            layout_prefix = ""
    except Exception:
        layout_prefix = ""

    full_prefix = "/".join(p for p in (prefix, layout_prefix) if p)

    base = f"https://github.com/{repo}/raw/{branch}"
    return base + ("/" + full_prefix if full_prefix else "")


def _normalize_base_path(base_path: str) -> str:
    """Normalize a *base_path* value: strip trailing slashes, ensure a leading
    slash when the value is non-empty.  Empty string (root hosting) is returned
    as-is.

    >>> _normalize_base_path("/v2ecoli/dashboard/")
    '/v2ecoli/dashboard'
    >>> _normalize_base_path("v2ecoli/dashboard")
    '/v2ecoli/dashboard'
    >>> _normalize_base_path("")
    ''
    """
    if not base_path:
        return ""
    bp = base_path.rstrip("/")
    if not bp.startswith("/"):
        bp = "/" + bp
    return bp


def _shell_assets_base() -> str:
    """Opt-in rollout switch for data-only bundles: when
    ``VIVARIUM_WORKBENCH_SHELL_ASSETS`` names the hub shell's assets URL (e.g.
    ``https://vivaworkbench.org/app/assets``), published pages load workbench JS from
    the always-latest shell instead of the baked copy — so a framework change is live
    after a shell rebuild, with no per-workspace republish. The baked assets stay as the
    offline fallback. Empty (default) keeps today's fully self-contained bundles."""
    import os
    return os.environ.get("VIVARIUM_WORKBENCH_SHELL_ASSETS", "").strip()


def _shell_host(html: str, base_path: str) -> str:
    """Apply shell-hosted JS to a published bundle page when opted in.

    Works regardless of how the bundle is served:
    - subpath (``base_path='/viva-x/workbench'``) → baked ``/viva-x/workbench/assets/*.js``
    - ROOT (hub subdomain, ``base_path=''``)      → baked ``/assets/*.js``

    The ``and base_path`` gate used to skip the root case, so a hub-subdomain
    bundle kept baking its own JS. That matters most for the per-study pages: the
    central shell embeds a workspace's ``studies/<slug>`` page cross-origin, and it
    runs that page's OWN study-feedback.js — a stale baked copy duplicates the host
    chrome and runs an unsyncable review mode. Routing study-page JS to the shell's
    ``/app/assets`` (absolute, via ``VIVARIUM_WORKBENCH_SHELL_ASSETS``) means one
    shell rebuild reaches every workspace's study pages with no per-workspace
    republish. The baked assets stay as the offline fallback."""
    sab = _shell_assets_base()
    if sab:
        return shell_host_bundle_js(html, f"{base_path}/assets", sab)
    return html


def _apply_base_path(html: str, base_path: str) -> str:
    """Prefix root-absolute ``/assets/`` and ``/bigraph-loom/`` URLs in *html*
    with *base_path*.

    Called AFTER ``_normalize_asset_urls()`` so all JS/CSS refs are already in
    ``/assets/<name>`` form.  Does **not** touch external URLs (``https://``)
    or ``/api/`` paths (those are prefixed at runtime by ``data-source.js``
    via the ``basePath`` config key).
    """
    if not base_path:
        return html

    def _prefix(m: re.Match) -> str:
        attr = m.group(1)
        url = m.group(2)
        if url.startswith(("/assets/", "/bigraph-loom/")):
            return f'{attr}="{base_path}{url}"'
        return m.group(0)

    return re.sub(r'\b(src|href)="(/[^"]+)"', _prefix, html)


# The bundle roots whose root-absolute references ``--relative`` rewrites to
# page-relative ones. ``api`` is the data surface (``data-source.js`` fetches
# ``/api/*.json``); the rest are assets, the loom dist, per-study shells and the
# staged figures/reports an iframe loads.
_RELATIVE_ROOTS = ("assets", "api", "bigraph-loom", "studies", "figures", "reports",
                   "contributed-viewer")
# A reference like  src="/assets/…"  or  src="/./assets/…"  (the ``--base-path .``
# form). Group 1 is the opening delimiter (quote or ``(`` for ``url(…)``), group 2
# the root name; the optional ``/.`` prefix is consumed so it isn't re-emitted.
_RELATIVE_REF_RE = re.compile(
    r'''(["'(])/(?:\./)?(''' + "|".join(_RELATIVE_ROOTS) + r''')/'''
)


def _relativize_bundle(out_dir: Path) -> int:
    """Rewrite every ``*.html`` page in *out_dir* so its root-absolute references
    under :data:`_RELATIVE_ROOTS` become **page-relative**, making the bundle
    self-contained under ANY path prefix (a Claude artifact, a GitHub Pages
    project site, an S3 prefix) instead of only at the domain root.

    For a page at depth ``d`` below the bundle root the prefix is ``"../" * d``
    (or ``"./"`` at the root), so ``/assets/x`` on the home page becomes
    ``./assets/x`` and on ``studies/<slug>/index.html`` (depth 2) becomes
    ``../../assets/x``. The data-source base (``basePath`` in ``__DASH_CONFIG__``)
    is set to the same prefix without its trailing slash (``.`` at the root) so
    ``data-source.js`` resolves ``/api/*.json`` relative to the page too.

    Reimplements the standalone ``relativize_bundle.py`` helper inline (built as a
    post-pass over the output dir — far simpler than threading a per-page prefix
    through every HTML writer, and it also catches the staged iframe URLs
    ``_apply_base_path`` never touched). Returns the number of pages changed.
    """
    out_dir = Path(out_dir)
    changed = 0
    for page in out_dir.rglob("*.html"):
        text = page.read_text(encoding="utf-8", errors="ignore")
        depth = len(page.relative_to(out_dir).parts) - 1
        prefix = "../" * depth or "./"
        new = _RELATIVE_REF_RE.sub(
            lambda m: m.group(1) + prefix + m.group(2) + "/", text
        )
        base = prefix.rstrip("/") or "."
        # The data-source base: ``--base-path .`` emits ``basePath: "/."`` and a
        # bare ``--base-path /`` would emit ``basePath: "/"`` — both mean "root".
        new = new.replace('basePath: "/."', f'basePath: "{base}"')
        new = new.replace('basePath: "/"', f'basePath: "{base}"')
        if new != text:
            page.write_text(new, encoding="utf-8")
            changed += 1
    return changed


# GitHub's pre-receive hook rejects any single file > 100 MiB, which fails the
# whole gh-pages publish push. A self-contained figures gallery (every figure
# data:-URI inlined) for a figure-heavy study can blow past that — e.g. loom
# foreignObject "SVG" exports that are really embedded React-Flow HTML (multi-MB
# each). Stage such an artifact only when it fits; skip-with-warning otherwise so
# one oversized study can never fail the entire publish. The figures stay viewable
# via the study's Visualizations tab and the investigation gallery (both reference
# the separately-staged figure files rather than a single inlined page).
_SAFE_MAX_FILE_BYTES = 95 * 1024 * 1024  # headroom under GitHub's 100 MiB hard limit


def _stage_within_limit(dst: Path, data: "bytes | str", what: str) -> bool:
    """Write *data* to *dst* only if it fits under the publish file-size cap.
    Returns True if written; False (with a warning) if skipped as too large, so a
    single oversized artifact can never abort the publish push."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if len(raw) > _SAFE_MAX_FILE_BYTES:
        print(f"  warn: skipping {what} — {len(raw) / (1024 * 1024):.1f} MB exceeds "
              f"the {_SAFE_MAX_FILE_BYTES // (1024 * 1024)} MB publish cap "
              "(GitHub rejects files > 100 MB); its figures remain viewable via the "
              "study's Visualizations tab.")
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        dst.write_text(data, encoding="utf-8")
    else:
        dst.write_bytes(data)
    return True


def _stage_embed_visualizations(spec, ws_root: Path, out_dir: Path,
                                base_path: str) -> None:
    """Copy a study's ``embed_visualizations`` source files into the bundle and
    base-path-prefix their URLs (mutates *spec* in place).

    The study-detail panel renders each embed as an ``<iframe src=URL>`` the
    browser fetches at runtime (unlike the investigation REPORT, which inlines
    the HTML as ``srcdoc`` at generation time). The URLs are workspace-root-
    relative (e.g. ``/reports/figures/<study>/fig.html`` from
    ``_discover_viz_html_files``). In snapshot mode those files must (a) exist in
    the bundle and (b) carry the hosting base path — otherwise every embed 404s
    (the static build previously copied neither, so the study-detail "Embedded
    visualizations" panel was broken for every investigation that used them). We
    copy ``ws_root/<url>`` to ``out_dir/<url>`` (preserving the path) and rewrite
    the URL to ``<base_path><url>``.
    """
    embeds = spec.get("embed_visualizations")
    if not isinstance(embeds, list):
        return
    from vivarium_workbench.lib.study_spec import normalize_embed_url  # noqa: PLC0415
    for embed in embeds:
        # Normalize a workspace-relative URL (no leading slash) to root-absolute
        # first — otherwise it falls through the root-absolute guard below
        # unstaged and 404s in the bundle. (load_study_detail_spec normalizes too,
        # but staging must not depend on that having run.)
        url = normalize_embed_url((embed or {}).get("url"))
        # Only stage local, root-absolute workspace files (skip api/, externals).
        if not url or not url.startswith("/") or url.startswith(("/api/", "//")):
            continue
        if isinstance(embed, dict):
            embed["url"] = url
        rel = url.lstrip("/")
        src = ws_root / rel
        if not src.is_file():
            continue
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if base_path:
            embed["url"] = base_path + url


def _stage_report_cards(spec, ws_root: Path, out_dir: Path,
                        base_path: str) -> None:
    """Copy a study's ``report_card_urls`` source HTML into the bundle and
    base-path-prefix their URLs (mutates *spec* in place).

    The study-detail panel renders each graded report card as an
    ``<iframe src=URL>`` the browser fetches at runtime. The URLs are
    workspace-root-absolute (e.g.
    ``/workspace/investigations/<inv>/studies/<name>/viz/report_card/standard.html``).
    In snapshot mode those files must (a) exist in the bundle and (b) carry the
    hosting base path — otherwise every comparison card 404s (the static build
    previously copied neither, so report-card studies showed no visualizations).
    Mirrors ``_stage_embed_visualizations``.
    """
    cards = spec.get("report_card_urls")
    if not isinstance(cards, dict):
        return
    for card in cards.values():
        url = (card or {}).get("url") if isinstance(card, dict) else None
        # Only stage local, root-absolute workspace files (skip api/, externals).
        if not url or not url.startswith("/") or url.startswith(("/api/", "//")):
            continue
        rel = url.lstrip("/")
        src = ws_root / rel
        if not src.is_file():
            continue
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if base_path:
            card["url"] = base_path + url


def _stage_comparison_plotly(spec, ws_root: Path, out_dir: Path,
                             base_path: str) -> None:
    """Copy a study's ``comparison_plotly_url`` file into the bundle + base-path it.

    ``study_spec`` surfaces a single ``viz/comparison_plotly.html`` as the
    "Interactive comparison" panel ABOVE the scorecards, via the scalar
    ``comparison_plotly_url`` field (NOT ``embed_visualizations``). Like the
    embeds and report cards it's an ``<iframe src=URL>`` the browser fetches at
    runtime, so the file must exist in the bundle and carry the hosting base path
    — otherwise the panel 404s in the read-only dashboard. Mirrors
    ``_stage_embed_visualizations`` for that one field.
    """
    url = spec.get("comparison_plotly_url")
    if not isinstance(url, str) or not url.startswith("/") or url.startswith(("/api/", "//")):
        return
    rel = url.lstrip("/")
    src = ws_root / rel
    if not src.is_file():
        return
    dst = out_dir / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    if base_path:
        spec["comparison_plotly_url"] = base_path + url


def _stage_gif_visualizations(spec: dict, ws_root: Path, out_dir: Path, slug: str) -> None:
    """Stage a study's ``gif:`` visualization artifacts into the bundle.

    A study viz declared as ``address: gif:<file>`` references an animated GIF in
    the study's source dir. Copy it next to the study shell
    (``studies/<slug>/<file>``) so the shell renders it inline via a relative URL
    (no base-path needed — the shell sits in the same dir). Temporary local
    artifact hosting until sms-api serves these.
    """
    try:
        from vivarium_workbench.lib import study_spec as _ss
        sdir = _ss.study_dir(ws_root, slug)
    except Exception:
        return
    if not sdir or not Path(sdir).is_dir():
        return
    for v in (spec.get("visualizations") or []):
        addr = (v.get("address") or "") if isinstance(v, dict) else ""
        if not addr.startswith("gif:"):
            continue
        fname = addr[len("gif:"):].lstrip("/")
        if not fname or "/" in fname or ".." in fname:
            continue  # only a bare filename living in the study dir
        src = Path(sdir) / fname
        if src.is_file():
            dst = out_dir / "studies" / slug / fname
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


# A figure's per-file Plotly.js loader — the external ``<script src="…plotly…">``
# a Plotly panel uses to pull the shared ``plotly.min.js`` (relative to the
# workspace-served file). Mirrors ``investigation_report._PLOTLY_SRC_LOADER_RE``.
_PLOTLY_SRC_LOADER_RE = re.compile(
    r"<script\b[^>]*\bsrc\s*=\s*['\"][^'\"]*plotly[^'\"]*['\"][^>]*>\s*</script\s*>",
    re.IGNORECASE,
)
# Interactive declared-figure media kinds that carry an ``iframe_url``
# (mirrors ``study_charts._IFRAME_ADDR_SCHEMES`` / ``viz_gate._INTERACTIVE_KINDS``).
_IFRAME_MEDIA = frozenset({"html", "threejs"})
_IFRAME_HTML_MAX = 12_000_000  # never inline an on-disk figure larger than this


def _inline_plotly_src(html: str, plotly_js: "str | None") -> str:
    """Replace a figure's external ``<script src="…plotly…">`` loader with the
    Plotly library inlined, so the figure HTML is fully self-contained.

    A study's Plotly panel loads the workspace's shared ``plotly.min.js`` through
    a RELATIVE ``<script src="../../../plotly.min.js">`` — fine on the live
    dashboard (the workspace serves it) but a dangling reference once the figure
    is lifted into a ``srcdoc`` in the static bundle. Inlining the library makes
    the document stand alone.

    No-op when the figure carries no such loader, or when the Plotly source is
    unavailable (the figure still inlines as ``srcdoc`` — better than a
    guaranteed 404 on the referenced file). The bundle's ``</script`` sequences
    are neutralized so the library can't close the wrapping element early
    (mirrors ``investigation_report.render_html``)."""
    if not plotly_js or not _PLOTLY_SRC_LOADER_RE.search(html):
        return html
    inline = "<script>" + plotly_js.replace("</script", "<\\/script") + "</script>"
    return _PLOTLY_SRC_LOADER_RE.sub(lambda _m: inline, html)


def _inline_declared_iframe_figures(payload: dict, ws_root: Path) -> "list[str]":
    """Make a study-charts payload's declared interactive figures self-contained
    for the static snapshot.

    ``study_charts.discover_declared_figure_charts`` emits an ``html:``/
    ``threejs:`` declared figure as a chart record carrying an ``iframe_url``
    (e.g. ``/studies/<slug>/viz/<file>.html``). The live dashboard's catch-all
    static route serves that file from the workspace, but the published bundle
    never materializes it — so on the read-only snapshot every such interactive
    panel 404s (unlike image/svg figures, which already inline as data-URIs).

    Here we lift each interactive figure into the record itself: read the
    referenced HTML, inline its Plotly.js dependency, and replace ``iframe_url``
    with a ``srcdoc`` string the frontend renders in an inline iframe
    (``study-detail.js::_renderChartCard``). A ``srcdoc`` document carries no
    relative/root-absolute URL, so it renders correctly under ANY hosting base
    path — the reason this is preferred over copying the file into the bundle.

    Mutates ``payload`` in place and returns the list of figure keys that could
    NOT be materialized. Best-effort per chart: when the referenced HTML is
    unreadable, missing, or oversized we do NOT leave the dead root-absolute
    ``iframe_url`` (it would 404 under the hosting base path — the Visualizations
    tab's blank-404 bug). Instead we drop it and flag ``snapshot_unavailable`` so
    the frontend shows an "available in the live workbench" placeholder rather
    than a broken iframe. Plotly source is read at most once per payload."""
    charts = payload.get("charts")
    if not isinstance(charts, list):
        return []
    from vivarium_workbench.lib.investigation_report import _find_plotly_js

    plotly_js = None
    plotly_loaded = False
    unresolved: "list[str]" = []
    for c in charts:
        if not isinstance(c, dict):
            continue
        url = c.get("iframe_url")
        if not url or c.get("srcdoc") or c.get("media") not in _IFRAME_MEDIA:
            continue
        rel = str(url).lstrip("/")
        html = None
        if rel and ".." not in rel.split("/"):   # never resolve a traversal out
            src = ws_root / rel
            try:
                if src.is_file() and src.stat().st_size <= _IFRAME_HTML_MAX:
                    html = src.read_text(encoding="utf-8")
            except Exception:
                html = None
        if html is not None:
            if not plotly_loaded:
                plotly_js = _find_plotly_js(ws_root)
                plotly_loaded = True
            c["srcdoc"] = _inline_plotly_src(html, plotly_js)
            c.pop("iframe_url", None)
        else:
            # Not materializable in the static snapshot: drop the dead
            # root-absolute iframe_url and flag it so the frontend degrades
            # gracefully instead of 404-ing on a missing file.
            c.pop("iframe_url", None)
            c["snapshot_unavailable"] = True
            unresolved.append(str(c.get("key") or c.get("title") or "figure"))
    return unresolved


def _rewrite_pack_mesh_urls(obj, pack_dir_rel: str, base_no_slash: str) -> None:
    """Recursively rewrite mesh ``url`` strings in a parsimony pack (in place).

    The pack stores LOD mesh urls under ``ingredients[].shape.lods[].url`` as
    workspace-rooted-relative paths (e.g.
    ``studies/<name>/viz/3d/meshes/x.obj``). The viewer's ``resolveMeshUrl``
    prepends ``/`` to any non-absolute url, so for the bundle to resolve under a
    hosting base path the url must become ``<base>/studies/<name>/viz/3d/meshes/
    x.obj`` *without* a leading slash (``resolveMeshUrl`` adds it back). When
    *base_no_slash* is empty (root hosting) the url stays
    ``studies/<name>/viz/3d/meshes/x.obj`` → ``/studies/...`` which is correct
    for a root-served bundle.

    Args:
        pack_dir_rel: the pack's bundle-relative directory, e.g.
            ``studies/<name>/viz/3d`` (the meshes dir is ``<pack_dir_rel>/meshes``).
        base_no_slash: the hosting base path WITHOUT a leading slash
            (e.g. ``v2ecoli/dashboard``), or ``""`` for root hosting.
    """
    prefix = (base_no_slash + "/") if base_no_slash else ""
    mesh_base = prefix + pack_dir_rel + "/meshes/"

    def _walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "url" and isinstance(v, str) and v:
                    if "meshes/" in v:
                        tail = v.split("meshes/", 1)[1]
                    elif v.endswith(".obj"):
                        tail = v.rsplit("/", 1)[-1]
                    else:
                        continue
                    node[k] = mesh_base + tail
                else:
                    _walk(v)
        elif isinstance(node, list):
            for it in node:
                _walk(it)

    _walk(obj)


def _export_saved_visualizations(ws_root: Path, out_dir: Path,
                                 base_path: str) -> None:
    """Export the Explore-tab saved 3D visualizations into the static bundle.

    Mirrors the live ``/api/saved-visualizations`` endpoint + the generic
    ``/contributed-viewer/<pkg>/*`` route. No package-specific knowledge: the
    gallery is exported whenever the workspace has any saved 3D pack, and any
    *declared* local viewer bundle (``ui.viz_viewer_bundle`` →
    ``viewer_bundle_package``) is baked in beside it. A workspace that uses only
    hosted viewer URLs still gets the gallery + packs (no local bundle copied).

    Writes:
      - ``api/saved-visualizations.json`` — same payload as the live endpoint.
        ``pack_url``/``meta_url`` stay workspace-rooted-absolute (``/studies/...``);
        the frontend prefixes the hosting base path at render time.
      - ``contributed-viewer/<pkg>/`` — each declared viewer bundle's assets,
        copied from ``<pkg>/viewer/``.
      - ``studies/<name>/viz/3d/`` — each saved pack + ``.meta.json`` sidecar +
        sibling ``meshes/`` dir, with the COPIED pack's mesh urls rewritten to be
        base-path-correct (see ``_rewrite_pack_mesh_urls``).
    """
    from vivarium_workbench.lib import saved_visualizations as _savedviz

    payload = _savedviz.build_saved_visualizations(ws_root)
    saved = payload.get("saved") or []
    if not saved:
        return  # no saved 3D packs → omit the gallery entirely

    api_dir = out_dir / "api"
    api_dir.mkdir(parents=True, exist_ok=True)
    _write_json(api_dir / "saved-visualizations.json", payload)

    # Bake each DECLARED local viewer bundle → bundle/contributed-viewer/<pkg>/
    # (the package a study's entry names via ui.viz_viewer_bundle). The workbench
    # names no specific viewer.
    for pkg in {e.get("viewer_bundle_package") for e in saved
                if e.get("viewer_bundle_package")}:
        viewer_dir = _savedviz.contributed_viewer_bundle_dir(pkg)
        if viewer_dir is None:
            continue  # declared bundle package not installed → hosted-only
        viewer_dst = out_dir / "contributed-viewer" / pkg
        if viewer_dst.exists():
            shutil.rmtree(viewer_dst)
        viewer_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(str(viewer_dir), str(viewer_dst))

    base_no_slash = (base_path or "").lstrip("/")

    # Copy each saved pack + sidecar + meshes, rewriting the copied pack's urls.
    for entry in payload.get("saved") or []:
        pack_url = entry.get("pack_url")
        if not pack_url:
            continue
        rel = pack_url.lstrip("/")                # studies/<name>/viz/3d/<pack>.json
        src_pack = ws_root / rel
        if not src_pack.is_file():
            continue
        pack_dir_rel = str(Path(rel).parent.as_posix())   # studies/<name>/viz/3d
        dst_pack = out_dir / rel
        dst_pack.parent.mkdir(parents=True, exist_ok=True)

        # Rewrite the copied pack's mesh urls (read → mutate → write).
        try:
            pack_data = json.loads(src_pack.read_text(encoding="utf-8"))
            _rewrite_pack_mesh_urls(pack_data, pack_dir_rel, base_no_slash)
            _write_json(dst_pack, pack_data)
        except Exception:
            # Fall back to a verbatim copy rather than dropping the pack entirely.
            shutil.copy2(src_pack, dst_pack)

        # Copy the .meta.json sidecar (no mesh urls → verbatim) next to the pack.
        src_meta = src_pack.with_name(src_pack.name.replace(".pack.json", ".meta.json"))
        if src_meta.is_file():
            shutil.copy2(src_meta, dst_pack.with_name(src_meta.name))

        # Copy the sibling meshes/ dir preserving the studies/<name>/viz/3d path.
        src_meshes = src_pack.parent / "meshes"
        if src_meshes.is_dir():
            dst_meshes = dst_pack.parent / "meshes"
            if dst_meshes.exists():
                shutil.rmtree(dst_meshes)
            shutil.copytree(str(src_meshes), str(dst_meshes))


def _export_simularium_trajectories(ws_root: Path, out_dir: Path) -> None:
    """Export the Simularium Viewer tool's assets into the static bundle so the
    read-only site can open trajectories:

      - ``simularium-viewer.html`` at the bundle root (the bundled player; it
        resolves an absolute ``?traj=`` path relative to its own dir, so it works
        under any hosting sub-path).
      - each study's ``*.simularium`` trajectory copied verbatim, preserving its
        workspace-relative path (the same path baked into analysis-tools.json).

    The viewer is bundled **only when at least one study ships a ``*.simularium``
    trajectory**. A workspace that never produces spatial trajectories gets no
    player (it would be an orphan: nothing links to it, and it misleads a reader
    into expecting 3D data that isn't there).
    """
    from vivarium_workbench.lib.static_serving import STATIC_DIR
    from viva_core.analysis_tools_simularium import (
        studies_with_simularium)

    studies = list(studies_with_simularium(ws_root))
    if not studies:
        return

    viewer_src = STATIC_DIR / "simularium-viewer.html"
    if viewer_src.is_file():
        shutil.copy2(viewer_src, out_dir / "simularium-viewer.html")

    for s in studies:
        for t in s.get("trajectories") or []:
            rel = str(t.get("url") or "").lstrip("/")
            if not rel:
                continue
            src = ws_root / rel
            if not src.is_file():
                continue
            dst = out_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def _export_analysis_viewers(ws_root: Path, out_dir: Path) -> None:
    """Snapshot the Analyses-page analysis viewers into the static bundle.

    Mirrors the live ``/api/analysis-viewers`` endpoint (repo-contributed
    ``workbench_viewers`` modules) so the read-only dashboard ADVERTISES which
    viewers exist instead of fetching a missing endpoint and throwing a JSON
    SyntaxError. The payload is the public, launch-callable-free viewer shape;
    viewers whose targets carry an external ``href`` (e.g. a publicly hosted 3D
    viewer) stay clickable in the snapshot, while launch-only viewers (PTools)
    render as "available in the live workbench". Best-effort: an unavailable
    worker yields an empty list, never a crash.
    """
    try:
        from vivarium_workbench.lib import analysis_viewers as _av
        viewers = _av.viewers_public(ws_root)
    except Exception:
        viewers = []
    api_dir = out_dir / "api"
    api_dir.mkdir(parents=True, exist_ok=True)
    _write_json(api_dir / "analysis-viewers.json", {"viewers": viewers})


def _export_analysis_tools(ws_root: Path, out_dir: Path) -> None:
    """Snapshot the tools-first Analysis Tools tab into the static bundle.

    Mirrors the live ``/api/analysis-tools`` endpoint (built-in tools +
    external viewers, each capability-matched to runs/studies) so the
    read-only dashboard advertises the same tools instead of fetching a
    missing endpoint. Best-effort: an unavailable worker yields an empty
    list, never a crash.
    """
    try:
        from vivarium_workbench.lib.analysis_tools import build_analysis_tools
        tools = build_analysis_tools(ws_root)
    except Exception:
        tools = []
    api_dir = out_dir / "api"
    api_dir.mkdir(parents=True, exist_ok=True)
    _write_json(api_dir / "analysis-tools.json", {"tools": tools})


def _export_study_history(ws_root: Path, out_dir: Path, studies: list) -> None:
    """Bake each study's read-only history (Project A) into the static bundle.

    Writes ``api/study-history/<slug>.json`` = the merged timeline from
    ``lib.study_history.study_history`` PLUS a ``versions`` map (the study.yaml
    text at each commit) and a ``diffs`` map (unified diff vs the previous
    commit), so the snapshot History tab can view-and-diff the study record
    offline without a live git backend. study.yaml only — composite bodies are
    left to the live tab. Degrades to empty ``versions``/``diffs`` on a non-git
    workspace. One study's failure never aborts the publish.
    """
    from vivarium_workbench.lib.study_history import (
        study_history,
        study_text_diff,
        study_tracked_paths,
        study_version_at,
    )
    api_dir = Path(out_dir) / "api" / "study-history"
    api_dir.mkdir(parents=True, exist_ok=True)
    for slug in studies:
        try:
            payload = study_history(ws_root, slug)
            versions: dict = {}
            diffs: dict = {}
            if payload.get("git_available"):
                tracked = study_tracked_paths(ws_root, slug)
                yaml_path = next(
                    (p for p in tracked if p.endswith("study.yaml")), None)
                commits = [e for e in payload["entries"] if e["kind"] == "commit"]
                if yaml_path:
                    for i, c in enumerate(commits):  # newest-first
                        sha = c["sha"]
                        if yaml_path not in c.get("touched", []):
                            continue
                        text = study_version_at(ws_root, slug, sha, yaml_path)
                        if text is not None:
                            versions[sha] = text
                        prev = commits[i + 1]["sha"] if i + 1 < len(commits) else None
                        if prev:
                            diffs[sha] = study_text_diff(
                                ws_root, slug, prev, sha, yaml_path)
            payload["versions"] = versions
            payload["diffs"] = diffs
            _write_json(api_dir / f"{slug}.json", payload)
        except Exception as exc:  # noqa: BLE001 — never abort a publish on one study
            print(f"  warn: study-history export failed for {slug!r}: {exc}")
            continue


def _mark_view_only(entries: list) -> list:
    """Add the additive ``view_only`` flag to each snapshot manifest entry: True when the
    plugin declares ``registry:run`` (needs a live backend), so the offline loader degrades
    its live actions."""
    return [{**e, "view_only": "registry:run" in (e.get("capabilities") or [])}
            for e in entries]


def _export_plugins(ws_root: Path, out_dir: Path) -> None:
    """Snapshot the plugin manifest, each plugin's static assets and the viewers-bridge GET
    payload so published sites keep the plugin rows offline.

    Writes ``api/plugins/manifest.json`` (the live manifest builder's output, plus
    ``view_only``), ``plugins/<name>/...`` (each plugin's static dir) and the viewers-bridge
    GET payloads ``api/plugins/viewers-bridge/{viewers,saved-visualizations}.json`` (the
    viewer list the ``viewer_rows`` surface renders, and the saved 3D packs its run picker
    lists), via the same lib functions the bridge routes call. Fail-soft: no plugins -> ``[]``.

    It also honours each plugin's own ``SnapshotSpec`` (``reg.snapshot``): bakes its GET
    routes to ``api/plugins/<name>/<path>.json``, copies the workspace files its routes
    reference (``asset_globs``), and stages any ``contributed-viewer/<pkg>/`` bundle its
    panels embed — so a plugin's panels keep working with no live backend.
    """
    from fastapi import FastAPI
    from vivarium_workbench.plugins.loader import build_manifest, load_plugins

    app = FastAPI()
    try:
        contribs = load_plugins(app, ws_root)
    except Exception:
        contribs = []
    manifest = _mark_view_only(build_manifest(contribs))
    plugins_api = out_dir / "api" / "plugins"
    plugins_api.mkdir(parents=True, exist_ok=True)
    _write_json(plugins_api / "manifest.json", manifest)

    # Bake the Catalog → Plugins ledger (GET /api/plugins-catalog) so the
    # read-only bundle can list plugins offline instead of showing
    # "Plugin catalog unavailable." Fail-soft: an unreachable ledger → empty list.
    try:
        from vivarium_workbench.lib.plugins_catalog_views import plugins_catalog

        body, _status = plugins_catalog(ws_root)
        _write_json(out_dir / "api" / "plugins-catalog.json", body)
    except Exception:
        _write_json(out_dir / "api" / "plugins-catalog.json", {"plugins": []})

    for c in contribs:
        if c.static_dir and Path(c.static_dir).is_dir():
            dst = out_dir / "plugins" / c.name
            shutil.copytree(c.static_dir, dst, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    def _safe(fn, default):
        try:
            return fn()
        except Exception:
            return default

    if any(c.name == "viewers-bridge" for c in contribs):
        from vivarium_workbench.lib import analysis_viewers, saved_visualizations
        bridge = plugins_api / "viewers-bridge"
        bridge.mkdir(parents=True, exist_ok=True)

        viewers = _safe(lambda: analysis_viewers.viewers_public(ws_root), [])
        _write_json(bridge / "viewers.json", viewers)
        # A "launcher" viewer opens a static href (e.g. /studies/<s>/viz/atlas/index.html) that
        # the published frontend loads directly (there is no live /launch offline). Stage the
        # whole directory that holds each such href — not just the entry HTML — so the viewer's
        # own viewer.js + data files load offline too.
        _staged_viewer_dirs: set[str] = set()
        for _v in (viewers or []):
            for _t in (_v.get("targets") or []):
                _href = (_t or {}).get("href") or ""
                if not _href.startswith("/") or _href.startswith(("/api/", "//")):
                    continue
                _rel_dir = _href.lstrip("/").rsplit("/", 1)[0]
                if not _rel_dir or ".." in _rel_dir.split("/") or _rel_dir in _staged_viewer_dirs:
                    continue
                _src_dir = ws_root / _rel_dir
                if _src_dir.is_dir():
                    shutil.copytree(_src_dir, out_dir / _rel_dir, dirs_exist_ok=True,
                                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                    _staged_viewer_dirs.add(_rel_dir)
        # The 3D (bundle) viewer's run picker lists these saved packs; snapshot them so a
        # published bundle can still browse saved runs offline.
        _write_json(bridge / "saved-visualizations.json",
                    _safe(lambda: saved_visualizations.build_saved_visualizations(ws_root),
                          {"saved": [], "report_cards": []}))

    # Each plugin's own offline-snapshot declaration (SnapshotSpec via reg.snapshot):
    # bake its GET routes, stage the workspace data they reference, and stage any
    # contributed-viewer bundle its panels embed — so plugin panels keep working offline.
    for c in contribs:
        snap = getattr(c, "snapshot", None)
        if snap is None:
            continue
        for path, reader in (snap.routes or {}).items():
            data = _safe(lambda r=reader: r(ws_root), None)
            if data is None:
                continue
            dst = plugins_api / c.name / (path.lstrip("/") + ".json")
            dst.parent.mkdir(parents=True, exist_ok=True)
            _write_json(dst, data)
        for pattern in (snap.asset_globs or []):
            for src in _safe(lambda p=pattern: list(ws_root.glob(p)), []):
                if not src.is_file():
                    continue
                rel = src.relative_to(ws_root)
                asset_dst = out_dir / rel
                asset_dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, asset_dst)
        for pkg in (snap.viewer_packages or []):
            from vivarium_workbench.lib import saved_visualizations
            vdir = _safe(lambda p=pkg: saved_visualizations.contributed_viewer_bundle_dir(p), None)
            if vdir and Path(vdir).is_dir():
                shutil.copytree(vdir, out_dir / "contributed-viewer" / pkg, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def _set_snapshot_config(
    html: str,
    interactive_url: str = "",
    base_path: str = "",
    inputs_download_base: str = "",
    provenance: dict | None = None,
    compose_api_url: str = "",
    recent_runs: dict | None = None,
) -> str:
    """Swap the ``__DASH_CONFIG__`` mode from *local-server* to *snapshot*.

    Optionally injects:
    - ``interactiveUrl`` — so the snapshot banner can link to the interactive
      version (``--interactive-url`` CLI arg).
    - ``basePath`` — URL prefix for subpath hosting so ``data-source.js`` can
      resolve ``/api/*.json`` paths correctly when the bundle is served under a
      non-root path (``--base-path`` CLI arg).  Only injected when non-empty.
    - ``inputsDownloadBase`` — GitHub ``raw`` base URL for expert-doc / dataset
      downloads. Input binaries aren't staged in the bundle, so the frontend
      links them to the committed source-repo file instead of a bundle-relative
      path that 404s on GitHub Pages (see :func:`_inputs_download_base`). Only
      injected when non-empty.
    - ``provenance`` — the source repo/commit/branch/lockfile + build time, so
      the read-only Source panel can show a reproducibility card (GitHub link,
      commit sha, `sync` command) even with no live backend. Only injected when
      non-empty.
    - ``composeApiUrl`` — the compose-api a study's Re-run link opens
      (``static/rerun-link.js``; docs/published-study.md). Only injected when non-empty.
    - ``recentRuns`` — ``{collection}`` for the live recent-runs panel, injected
      only when the bundle is published ``--with-runner-db``. The panel
      (``static/recent-runs.js``) reads the runner's ``requests/`` collection from
      the artifact ``db`` when one is present, and is a no-op otherwise. The ``db``
      itself is declared on the artifact at publish time (the bundle's
      ``capabilities.json``) — see docs/published-study.md. Only injected when non-empty.
    """
    import json as _json

    def _js(value):
        # JSON for an inline <script>: `<` as \u003c so a value holding `</script>` cannot end the element
        return _json.dumps(value).replace("<", "\\u003c")

    config_js = 'window.__DASH_CONFIG__ = { mode: "snapshot"'
    if interactive_url:
        config_js += ', interactiveUrl: ' + _js(interactive_url)
    if base_path:
        config_js += ', basePath: ' + _js(base_path)
    if inputs_download_base:
        config_js += ', inputsDownloadBase: ' + _js(inputs_download_base)
    if provenance:
        prov = {k: v for k, v in provenance.items() if v}
        if prov:
            config_js += ', provenance: ' + _js(prov)
    if compose_api_url:
        config_js += ', composeApiUrl: ' + _js(compose_api_url)
    if recent_runs:
        config_js += ', recentRuns: ' + _js(recent_runs)
    config_js += ' };'
    return html.replace(
        'window.__DASH_CONFIG__ = { mode: "local-server" };',
        config_js,
    )


def _snapshot_provenance(ws_root: Path) -> dict:
    """Assemble the reproducibility facts surfaced in the published Source panel:
    repo slug + GitHub URLs, commit sha (+ commit page URL), branch, uv.lock
    hash, and the build timestamp. Tolerates non-git / partial workspaces —
    every field is best-effort and omitted when unknown (see
    :func:`_set_snapshot_config`, which drops empty values)."""
    from datetime import datetime, timezone

    commit, remote, branch = _git_info(ws_root)
    try:
        from vivarium_workbench.lib.report import _detect_github_repo
        slug = _detect_github_repo(ws_root) or ""
    except Exception:  # noqa: BLE001
        slug = ""
    repo_url = f"https://github.com/{slug}" if slug else (remote or "")
    commit = commit or ""
    commit_url = f"{repo_url}/commit/{commit}" if (repo_url and commit and slug) else ""
    try:
        from vivarium_workbench.lib.provenance_manifest import lockfile_hash
        lockfile = lockfile_hash(ws_root) or ""
    except Exception:  # noqa: BLE001
        lockfile = ""
    return {
        "repo_slug": slug,
        "repo_url": repo_url,
        "commit": commit,
        "commit_url": commit_url,
        "branch": branch or "",
        "lockfile": lockfile,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }


def _render_home_html(ws_root: Path, *, hub_shell: bool = False) -> str:
    """Render the home SPA shell from ``index.html.j2`` with a minimal context.

    All dynamic content (investigations list, registry, datasets …) is loaded
    by JS at runtime via ``DataSource.loadWorkspace()``; the template only
    needs scalar branding variables.

    ``hub_shell`` renders the template's hub-shell variant: ``__DASH_CONFIG__``
    is chosen from the URL (``?ws=``/``?data=``/``?api=``) at runtime instead of
    being baked, so one hosted frontend renders any workspace. Used by
    :func:`build_shell` for the vivaworkbench.org hub; never set for a
    per-workspace bundle (whose config is baked by :func:`_set_snapshot_config`).
    """
    import yaml
    import jinja2
    from jinja2 import select_autoescape
    from vivarium_workbench.lib.static_serving import TEMPLATES_DIR

    ws: dict = {}
    wf = ws_root / "workspace.yaml"
    if wf.exists():
        try:
            ws = yaml.safe_load(wf.read_text(encoding="utf-8")) or {}
        except Exception:
            ws = {}

    dash_cfg = ws.get("dashboard") or {}
    if not isinstance(dash_cfg, dict):
        dash_cfg = {}

    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
        keep_trailing_newline=True,
    )
    # GitHub repository this workspace is associated with (from `git remote
    # origin`) — rendered as a link in the rail header (live + published).
    try:
        from vivarium_workbench.lib.report import _detect_github_repo
        _repo_slug = _detect_github_repo(ws_root)
    except Exception:
        _repo_slug = None

    # Current branch — shown in the rail repo+branch chip (published site).
    try:
        import subprocess
        _branch = subprocess.run(
            ["git", "-C", str(ws_root), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
    except Exception:
        _branch = ""

    # Per-workspace rail identity (same as the live server): an optional avatar
    # (workspace.yaml `avatar:`/`icon:`; a workspace-relative path is inlined as a
    # data URI so it survives in the static bundle) and the home the name links to.
    _ws_avatar = str(ws.get("avatar") or ws.get("icon") or "").strip()
    if _ws_avatar and not _ws_avatar.lower().startswith(("http://", "https://", "data:")):
        try:
            from vivarium_workbench.lib.report import _inline_avatar_data_uri
            _ws_avatar = _inline_avatar_data_uri(ws_root, _ws_avatar)
        except Exception:
            _ws_avatar = ""
    _ws_home = str(ws.get("homepage") or "").strip() or (
        f"https://github.com/{_repo_slug}" if _repo_slug else "")

    tpl = env.get_template("index.html.j2")
    return tpl.render(
        hub_shell=hub_shell,
        workspace_name=ws.get("name", "Vivarium Workbench" if hub_shell else ws_root.name),
        workspace_branch=_branch,
        repo_url=(f"https://github.com/{_repo_slug}" if _repo_slug else ""),
        workspace_avatar=_ws_avatar,
        workspace_home=_ws_home,
        dashboard_name=dash_cfg.get("name", ""),
        dashboard_logo="assets/vivarium-logo.png",
        active_investigation_name="",
        asset_version="",
        owner_login="",
        owner_name="",
        owner_email="",
        owner_avatar_url="",
        owner_html_url="",
        owner_initials="",
        owner_source="",
        upstream_repo="",
    )


# ---------------------------------------------------------------------------
# Core builder
# ---------------------------------------------------------------------------

# Nested static subdirs that the file-only asset loops skip but the bundle needs.
# vendor/ holds the vendored KaTeX (css/js/fonts) the offline report typesets with.
_VENDORED_STATIC_SUBDIRS = ("vendor",)


def _copy_vendored_static_subdirs(assets_dir) -> None:
    """Ship the allowlisted nested static subdirs (``vendor/``) into the bundle.

    The main asset copy loops take flat ``static/`` files only; these nested asset
    trees (the vendored KaTeX) must be copied recursively or the published bundle
    404s on ``assets/vendor/katex/*`` and math renders as literal ``$…$`` offline.
    """
    from vivarium_workbench.lib.static_serving import STATIC_DIR
    for name in _VENDORED_STATIC_SUBDIRS:
        d = STATIC_DIR / name
        if d.is_dir():
            shutil.copytree(d, Path(assets_dir) / name, dirs_exist_ok=True)


def build_shell(out_dir, *, base_path: str = "/app") -> dict:
    """Build the **hub shell**: the frontend assets + a workspace-agnostic
    ``index.html`` whose ``__DASH_CONFIG__`` is chosen from the URL at runtime.

    This is the single always-latest frontend for the vivaworkbench.org hub —
    hosted once and pointed at any workspace's data by URL param
    (``?ws=<name>`` → ``https://<name>.vivaworkbench.org``, ``?data=<url>``, or
    ``?api=<url>`` for a live backend). It carries NO workspace data (no
    ``api/``, no per-study shells, no ``snapshot.json``): the data comes from
    whichever source the URL selects, fetched cross-origin at runtime.

    ``base_path`` is the URL path the shell is served under (default ``/app`` —
    the hub deploys it at ``vivaworkbench.org/app/``). Its ``/assets/`` and
    ``/bigraph-loom/`` refs are prefixed with it so they resolve from that
    subdirectory rather than the domain root. It does NOT affect the data source
    (``/api/…`` is prefixed at runtime by ``data-source.js`` from the URL param).
    Pass ``""`` to serve the shell at the domain root.

    Returns a small summary dict (``{shell, assets, files}``).
    """
    import shutil
    from vivarium_workbench.lib.static_serving import STATIC_DIR

    base_path = _normalize_base_path(base_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Copy the bundled static assets → <out>/assets/ (same set a bundle ships).
    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    n_assets = 0
    for src in STATIC_DIR.iterdir():
        if src.is_file():
            shutil.copy2(src, assets_dir / src.name)
            n_assets += 1
    _copy_vendored_static_subdirs(assets_dir)

    # 2. Copy the bigraph-loom dist (read-only Explorer), best-effort — the shell
    #    is still useful without it, exactly as a bundle is.
    try:
        from vivarium_workbench.loom_assets import asset_dir as _loom_asset_dir
        loom_src = Path(_loom_asset_dir())
        if not loom_src.is_dir():
            raise FileNotFoundError(loom_src)
        loom_dst = out_dir / "bigraph-loom"
        if loom_dst.exists():
            shutil.rmtree(loom_dst)
        shutil.copytree(str(loom_src), str(loom_dst))
    except Exception as exc:  # noqa: BLE001 — optional Explorer, never fatal
        print(f"  warn: loom _dist not found — did you run scripts/build_loom.sh? ({exc})")

    # 3. Render the hub-shell index.html (URL-param __DASH_CONFIG__; no baked
    #    workspace). _normalize_asset_urls rewrites refs to root-absolute
    #    /assets/… ; _apply_base_path then prefixes base_path so they resolve from
    #    the shell's own subdirectory (e.g. /app/assets/…) instead of the domain
    #    root — the same two-step the per-workspace bundle uses.
    html = _render_home_html(out_dir, hub_shell=True)
    html = _normalize_asset_urls(html)
    html = _apply_base_path(html, base_path)
    html = _shell_host(html, base_path)
    (out_dir / "index.html").write_text(html, encoding="utf-8")

    return {
        "shell": str(out_dir / "index.html"),
        "assets": str(assets_dir),
        "files": n_assets + 1,
    }


def _read_frozen(ws_root, name):
    # FrozenModeViolation is a BaseException: it escapes the per-builder
    # ``except Exception`` fallbacks below, so a missing/corrupt snapshot
    # refuses the publish instead of silently emitting a blank bundle.
    from viva_core.frozen import read_frozen
    return read_frozen(ws_root, name)


def build_bundle(
    ws_root,
    out_dir,
    *,
    interactive_url: str = "",
    base_path: str = "",
    relative: bool = False,
    strict: bool = False,
    compose_api_url: str = "",
    with_runner_db: bool = False,
    frozen: bool = False,
) -> dict:
    """Export the workspace at *ws_root* into a static bundle at *out_dir*.

    Returns a summary dict::

        {"investigations": [...], "studies": [...], "out": "<out_dir>"}

    JSON parity guarantee: each ``api/study/<slug>.json`` file is byte-for-byte
    identical to ``GET /api/study/<slug>`` (modulo key ordering), because both
    use ``lib.study_spec.load_study_detail_spec`` + ``lib.json_serialize._json_default``.

    Args:
        interactive_url: Optional URL injected into the snapshot banner's
            "Open interactive version" link.  Pass via ``--interactive-url`` CLI.
        base_path: URL prefix for subpath hosting (e.g. ``/v2ecoli/dashboard``).
            When set, every root-absolute ``/assets/`` and ``/bigraph-loom/``
            URL in the rendered shells is prefixed with this value, and
            ``basePath`` is injected into ``__DASH_CONFIG__`` so that
            ``data-source.js`` resolves ``/api/*.json`` URLs correctly.
            Pass via ``--base-path`` CLI.  Default ``""`` keeps root-absolute
            (domain-root) behavior unchanged.
        relative: When True (``--relative`` CLI), emit PAGE-RELATIVE references so
            the bundle is self-contained under ANY path prefix (a Claude artifact,
            a GitHub Pages project site, an S3 prefix) — not just the domain root.
            The bundle is built with ``base_path="."`` and then post-processed by
            :func:`_relativize_bundle`, which rewrites each page's root-absolute
            references (under :data:`_RELATIVE_ROOTS`) to ``../``-depth-relative
            ones and sets ``basePath`` to the page-relative prefix. Additive and
            mutually exclusive with a non-empty ``base_path``.
        compose_api_url: The compose-api a study page's Re-run link opens
            (docs/published-study.md). The CLI passes the named backend
            (``VIVARIUM_WORKBENCH_BACKEND_BASE_URL``), as ``--make-runs-public`` does.
        with_runner_db: When True (``--with-runner-db`` CLI), wire the bundle for
            the live "Recent runs" panel: inject ``recentRuns: {collection}`` into
            the home page's ``__DASH_CONFIG__`` and ship a bundle-root
            ``capabilities.json`` declaring the runner's ``db``. The panel reads
            the runner's ``requests/`` collection when the bundle is hosted as an
            artifact that has that ``db``, and is a hidden no-op otherwise.
            Default ``False`` leaves a plain publish byte-for-byte unchanged.
    """
    from viva_core._root import set_workspace_root

    ws_root = Path(ws_root)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ``--relative`` builds the bundle with ``base_path="."`` (so every shell
    # carries a ``/./assets/…`` ref and ``basePath: "/."``) and then rewrites
    # those to page-relative in the post-pass below. A caller must not combine it
    # with an explicit non-empty ``base_path`` — the two are different hosting
    # models (any-prefix vs one fixed prefix).
    if relative:
        if base_path:
            raise ValueError("relative=True cannot be combined with a non-empty base_path")
        base_path = "."
    base_path = _normalize_base_path(base_path)

    # Point the global workspace root at ws_root so any lib fn that still reads
    # the global (rather than taking ws_root explicitly) resolves against the
    # right workspace.
    # Resolve symlinks: WorkspacePaths resolves its root internally, so viz
    # discovery's ``html_file.relative_to(ws_root)`` raises (and silently drops
    # that study's figures) if the root is left unresolved while the globbed
    # paths come back resolved — e.g. a ws_root under /tmp (-> /private/tmp on
    # macOS) or any symlinked parent.
    set_workspace_root(ws_root.resolve())
    if frozen:
        # Backstop: a frozen publish must never spawn the env-worker. Any site
        # that misses a ``if frozen`` skip raises FrozenModeViolation here.
        from vivarium_workbench.lib import env_worker_pool as _ewp
        _ewp.forbid_pool("publish --frozen")
    try:
        summary = _do_build(
            ws_root, out_dir,
            interactive_url=interactive_url,
            base_path=base_path,
            strict=strict,
            compose_api_url=compose_api_url,
            with_runner_db=with_runner_db,
            frozen=frozen,
        )
    finally:
        if frozen:
            _ewp.allow_pool()
    if relative:
        n = _relativize_bundle(out_dir)
        print(f"  relative: rewrote {n} page(s) to page-relative asset paths")
    return summary


def _do_build(
    ws_root: Path,
    out_dir: Path,
    *,
    interactive_url: str = "",
    base_path: str = "",
    strict: bool = False,
    compose_api_url: str = "",
    with_runner_db: bool = False,
    frozen: bool = False,
) -> dict:
    """Internal build routine — reads the workspace at ws_root via lib fns."""
    from vivarium_workbench.lib.static_serving import STATIC_DIR
    from vivarium_workbench.lib.study_spec import load_study_detail_spec as _study_detail_spec
    from vivarium_workbench.lib.study_charts import build_study_charts_payload
    from vivarium_workbench.lib.study_native_gallery import build_study_native_gallery
    from vivarium_workbench.lib.system_info import build_workspace_home
    from vivarium_workbench.lib.study_page import render_study_detail_html
    from vivarium_workbench.lib.investigation_status import (
        build_iset_summary, study_run_slugs,
    )
    from vivarium_workbench.lib.report_views import build_inputs, build_iset_detail
    from vivarium_workbench.lib.catalog import build_catalog
    from viva_core.structured_resources import load_structured_resources
    from vivarium_workbench.lib.audit_views import build_audit as _build_audit
    from viva_core.composite_lookup import composites_data
    from vivarium_workbench.lib.composite_resolve import resolve_composite
    from vivarium_workbench.lib.registry import build_registry
    from vivarium_workbench.lib.data_sources import enumerate_data_sources
    from vivarium_workbench.lib.investigations_index import build_investigations
    from vivarium_workbench.lib.simulations_index import build_simulations_data
    from vivarium_workbench.lib.visualization_classes import list_visualization_classes
    from viva_core.workspace_paths import WorkspacePaths

    # runs-presence check for the investigation-summaries builder (mirrors the
    # retired server._build_iset_summary_for_test shim).
    _run_slugs = study_run_slugs(ws_root)

    def _study_has_runs(slug, spec):
        return slug in _run_slugs or bool((spec or {}).get("runs"))

    wp = WorkspacePaths.load(ws_root)

    # ------------------------------------------------------------------
    # 1. Enumerate investigations and studies
    # ------------------------------------------------------------------
    investigations: list[str] = []
    inv_root = wp.investigations
    if inv_root.is_dir():
        for inv_dir in sorted(
            d for d in inv_root.iterdir()
            if d.is_dir() and (d / "investigation.yaml").is_file()
        ):
            investigations.append(inv_dir.name)

    studies: list[str] = [s.name for s in wp.iter_study_dirs()]

    # snapshot.json is planned up front (docs/published-study.md): an invalid publish.yaml, or re-run files that are not
    # committed, refuse the publish before anything is built, and a snapshot.json an earlier publish left in out_dir is
    # removed so it cannot sit beside a bundle that was never finished.
    from vivarium_workbench.lib.published_study import SNAPSHOT_FILE, plan_snapshot, write_snapshot
    provenance = _snapshot_provenance(ws_root)
    snapshot_plan = plan_snapshot(wp, provenance, studies)
    (out_dir / SNAPSHOT_FILE).unlink(missing_ok=True)
    if snapshot_plan.files and not compose_api_url:
        print("  warn: the snapshot has re-run units but no backend is named (VIVARIUM_WORKBENCH_BACKEND_BASE_URL), "
              "so the study pages will not offer a Re-run link")

    # manifest.json — the "Run this workspace locally" sync handoff. The exact
    # dict GET /api/source/manifest returns (lib.provenance_manifest.build_manifest),
    # written at the bundle ROOT so a reader of the published read-only site can
    #   vwb sync <bundle-url>/manifest.json
    # to clone + fidelity-pin this exact workspace onto their own machine and run
    # the full interactive workbench there (docs/published-study.md, "Run locally").
    try:
        from vivarium_workbench.lib.provenance_manifest import build_manifest
        _write_json(out_dir / "manifest.json", build_manifest(ws_root))
    except Exception as exc:  # noqa: BLE001 — a missing manifest must never abort the publish
        print(f"  warn: manifest.json not written ({exc}); the 'Run locally' handoff will be unavailable")

    # hub.json — owner-authored metadata for the vivaworkbench.org directory card
    # (workspace.yaml `hub:` block). Written at the bundle ROOT so the directory
    # builder can fetch <bundle>/hub.json. Absent when the workspace has no `hub:` block.
    _write_hub_json(ws_root, out_dir)

    # ------------------------------------------------------------------
    # 2. Write per-resource API JSON files
    # ------------------------------------------------------------------
    api_dir = out_dir / "api"
    (api_dir / "investigation").mkdir(parents=True, exist_ok=True)
    (api_dir / "study").mkdir(parents=True, exist_ok=True)
    (api_dir / "inputs").mkdir(parents=True, exist_ok=True)

    # api/workspace.json
    _write_json(api_dir / "workspace.json", build_workspace_home(ws_root))

    # api/investigation-summaries.json — investigations list (GET /api/investigation-summaries)
    _write_json(api_dir / "investigation-summaries.json",
                {"investigations": build_iset_summary(ws_root, study_has_runs=_study_has_runs)})

    # api/inputs/_global.json — global/shared inputs (GET /api/inputs with no slug)
    try:
        global_inputs = build_inputs(ws_root, "")
    except Exception:
        global_inputs = {}
    _write_json(api_dir / "inputs" / "_global.json", global_inputs)

    # api/inputs/<inv>.json — per-investigation inputs (GET /api/inputs?investigation=<slug>)
    for inv_name in investigations:
        try:
            payload = build_inputs(ws_root, inv_name)
        except Exception:
            payload = {}
        _write_json(api_dir / "inputs" / f"{inv_name}.json", payload)

    # api/argument-overlay/<inv>.json — the RFC-0005 argument/narrative projection
    # (claims, edges, narrative, gaps, gates, decisions) so the published read-only
    # bundle's Findings (claims + narrative) / Plan / Decisions tabs match the live app.
    # data-source.loadArgumentOverlay already resolves /api/argument-overlay/<slug>.json
    # in snapshot mode; a graceful empty payload when the derivation layer is absent.
    (api_dir / "argument-overlay").mkdir(parents=True, exist_ok=True)
    from vivarium_workbench.lib.investigation_graph_views import build_argument_overlay
    for inv_name in investigations:
        try:
            body, _ = build_argument_overlay(ws_root, inv_name)
        except Exception:  # noqa: BLE001 — never fail the publish on one investigation
            body = {"investigation": inv_name, "claims": {}, "edges": [],
                    "narrative": {"units": [], "limitations": [], "open_questions": []},
                    "gaps": [], "gates": [], "decisions": [], "available": False}
        _write_json(api_dir / "argument-overlay" / f"{inv_name}.json", body)

    # api/needs-attention/<inv>.json — the deterministic, code-computed (AI-free)
    # needs-attention scan {investigation, items, summary} so the published
    # read-only bundle's "Needs attention" tab shows the real scan instead of
    # hanging on "Scanning…". The live tab hits GET /api/needs-attention?
    # investigation=<slug> (a query-param route with no .json in a bundle);
    # data-source.loadNeedsAttention resolves /api/needs-attention/<slug>.json in
    # snapshot mode. A graceful empty payload when the scan is unavailable.
    (api_dir / "needs-attention").mkdir(parents=True, exist_ok=True)
    from vivarium_workbench.lib.report_views import build_needs_attention
    for inv_name in investigations:
        try:
            na_body, _ = build_needs_attention(ws_root, investigation=inv_name)
        except Exception:  # noqa: BLE001 — never fail the publish on one investigation
            na_body = {"investigation": inv_name, "items": [],
                       "summary": {"by_severity": {}, "by_kind": {}, "total": 0}}
        _write_json(api_dir / "needs-attention" / f"{inv_name}.json", na_body)

    # api/study-completeness/<inv>.json + the WARN/REFUSE gate. The study-
    # completeness gate flags a study that LOOKS done but is inconsistent
    # (claims done with no runs; completed but verdict pending; declares a
    # composite that doesn't resolve). The engine owns rules 1-2 (lint findings);
    # this computes rule 3 (unresolvable composite) and bakes the combined per-
    # investigation signal so the published investigation page can render a
    # banner. Always a loud WARN (summary + GitHub Actions ::warning:: lines);
    # under --strict / VIVARIUM_WORKBENCH_PUBLISH_STRICT it REFUSES the publish
    # (raised at the end of the build, so the bundle is fully built for
    # inspection but the CLI exits non-zero and the deploy step is skipped).
    _completeness_strict_violation = None
    try:
        from vivarium_workbench.lib import study_completeness as _sc
        _sc_result = _sc.collect(ws_root)
        (api_dir / "study-completeness").mkdir(parents=True, exist_ok=True)
        _by_inv = _sc_result.get("by_investigation", {})
        for inv_name in investigations:
            _write_json(
                api_dir / "study-completeness" / f"{inv_name}.json",
                {"investigation": inv_name, "findings": _by_inv.get(inv_name, [])},
            )
        for _line in _sc.summary_lines(_sc_result):
            print(f"  {_line}")
        for _ann in _sc.ci_annotations(_sc_result):
            print(_ann)
        if _sc_result.get("total", 0) and _sc.is_strict(strict):
            _completeness_strict_violation = _sc_result
    except Exception as exc:  # noqa: BLE001 — gate is best-effort; never crash the build on it
        print(f"  warn: study-completeness gate failed: {exc}")

    # reports/investigation-<slug>.html — pre-rendered investigation reports. In
    # the live app these come from GET /api/investigation-report/<slug>; in the
    # static bundle (no server) the ↓ report button opens these files. Figures +
    # data are inlined, so no base-path rewrite is needed. Because the bundle also
    # ships the loom (bigraph-loom/) and composite-state snapshots (api/composite-
    # state/) beside the report, we pass `loom_embed` so the Model section renders
    # the REAL embedded loom (relative URLs from reports/ → ../bigraph-loom/ and
    # ../api/composite-state/); it self-falls-back to the inlined static topology
    # if a snapshot is missing. A malformed investigation is skipped, not fatal.
    from vivarium_workbench.lib.investigation_report import render_investigation_report
    reports_dir = out_dir / "reports"
    _loom_embed = {"loom": "../bigraph-loom/index.html", "state": "../api/composite-state/"}
    for inv_name in investigations:
        try:
            _rp = render_investigation_report(ws_root, inv_name, out_dir=reports_dir,
                                              loom_embed=_loom_embed)
        except Exception:
            continue
        # Also pre-bake the report PDF (headless Chromium) so the snapshot's
        # "PDF report" button downloads a REAL pdf — in a static bundle there's no
        # server to render it on demand, so without this the frontend silently
        # downgraded to the HTML (the "export → pdf gives an html" bug). Guarded:
        # if Playwright/Chromium isn't available at publish time we just skip the
        # pdf (the snapshot then falls back to the HTML), never aborting a publish.
        try:
            from vivarium_workbench.lib.investigation_report import render_report_pdf
            _pdf = render_report_pdf(_rp.read_text(encoding="utf-8"))
            (reports_dir / f"investigation-{inv_name}.pdf").write_bytes(_pdf)
        except Exception as _pe:  # noqa: BLE001 — pdf bake is best-effort
            print(f"  warn: report PDF bake skipped for {inv_name!r}: {_pe}")

    # api/catalog.json — curated module catalog (GET /api/catalog)
    try:
        catalog = _read_frozen(ws_root, "catalog") if frozen else build_catalog(ws_root)
    except Exception:
        catalog = {"modules": []}
    # A static snapshot has no live venv, so the build-time install-sync probe
    # (which can even time out importing a heavy package) is meaningless and
    # misleading here — strip the out-of-sync flags from the published catalog.
    for _m in catalog.get("modules") or []:
        if isinstance(_m, dict):
            _m.pop("out_of_sync", None)
            _m.pop("out_of_sync_reason", None)
    _write_json(api_dir / "catalog.json", catalog)

    # api/structured-resources.json — curated structured resources, if this
    # workspace ships a structured_resources vg_data manifest (GET
    # /api/structured-resources). Best-effort: a workspace with no manifest
    # publishes {"available": false}, so the read-only Resources tab stays
    # hidden in the bundle exactly as it does live.
    try:
        _sr = load_structured_resources(ws_root)
    except Exception:
        _sr = None
    if _sr:
        _write_json(api_dir / "structured-resources.json", {**_sr, "available": True})
    else:
        _write_json(api_dir / "structured-resources.json", {"available": False})

    # api/marketplace.json — the FULL viva ecosystem (GET /api/marketplace,
    # build_catalog(full=True)): every module including the ones NOT installed
    # here, so the read-only Registry's Repositories facet can show what's
    # available to install (browse-only in a snapshot — Install is suppressed
    # with the other authoring controls). Best-effort; falls back to the
    # installed-only catalog so the facet still renders if the federation scan
    # is unavailable at publish time.
    try:
        marketplace = _read_frozen(ws_root, "catalog-full") if frozen else build_catalog(ws_root, full=True)
    except Exception:
        marketplace = catalog
    for _m in (marketplace.get("modules") or []):
        if isinstance(_m, dict):
            _m.pop("out_of_sync", None)
            _m.pop("out_of_sync_reason", None)
    _write_json(api_dir / "marketplace.json", marketplace)

    # api/ecosystem-index.json — the viva-marketplace aggregated artifact index
    # (per-repo processes/steps/composites/studies/investigations). Lets the
    # published Registry surface artifacts from repos not installed here. Sourced
    # from the installed viva_catalog package; best-effort empty index if not.
    try:
        import viva_catalog  # noqa: PLC0415
        eco_index = viva_catalog.load_ecosystem_index()
    except Exception:  # noqa: BLE001
        eco_index = {"repos": []}
    _write_json(api_dir / "ecosystem-index.json", eco_index)

    # api/audit.json — read-only L0-L5 reproducibility audit (GET /api/audit).
    # Tolerant: build_audit never raises (returns a 200-shaped dict on error), so
    # the Audit tab works in the static bundle. Routed through the same
    # allow_nan=False writer; the audit emits only str/int/list so it's a no-op.
    try:
        if frozen:
            audit_body = _read_frozen(ws_root, "audit")
        else:
            audit_body, _ = _build_audit(ws_root)
    except Exception:
        audit_body = {"error": "audit unavailable", "studies": [], "investigations": []}
    _write_json(api_dir / "audit.json", audit_body)


    # api/composites.json — composite specs (GET /api/composites)
    # Written AFTER the composite-state loop so each entry can carry has_wiring.
    try:
        composites = _read_frozen(ws_root, "composites") if frozen else composites_data(ws_root)
    except Exception:
        composites = {"composites": []}

    # api/composite-state/<id>.json — pre-resolved composite state for loom ?static=1
    composite_state_dir = api_dir / "composite-state"
    composite_state_dir.mkdir(parents=True, exist_ok=True)
    # Optional committed overrides: a workspace can PRE-RESOLVE a heavy composite
    # once (e.g. the full baseline, whose generator needs the on-disk ParCa cache
    # and so can't resolve at publish time) and commit the state JSON under
    # reports/composite-state/<id>.json. When present it's used verbatim and the
    # composite is marked navigable (has_wiring=True), even if live resolution
    # would fail. The filename must match the composite id.
    committed_state_dir = ws_root / "reports" / "composite-state"
    exported_wiring: set[str] = set()
    for comp in (composites.get("composites") or []):
        cid = comp.get("id")
        if not cid:
            continue
        committed = committed_state_dir / f"{cid}.json"
        if committed.is_file():
            try:
                (composite_state_dir / f"{cid}.json").write_bytes(committed.read_bytes())
                exported_wiring.add(cid)
                continue  # committed override wins; skip live resolution
            except Exception:
                pass
        if frozen:
            continue  # frozen: no live resolve; degrade to has_wiring=False
        try:
            data = resolve_composite(ws_root, cid)
            if data is not None:
                # Attach each process/step node's ``doc`` (description) + structured
                # ``_contract`` (per-port meanings) so the read-only loom shows them
                # the same way the live Composite Explorer does. Routed through the
                # env worker with the composite ref so bare registry-name addresses
                # (``local:TumorCellProcess``) resolve against the workspace core.
                # Best-effort: on failure the undecorated state is still baked.
                try:
                    from vivarium_workbench.lib.process_docs import (
                        attach_process_docs_via_worker,
                    )
                    data = attach_process_docs_via_worker(ws_root, data, cid)
                except Exception:
                    pass
                # The write itself can also fail (e.g. a resolved state that
                # carries non-finite floats like inf/nan, which strict JSON
                # rejects).  Treat that the same as an unresolvable composite:
                # degrade gracefully and let has_wiring=False hide Explore.
                _write_json(composite_state_dir / f"{cid}.json", data)
                exported_wiring.add(cid)
        except Exception:
            pass

    # api/composite-resolve/<id>.json — the pre-resolved CARD payload (id / name /
    # parameters / processes / wiring) the Study Model tab renders its composite
    # card from. The live tab hits GET /api/composite-resolve?id=…; a read-only
    # snapshot has no such endpoint, so bake the default-overrides payload here
    # (study-detail.js fetches this file in snapshot mode). Without it the Model
    # tab shows "Could not resolve …" and no inline bigraph-loom card.
    from vivarium_workbench.lib.composite_resolve import resolve_composite_for_request
    composite_resolve_dir = api_dir / "composite-resolve"
    composite_resolve_dir.mkdir(parents=True, exist_ok=True)
    committed_resolve_dir = ws_root / "reports" / "composite-resolve"
    for comp in (composites.get("composites") or []):
        cid = comp.get("id")
        if not cid:
            continue
        # Honor a committed override first, mirroring composite-state above.
        committed_resolve = committed_resolve_dir / f"{cid}.json"
        if committed_resolve.is_file():
            try:
                (composite_resolve_dir / f"{cid}.json").write_bytes(committed_resolve.read_bytes())
                continue
            except Exception:
                pass
        # Skip LIVE resolution for a heavy composite the workspace already
        # pre-resolved (committed composite-state): resolving its card live runs
        # build_core, which for a ParCa-backed baseline rebuilds sim_data (minutes
        # -> publish timeout; the v2ecoli-parca processes orphaned at the job cap).
        # The committed composite-state already powers Explore; only the Model-tab
        # card degrades to "run in a live dashboard" for these. A workspace wanting
        # the full card commits reports/composite-resolve/<id>.json (handled above).
        if (committed_state_dir / f"{cid}.json").is_file():
            continue
        if frozen:
            continue  # frozen: committed-only, never resolve live
        try:
            payload = resolve_composite_for_request(ws_root, cid, {})
            if payload is not None:
                _write_json(composite_resolve_dir / f"{cid}.json", payload)
        except Exception:
            pass

    # api/composite-viz/<id>.json — a composite's baked run-visualization HTML
    # ({viz_path: {html}}), so the read-only loom can show the Plotly/movie a
    # Visualization step produces WITHOUT a live run. A live run renders these on
    # the fly (run_runner); a static bundle has no run data, so the workspace
    # bakes them once — running each composite through its own build_core and
    # capturing render_results — into ``reports/composite-viz/<id>.json`` (see the
    # workspace's bake script), and we copy them verbatim here. Purely additive:
    # absent → the loom just shows "run in a live dashboard" as before.
    committed_viz_dir = ws_root / "reports" / "composite-viz"
    if committed_viz_dir.is_dir():
        composite_viz_dir = api_dir / "composite-viz"
        composite_viz_dir.mkdir(parents=True, exist_ok=True)
        for baked in sorted(committed_viz_dir.glob("*.json")):
            try:
                (composite_viz_dir / baked.name).write_bytes(baked.read_bytes())
            except Exception:
                pass

    # Also publish any committed override whose filename is NOT a canonical
    # registry id — these are ALIAS forms a study.yaml references directly (e.g.
    # `...baseline.baseline.json` when discovery canonicalizes the id to
    # `...baseline`). The study-page loom pop-out builds its stateUrl from the
    # raw study ref, so the static file must exist under that exact name or it
    # 404s, even though the canonical state was already exported above.
    if committed_state_dir.is_dir():
        for override in sorted(committed_state_dir.glob("*.json")):
            alias = override.stem
            if alias in exported_wiring:
                continue
            try:
                (composite_state_dir / f"{alias}.json").write_bytes(override.read_bytes())
                exported_wiring.add(alias)
            except Exception:
                pass

    # api/composite-default-view/<id>.json — the git-tracked default loom view
    # (positions + detail mix + fontScale) for each composite, so the static
    # read-only loom applies the SAME arrangement the author saved instead of a
    # fresh auto-layout. The loom derives this URL from its stateUrl on ?static=1
    # (…/composite-state/<id>.json → …/composite-default-view/<id>.json).
    dview_dir = api_dir / "composite-default-view"
    dview_dir.mkdir(parents=True, exist_ok=True)
    # Resolve investigations through the workspace layout (a workspace may relocate
    # it, e.g. layout: {investigations: workspace/investigations}); hardcoding
    # ws_root/"investigations" misses the committed loom-views there and publishes
    # no default view.
    for views_dir in sorted(wp.investigations.glob("*/loom-views")):
        for vf in sorted(views_dir.glob("*.json")):
            try:
                (dview_dir / vf.name).write_bytes(vf.read_bytes())
            except Exception:
                pass

    # api/composite-inner-state/<key>.json — pre-built inner-composite states so
    # the loom's drill-in mini-map works in ?static=1 (read-only) mode, where the
    # live /api/composite-inner-state endpoint is unavailable. Two sources, in
    # order: (1) committed reports/composite-inner-state/*.json (heavy composites
    # whose cells can't be instantiated at publish time — same rationale as the
    # committed composite-state overrides above); (2) a best-effort live build for
    # the light composites that DO resolve at publish time. Keys are computed by
    # composite_inner_states.inner_state_key and matched client-side in loom.
    inner_dir = api_dir / "composite-inner-state"
    committed_inner_dir = ws_root / "reports" / "composite-inner-state"
    _inner_made = False
    if committed_inner_dir.is_dir():
        inner_dir.mkdir(parents=True, exist_ok=True)
        _inner_made = True
        for f in sorted(committed_inner_dir.glob("*.json")):
            try:
                (inner_dir / f.name).write_bytes(f.read_bytes())
            except Exception:
                pass
    try:
        from vivarium_workbench.lib.composite_inner_states import build_inner_states_for
        for comp in (composites.get("composites") or []):
            cid = comp.get("id")
            if not cid:
                continue
            sf = composite_state_dir / f"{cid}.json"
            if not sf.is_file():
                continue
            try:
                payload = json.loads(sf.read_text(encoding="utf-8"))
            except Exception:
                continue
            st = payload.get("state") if isinstance(payload, dict) else None
            if isinstance(st, dict) and isinstance(st.get("state"), dict):
                st = st["state"]
            if not isinstance(st, dict):
                continue
            if frozen:
                continue  # frozen: committed inner states only
            try:
                built = build_inner_states_for(ws_root, cid, st)
            except Exception:
                built = {}
            if built and not _inner_made:
                inner_dir.mkdir(parents=True, exist_ok=True)
                _inner_made = True
            for key, body in built.items():
                p = inner_dir / f"{key}.json"
                if p.exists():
                    continue  # committed override wins over a live rebuild
                try:
                    _write_json(p, body)
                except Exception:
                    pass
    except Exception:
        pass  # inner-state pre-build is optional; never break the bundle

    # Annotate each composite with has_wiring so the viewer can hide the
    # Explore button for composites whose state could not be exported.
    for comp in (composites.get("composites") or []):
        cid = comp.get("id")
        comp["has_wiring"] = bool(cid and cid in exported_wiring)
    _write_json(api_dir / "composites.json", composites)

    # api/simulations.json — pre-run simulations (GET /api/simulations)
    try:
        sims = build_simulations_data(ws_root)
    except Exception:
        sims = {"simulations": [], "current": None}
    # Annotate each row's composite_registered against the workspace registry,
    # exactly as the live GET /api/simulations endpoint does. Without this the
    # static bundle leaves the flag None, so the read-only Runs DB renders every
    # run as "not a registered composite" even when its spec_id resolves fine.
    try:
        from viva_core.composite_lookup import (
            annotate_composite_registered, known_composite_ids)
        if frozen:
            _known = {c.get("id") for c in (_read_frozen(ws_root, "composites").get("composites") or [])
                      if isinstance(c, dict) and c.get("id")}
        else:
            _known = known_composite_ids(ws_root)
        annotate_composite_registered(sims.get("simulations") or [], _known)
    except Exception:  # noqa: BLE001 — never let annotation break the publish
        pass
    _write_json(api_dir / "simulations.json", sims)

    # api/composite-run/<run_id>/artifact/viz.html — per-run figures for the
    # Runs-tab "📊 Viz" action on the read-only site. Live, the button links to
    # GET /api/composite-run/<run_id>/artifact/viz (composite_run_views.
    # build_run_artifact, reading .pbg/runs/<run_id>/viz.json). A static host
    # has no such route, so bake each completed run's rendered viz page to the
    # `.html` path the snapshot SPA requests (static hosts serve .html as HTML;
    # an extensionless file would download instead of opening). Byte-parity with
    # the live route — same build_run_artifact. One run's failure never aborts
    # the publish.
    try:
        from vivarium_workbench.lib.composite_run_views import build_run_artifact
        run_viz_root = api_dir / "composite-run"
        for row in (sims.get("simulations") or []):
            run_id = row.get("run_id")
            if not run_id or str(row.get("status") or "").lower() != "completed":
                continue
            try:
                # Pass the row we already have so the zarr fallback does not
                # re-scan every run per call (O(n²) → a run-heavy workspace hangs
                # the publish; see composite_run_views.build_run_artifact).
                content, media_type, _download, code = build_run_artifact(
                    ws_root, run_id, "viz", row=row)
            except Exception:  # noqa: BLE001 — one run never aborts the publish
                continue
            if code != 200 or not content:
                continue
            # Only the inline HTML viewer page (the simulation case) maps to a
            # static .html; image-only paper figures (svg/png/zip downloads)
            # surface via the Visualizations-tab native gallery instead.
            if "html" not in (media_type or ""):
                continue
            out_file = run_viz_root / str(run_id) / "artifact" / "viz.html"
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(content)
    except Exception as exc:  # noqa: BLE001 — never abort a publish on run viz
        print(f"  warn: per-run viz export failed: {exc}")

    # api/visualization-classes.json — registered viz/analysis classes
    try:
        viz_classes = _read_frozen(ws_root, "visualization-classes") if frozen else list_visualization_classes(ws_root)
    except Exception:
        viz_classes = {"classes": []}
    _write_json(api_dir / "visualization-classes.json", viz_classes)

    # api/registry.json — discovered process/type registry (GET /api/registry)
    try:
        registry = _read_frozen(ws_root, "registry") if frozen else build_registry(ws_root, bypass_cache=True)
    except Exception:
        registry = {"processes": [], "types": []}
    _write_json(api_dir / "registry.json", registry)

    # api/data-sources.json — repo-wide data-source bundle (GET /api/data-sources)
    try:
        data_sources = _read_frozen(ws_root, "data-sources") if frozen else enumerate_data_sources(ws_root, True)
    except Exception:
        data_sources = {"sources": []}
    _write_json(api_dir / "data-sources.json", data_sources)

    # api/references-bib.json — parsed papers.bib (GET /api/references-bib).
    # Without this the read-only References cards fetch /api/references-bib and
    # 404 in snapshot mode, so the published dashboard shows no papers at all.
    try:
        from vivarium_workbench.lib.report import _parse_bib_entries
        references_entries = _parse_bib_entries(ws_root)
        try:
            from viva_core.references_fetch import (
                load_cache, enrich_entries,
            )
            references_entries = enrich_entries(
                references_entries, load_cache(ws_root))
        except Exception:
            pass  # enrichment cache is optional; raw bib entries still render
        references = {"entries": references_entries}
    except Exception:
        references = {"entries": []}
    _write_json(api_dir / "references-bib.json", references)

    # api/investigations.json — flat studies list with DAG (GET /api/investigations)
    try:
        investigations_flat = build_investigations(ws_root)
    except Exception:
        investigations_flat = {"investigations": []}
    _write_json(api_dir / "investigations.json", investigations_flat)

    # figures/ — the downloadable figure archives (Investigation Figures feature).
    # Mirrors the live /api/investigation/<slug>/figures.zip + /api/study/<slug>/
    # figures.zip so the card / study ↓ figures actions work in the read-only
    # bundle. The frontend builds <base>/figures/<slug>/figures.zip and
    # <base>/figures/studies/<slug>.zip in snapshot mode — stage exactly those.
    try:
        from vivarium_workbench.lib import investigation_figures as _figs
        figures_root = out_dir / "figures"
        studies_with_figures: set[str] = set()
        for inv_name in investigations:
            try:
                figdata = _figs.build_investigation_figures(ws_root, inv_name)
            except Exception as exc:  # noqa: BLE001 — never abort a publish on one investigation
                print(f"  warn: figures resolve failed for {inv_name!r}: {exc}")
                continue
            for f in figdata.get("files", []):
                studies_with_figures.add(f["study"])
            # Emit the investigation figures.zip whenever `build_figures_zip`
            # actually produces one. It pulls from MORE sources than
            # build_investigation_figures does — native-gallery outputs
            # (committed viz/*.html, run viz.json HTML panels) as well as the
            # declared study.visualizations[] — so gating this on figdata
            # (n_composites / declared files) wrongly skipped investigations
            # whose figures are all native-gallery HTML (eukaryogenesis,
            # multicellularity), leaving their card `↓ figures` link 404ing in
            # the published bundle even though a real zip exists. `build_figures_zip`
            # already returns None when there is genuinely nothing, so call it
            # unconditionally and let `if blob` be the only gate.
            blob = _figs.build_figures_zip(ws_root, inv_name)
            if blob:
                inv_fig_dir = figures_root / inv_name
                inv_fig_dir.mkdir(parents=True, exist_ok=True)
                # EXTRACT the gallery (its index.html + the figure files) so the
                # snapshot "Figures → Open in browser" can VIEW the gallery (it
                # references the files relatively), instead of falling back to the
                # report. The live dashboard serves this gallery dynamically via
                # /api/investigation/<slug>/figures.html; a static bundle has no
                # backend, so it needs the files on disk.
                #
                # We deliberately do NOT also store the pre-built figures.zip here:
                # that would duplicate every figure byte (extracted + zipped), ~2x
                # the figures footprint in the bundle and in gh-pages history. The
                # snapshot "Download (zip)" is instead rebuilt CLIENT-SIDE from
                # these same extracted files (walkthrough.js `_vivFiguresZipClient`,
                # driven by the files.json manifest written below). The live mode
                # still streams /api/investigation/<slug>/figures.zip server-side.
                import io as _io
                import json as _json
                import zipfile as _zipfile

                try:
                    inv_fig_root = inv_fig_dir.resolve()
                    extracted: "list[str]" = []
                    with _zipfile.ZipFile(_io.BytesIO(blob)) as _z:
                        for _member in _z.namelist():
                            if _member.endswith("/"):
                                continue
                            _target = (inv_fig_dir / _member).resolve()
                            # zip-slip guard: never let a member escape the dir.
                            if inv_fig_root not in _target.parents:
                                print(f"  warn: skipping unsafe figure path {_member!r}")
                                continue
                            _target.parent.mkdir(parents=True, exist_ok=True)
                            _target.write_bytes(_z.read(_member))
                            extracted.append(_member)
                    # Manifest the downloadable figure files (everything but the
                    # gallery shell itself) for the client-side zip builder.
                    (inv_fig_dir / "files.json").write_text(
                        _json.dumps(sorted(m for m in extracted if m != "index.html")),
                        encoding="utf-8",
                    )
                except Exception as exc:  # noqa: BLE001 — a bad zip must not abort the publish
                    print(f"  warn: figures gallery extract failed for {inv_name!r}: {exc}")
        # Per-study OUTPUTS zips (image figures + embedded HTML reports/dashboards)
        # backing the study-scoped `↓ outputs`. Cover every study that produces
        # one — figure studies AND dashboard-only studies (embed_visualizations
        # HTML with no image figures), so `<base>/figures/studies/<slug>.zip`
        # exists in the snapshot for either.
        out_slugs = set(studies_with_figures)
        try:
            for sy in (ws_root / "studies").glob("*/study.yaml"):
                out_slugs.add(sy.parent.name)
        except OSError:
            pass
        for slug in sorted(out_slugs):
            blob = _figs.build_study_outputs_zip(ws_root, slug)
            if blob:
                dst = figures_root / "studies" / f"{slug}.zip"
                _stage_within_limit(dst, blob, f"study outputs zip for {slug!r}")
            # Self-contained gallery page so the snapshot study "Figures → Open in
            # browser" VIEWS the figures (data:-URI inlined, no backend), mirroring
            # the investigation gallery staged above. The frontend opens
            # <base>/figures/studies/<slug>/index.html in snapshot mode.
            try:
                gallery_html = _figs.build_study_figures_gallery_page(ws_root, slug)
            except Exception as exc:  # noqa: BLE001 — never abort a publish on one study
                print(f"  warn: study figures gallery failed for {slug!r}: {exc}")
                gallery_html = None
            if gallery_html:
                gdst = figures_root / "studies" / slug / "index.html"
                _stage_within_limit(gdst, gallery_html,
                                    f"self-contained figures gallery for {slug!r}")
    except Exception as exc:  # noqa: BLE001 — figures staging is best-effort
        print(f"  warn: figures staging failed: {exc}")

    # api/investigation/<id>.json  (+ per-investigation runnable notebook export)
    # Each investigation also ships a self-contained Jupyter notebook + .py under
    # bundle/investigation-notebooks/ — the coder-facing complement to the HTML
    # report. Deterministic; guarded per investigation so one failure never
    # aborts the publish (same pattern as the study/charts loops).
    from vivarium_workbench.lib.notebook_export import export_investigation_notebook
    nb_out_dir = out_dir / "investigation-notebooks"
    notebook_manifest: list[dict] = []
    # api/investigation-graph/<slug>.json — study nodes + typed evidence chains,
    # byte-parity with GET /api/investigation-graph?investigation=<slug>. Without
    # this, the read-only DAG cards can't render the evidence chain at near zoom.
    from vivarium_workbench.lib.investigation_graph_views import build_investigation_graph
    (api_dir / "investigation-graph").mkdir(parents=True, exist_ok=True)
    for inv_name in investigations:
        # include_archived: bake archived member rows (tagged archived:true) into
        # the detail payload too, so the offline "Archived" toggle can reveal them
        # client-side with no live backend. The rollup verdict/counts stay
        # active-only regardless (build_iset_detail computes them active-only).
        data = build_iset_detail(ws_root, inv_name, include_archived=True)
        if data is None:
            continue
        # iset JSON stays byte-parity with the live builder; notebook urls live
        # in the separate manifest (the SPA derives the snapshot url from slug).
        _write_json(api_dir / "investigation" / f"{inv_name}.json", data)
        try:
            # include_archived: the bundle carries every node (active + archived,
            # tagged) so an offline reader can account for archived members even
            # though the snapshot graph hides them by default.
            _graph, _ = build_investigation_graph(ws_root, inv_name, include_archived=True)
            _write_json(api_dir / "investigation-graph" / f"{inv_name}.json", _graph)
        except Exception as exc:  # noqa: BLE001 — never abort a publish on one graph
            print(f"  warn: investigation-graph export failed for {inv_name!r}: {exc}")
        try:
            paths = export_investigation_notebook(ws_root, inv_name, out_dir=nb_out_dir)
            notebook_manifest.append({
                "slug": inv_name,
                "ipynb": f"investigation-notebooks/{paths['ipynb'].name}",
                "py": f"investigation-notebooks/{paths['py'].name}",
            })
        except Exception as exc:  # noqa: BLE001 — never abort a publish on one notebook
            print(f"  warn: notebook export failed for {inv_name!r}: {exc}")
    _write_json(api_dir / "investigation-notebooks.json", {"notebooks": notebook_manifest})

    # api/study/<slug>.json
    # Guard per study: a single malformed study.yaml (e.g. a stub study that
    # exists only to host saved viz assets and declares neither 'variants' nor
    # 'composite') must not abort the whole publish — skip it and continue, the
    # same way the charts/composites loops degrade gracefully below.
    for slug in studies:
        try:
            data = _study_detail_spec(ws_root, slug)
        except Exception as exc:  # noqa: BLE001 — never abort a publish on one study
            print(f"  warn: study-detail export failed for {slug!r}: {exc}")
            continue
        if data is not None:
            _stage_embed_visualizations(data, ws_root, out_dir, base_path)
            _stage_report_cards(data, ws_root, out_dir, base_path)
            _stage_comparison_plotly(data, ws_root, out_dir, base_path)
            _stage_gif_visualizations(data, ws_root, out_dir, slug)
            _write_json(api_dir / "study" / f"{slug}.json", data)

    # api/study-charts/<slug>.json — the Visualizations-tab charts payload,
    # byte-parity with GET /api/study-charts/<slug>. Without this the snapshot
    # SPA has no charts to render and the panel falls back to a placeholder.
    # Live charts depend on a runs.db that may be absent in CI; the static
    # charts (base64-embedded PNG/SVG under studies/<slug>/charts/) are the
    # snapshot-relevant ones and are always available. One study's chart-render
    # failure must not abort the whole publish, so guard per study.
    charts_api_dir = api_dir / "study-charts"
    charts_api_dir.mkdir(parents=True, exist_ok=True)
    for slug in studies:
        try:
            # Feedback-friction: the published per-investigation report shows
            # only current figures — hide charts from superseded runs (opt-in).
            payload = build_study_charts_payload(ws_root, slug, hide_superseded=True)
        except Exception as exc:  # noqa: BLE001 — never abort a publish on one study
            print(f"  warn: study-charts export failed for {slug!r}: {exc}")
            continue
        # Declared html:/threejs: figures point at an `iframe_url` the static
        # bundle never serves. Inline each as a self-contained `srcdoc` so the
        # interactive panels render on the read-only snapshot under any base path.
        _missing_viz = _inline_declared_iframe_figures(payload, ws_root)
        if _missing_viz:
            print(f"  warn: study {slug!r}: {len(_missing_viz)} interactive figure(s) "
                  f"not materializable in the snapshot, shown as unavailable: "
                  f"{', '.join(_missing_viz)}")
        _write_json(charts_api_dir / f"{slug}.json", payload)

    # api/study-results/<slug>.json — the Results tab's per-store PREVIEW of the
    # study's latest persisted run (sparkline + first/last/min/max), byte-parity
    # with GET /api/study-results?study=<slug>. Without this the snapshot SPA has
    # no results to show and the tab reads "No run data to preview yet." Reads the
    # study's runs.db committed in the workspace; graceful-empty when absent. One
    # study's read failure must not abort the publish, so guard per study.
    from vivarium_workbench.lib.results_views import build_study_results
    results_api_dir = api_dir / "study-results"
    results_api_dir.mkdir(parents=True, exist_ok=True)
    for slug in studies:
        try:
            payload, _status = build_study_results(ws_root, slug)
        except Exception as exc:  # noqa: BLE001 — never abort a publish on one study
            print(f"  warn: study-results export failed for {slug!r}: {exc}")
            continue
        _write_json(results_api_dir / f"{slug}.json", payload)

    # api/study-history/<slug>.json — the read-only History tab (Project A): the
    # study's commit+run timeline plus baked study.yaml versions/diffs, so
    # view-and-diff of the study record works offline. Degrades to empty
    # versions/diffs off git; guarded per study.
    _export_study_history(ws_root, out_dir, studies)

    # api/study-readouts/<slug>.json — the Readouts tab's design-time emit
    # contract: the emitter & config block (always computable from the workspace
    # default_emitter), the emitted store-leaf paths, and their output shapes.
    # byte-parity with GET /api/study-readouts?study=<slug>. Without this the
    # snapshot SPA has no readouts and the tab reads "No emitter configuration
    # declared." build_study_readouts always attaches the emitter block and
    # degrades to authored-only rows (422) when the composite can't build, so the
    # emitter always renders. Guard per study; never abort the publish.
    from vivarium_workbench.lib.readouts_views import build_study_readouts
    readouts_api_dir = api_dir / "study-readouts"
    readouts_api_dir.mkdir(parents=True, exist_ok=True)
    for slug in studies:
        try:
            payload, _status = build_study_readouts(ws_root, slug)
        except Exception as exc:  # noqa: BLE001 — never abort a publish on one study
            print(f"  warn: study-readouts export failed for {slug!r}: {exc}")
            continue
        _write_json(readouts_api_dir / f"{slug}.json", payload)

    # api/study-{rigor,audit,test-audit,loop-state}/<slug>.json — the Assurance
    # Audit + Build tabs fetch these per-study endpoints live (viva_superpowers
    # rigor / audit / test_audit / loop_state). A snapshot has no live backend, so
    # the tabs showed "unavailable (HTTP 404)". Bake each so they render read-only.
    # Tolerant per builder (a missing optional dep) and per study (one bad study)
    # — neither ever aborts the publish.
    from vivarium_workbench.lib import rigor_views as _rv
    from vivarium_workbench.lib import audit_views as _av
    from vivarium_workbench.lib import audit_panel_views as _apv
    from vivarium_workbench.lib import loop_provenance_views as _lpv
    _assurance = {
        "study-rigor": lambda s: _rv.build_study_rigor(ws_root, s),
        "study-audit": lambda s: _av.build_study_audit(ws_root, s),
        "study-test-audit": lambda s: _apv.build_study_test_audit(ws_root, s),
        "study-loop-state": lambda s: _lpv.build_study_loop_state(ws_root, s),
    }
    for endpoint, builder in _assurance.items():
        endpoint_dir = api_dir / endpoint
        endpoint_dir.mkdir(parents=True, exist_ok=True)
        for slug in studies:
            try:
                body = builder(slug)
                if isinstance(body, tuple):   # (payload, status_code) builders
                    body = body[0]
                _write_json(endpoint_dir / f"{slug}.json", body)
            except Exception as exc:  # noqa: BLE001 — one study/builder never aborts a publish
                print(f"  warn: {endpoint} export failed for {slug!r}: {exc}")

    # api/study-native-gallery/<slug>.json — the Visualizations-tab native figure
    # gallery (the study's latest completed run's viz.json panels), byte-parity
    # with GET /api/study-native-gallery/<slug>. Without this the snapshot SPA's
    # _loadNativeGallery() fetch 404s and shows "Failed to load baseline figures.";
    # emitting {"run_id": null, "panels": {}} for a gallery-less study instead lets
    # the client render its clean empty state. One study's failure must not abort
    # the whole publish, so guard per study and always write a file so the client
    # never hits a 404.
    native_gallery_api_dir = api_dir / "study-native-gallery"
    native_gallery_api_dir.mkdir(parents=True, exist_ok=True)
    for slug in studies:
        try:
            gallery = build_study_native_gallery(ws_root, slug)
        except Exception as exc:  # noqa: BLE001 — never abort a publish on one study
            print(f"  warn: study-native-gallery export failed for {slug!r}: {exc}")
            gallery = {"run_id": None, "panels": {}}
        _write_json(native_gallery_api_dir / f"{slug}.json", gallery)

    # api/saved-visualizations.json + contributed-viewer/<pkg>/ + copied
    # packs/meshes — the Explore-tab 3D gallery. No-op when the workspace has no
    # saved 3D pack (mirrors the live /contributed-viewer/<pkg>/ route).
    try:
        _export_saved_visualizations(ws_root, out_dir, base_path)
    except Exception as exc:  # noqa: BLE001 — never abort a publish on the gallery
        print(f"  warn: saved-visualizations export failed: {exc}")

    # simularium-viewer.html + each study's *.simularium — so the Analysis-tab
    # Simularium Viewer tool opens trajectories on the read-only site.
    try:
        _export_simularium_trajectories(ws_root, out_dir)
    except Exception as exc:  # noqa: BLE001 — never abort a publish on the viewer
        print(f"  warn: simularium export failed: {exc}")

    # api/analysis-viewers.json — the Analyses-page viewer tools (PTools, 3d-ecoli,
    # …). Snapshotting this is what stops the read-only dashboard from throwing
    # "Error loading analysis viewers: SyntaxError" (a missing endpoint returned
    # SPA HTML that JSON.parse rejected).
    try:
        _export_analysis_viewers(ws_root, out_dir)
    except Exception as exc:  # noqa: BLE001 — never abort a publish on the viewers
        print(f"  warn: analysis-viewers export failed: {exc}")

    # api/analysis-tools.json — the tools-first Analysis Tools tab (built-in
    # tools + external viewers, capability-matched to runs/studies).
    try:
        _export_analysis_tools(ws_root, out_dir)
    except Exception as exc:  # noqa: BLE001 — never abort a publish on the tools
        print(f"  warn: analysis-tools export failed: {exc}")

    # api/plugins/manifest.json + plugins/<name>/ + bridge payloads — the plugin
    # panels (3D scenes / report cards / viewers) keep working offline.
    try:
        _export_plugins(ws_root, out_dir)
    except Exception as exc:  # noqa: BLE001 — never abort a publish on plugins
        print(f"  warn: plugins export failed: {exc}")

    # ------------------------------------------------------------------
    # 3. Copy bundled static assets → bundle/assets/
    # ------------------------------------------------------------------
    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    for src in STATIC_DIR.iterdir():
        if src.is_file():
            shutil.copy2(src, assets_dir / src.name)
    _copy_vendored_static_subdirs(assets_dir)

    # Copy bigraph-loom dist → bundle/bigraph-loom/ (read-only loom ?static=1 mode).
    # Skipped gracefully when the vendored bundle hasn't been built in this environment.
    try:
        from vivarium_workbench.loom_assets import asset_dir as _loom_asset_dir
        loom_src = Path(_loom_asset_dir())
        loom_dst = out_dir / "bigraph-loom"
        # Check the source *before* clearing the destination: re-publishing
        # into an existing bundle when _dist is missing would otherwise delete
        # a previously-published (working) loom dir and then fall into the
        # warning branch, silently stripping the Explorer from that bundle.
        if not loom_src.is_dir():
            raise FileNotFoundError(loom_src)
        if loom_dst.exists():
            shutil.rmtree(loom_dst)
        shutil.copytree(str(loom_src), str(loom_dst))
    except Exception as exc:
        print(f"  warn: loom _dist not found — did you run scripts/build_loom.sh? ({exc})")

    # ------------------------------------------------------------------
    # 4. Render home SPA shell → bundle/index.html
    # ------------------------------------------------------------------
    # Input downloads (expert docs / datasets) aren't staged in the bundle;
    # link them to the committed file in the GitHub source repo.
    inputs_download_base = _inputs_download_base(ws_root)
    home_html = _render_home_html(ws_root)
    home_html = _normalize_asset_urls(home_html)
    home_html = _apply_base_path(home_html, base_path)
    home_html = _shell_host(home_html, base_path)
    home_html = _set_snapshot_config(
        home_html, interactive_url=interactive_url, base_path=base_path,
        inputs_download_base=inputs_download_base, provenance=provenance,
        recent_runs={"collection": "requests"} if with_runner_db else None,
    )
    (out_dir / "index.html").write_text(home_html, encoding="utf-8")

    # --with-runner-db: ship the artifact-DB declaration so the hosted artifact can
    # expose the runner's `db` to the (read-only) recent-runs panel. The declaration
    # is turned on ON THE ARTIFACT at publish time (declare_capabilities / this
    # capabilities.json), NOT from the static files — see docs/published-study.md,
    # "Live recent-runs panel". Same rules the runner page ships, so the dashboard
    # and the runner can share one `db`.
    if with_runner_db:
        from vivarium_workbench.lib.publish_runner import _TEMPLATE_DIR as _RUNNER_TEMPLATE_DIR
        _write_json(
            out_dir / "capabilities.json",
            json.loads((_RUNNER_TEMPLATE_DIR / "capabilities.json").read_text(encoding="utf-8")),
        )

    # ------------------------------------------------------------------
    # 5. Render per-study shells → bundle/studies/<slug>/index.html
    # ------------------------------------------------------------------
    # Studies whose shell could not be rendered. We still render every other
    # study (one bad study must not abort the batch). A MISSING shell would 404
    # when the SPA opens that study (_studyHref → studies/<slug>/index.html), so
    # for each failure we write a minimal self-contained FALLBACK shell (a visible
    # "could not be rendered" placeholder, never a 404) and carry on — one
    # malformed study degrades gracefully instead of aborting the whole publish.
    _shell_failures: list[tuple[str, str]] = []

    def _write_fallback_shell(slug: str, err: str) -> None:
        import html as _html
        shell_dir = out_dir / "studies" / slug
        shell_dir.mkdir(parents=True, exist_ok=True)
        page = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{_html.escape(slug)}</title>"
            '<style>body{font-family:system-ui,-apple-system,sans-serif;max-width:40rem;'
            'margin:4rem auto;padding:0 1.25rem;color:#1f2937;line-height:1.5}'
            'code{background:#f3f4f6;padding:.15rem .35rem;border-radius:.25rem;'
            'font-size:.85em;color:#6b7280}a{color:#2563eb}</style></head><body>'
            f"<h1>{_html.escape(slug)}</h1>"
            "<p>This study could not be rendered for the static read-only snapshot. "
            "Its page is a placeholder so the dashboard does not 404 on it; open the "
            "study in the live workbench to see it.</p>"
            f"<p><code>{_html.escape(err)}</code></p>"
            '<p><a href="../../index.html">&larr; Back to the dashboard</a></p>'
            "</body></html>"
        )
        (shell_dir / "index.html").write_text(page, encoding="utf-8")
    for slug in studies:
        try:
            spec = _study_detail_spec(ws_root, slug)
        except Exception as exc:  # noqa: BLE001 — one bad study must not abort
            print(f"  warn: study-shell export failed for {slug!r}: {exc}")
            _shell_failures.append((slug, f"spec load: {exc}"))
            _write_fallback_shell(slug, f"spec load: {exc}")
            continue
        if spec is None:
            continue
        # The shell template renders embed_visualizations as <iframe src="{{v.url}}">
        # server-side; this spec is re-fetched (not the one staged for the JSON
        # above), so stage it too or its URLs stay root-absolute (/reports/...)
        # and 404 under a hosting base path. (_apply_base_path only rewrites
        # /assets/ + /bigraph-loom/, not embed URLs.)
        try:
            _stage_embed_visualizations(spec, ws_root, out_dir, base_path)
            _stage_report_cards(spec, ws_root, out_dir, base_path)
            _stage_comparison_plotly(spec, ws_root, out_dir, base_path)
            study_html = render_study_detail_html(ws_root, slug, spec)
            study_html = _normalize_asset_urls(study_html)
            study_html = _apply_base_path(study_html, base_path)
            study_html = _shell_host(study_html, base_path)
            study_html = _set_snapshot_config(
                study_html, interactive_url=interactive_url, base_path=base_path,
                inputs_download_base=inputs_download_base, provenance=provenance,
                compose_api_url=compose_api_url,
            )
        except Exception as exc:  # noqa: BLE001 — one bad study must not abort the whole publish
            print(f"  warn: study-shell render failed for {slug!r}: {exc}")
            _shell_failures.append((slug, str(exc)))
            _write_fallback_shell(slug, str(exc))
            continue
        shell_dir = out_dir / "studies" / slug
        shell_dir.mkdir(parents=True, exist_ok=True)
        (shell_dir / "index.html").write_text(study_html, encoding="utf-8")

    # One or more studies could not be rendered. Each got a self-contained
    # fallback shell above (so the snapshot never 404s on it), so the publish
    # SUCCEEDS with the rest of the dashboard intact rather than aborting the
    # whole build for a single malformed study. Summarize loudly so the failures
    # are visible in the build log.
    if _shell_failures:
        _detail = "; ".join(f"{slug} ({err})" for slug, err in _shell_failures)
        print(
            f"  warn: {len(_shell_failures)} study/studies rendered a fallback "
            f"placeholder shell (open them in the live workbench): {_detail}")

    # ------------------------------------------------------------------
    # 6. Write config.json
    # ------------------------------------------------------------------
    commit, remote, branch = _git_info(ws_root)
    config = {
        "mode":               "snapshot",
        "repo":               remote or ws_root.name,
        "commit":             commit,
        "generated_from_ref": branch,
    }
    (out_dir / "config.json").write_text(
        json.dumps(config, indent=2), encoding="utf-8"
    )

    # snapshot.json: which commit this bundle is, and the few runs a reader may re-run, each staged under
    # studies/<slug>/rerun/ (planned and checked above; docs/published-study.md).
    _write_json(out_dir / SNAPSHOT_FILE, write_snapshot(snapshot_plan, out_dir))

    # --strict / VIVARIUM_WORKBENCH_PUBLISH_STRICT: REFUSE a publish that carries
    # any study-completeness finding. Raised AFTER the full build so the bundle
    # exists for inspection, but the CLI exits non-zero (the deploy step is
    # gated on a clean build). Default (no strict) already WARNed above.
    if _completeness_strict_violation is not None:
        n = _completeness_strict_violation.get("total", 0)
        by = _completeness_strict_violation.get("by_check", {})
        raise RuntimeError(
            f"study-completeness gate (--strict): refusing publish — {n} finding(s) "
            + ", ".join(f"{k}={v}" for k, v in sorted(by.items()))
            + ". Resolve them, or publish without --strict to ship with a warning banner."
        )

    return {
        "investigations": investigations,
        "studies":        studies,
        "out":            str(out_dir),
    }


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _memoize_discovery_walk() -> None:
    """Make the process-bigraph package-discovery walk run at most once per
    distinct ``extra_packages`` set for the rest of this process.

    ``discover_generators()`` imports every bigraph-schema-dependent
    distribution's whole module tree so its ``@composite_generator`` decorators
    fire. For a big workspace (v2ecoli: ParCa + wholecell + analyses) a single
    walk is minutes — it re-imports the tree and re-attempts (and re-fails) the
    ~28 optional-dependency imports that are not installed. The walk is
    *additive*: once a package is imported its generators are registered for
    good, so a second walk with the same inputs registers nothing new.

    The read-only publish runs the study audit once per study (each an unguarded
    ``discover_generators(extra_packages=<workspace pkgs>)``), so a workspace
    with N studies walked the whole tree ~N times — the dominant cost that pushed
    the v2ecoli / sms-ecoli republish past the 60-minute CI timeout. Publish is a
    one-shot batch process (no runtime package installs, unlike the long-lived
    dashboard), so memoizing the walk for its lifetime is safe.

    We wrap the private ``_import_bigraph_packages`` rather than
    ``discover_generators`` because the latter calls the former by module-global
    name at call time, so this reaches every caller — the audit, the resolve
    path, and the registry-empty guards — however each imported
    ``discover_generators``.

    Returns a callable that restores the original walk. The CLI installs this
    only around the build and restores it in a ``finally``, so the memo never
    leaks into a process that reuses the interpreter (e.g. the test suite, where
    a later test may rely on ``discover_generators`` re-walking).
    """
    _noop = lambda: None  # noqa: E731
    try:
        from process_bigraph import composite_generator as _cg
    except Exception:  # noqa: BLE001 — never block a publish on this
        return _noop
    orig = getattr(_cg, "_import_bigraph_packages", None)
    if orig is None or getattr(orig, "_viva_publish_memoized", False):
        return _noop
    done: set = set()

    def _memoized(extra_packages=None):
        key = frozenset(extra_packages or ())
        if key in done:
            return
        orig(extra_packages)
        done.add(key)

    _memoized._viva_publish_memoized = True  # type: ignore[attr-defined]
    _cg._import_bigraph_packages = _memoized

    def _restore():
        if getattr(_cg._import_bigraph_packages, "_viva_publish_memoized", False):
            _cg._import_bigraph_packages = orig

    return _restore


def main(argv=None):
    """CLI entry point for ``vivarium-dashboard-publish``."""
    import argparse

    # Line-buffer our own stdout/stderr and force unbuffered children (the
    # env-worker subprocess). Under CI the publish's stdout is a pipe, so
    # Python block-buffers it: progress prints sit in the buffer for minutes
    # and flush in bursts, which made the build look like it stalled for 18
    # minutes between two log lines when it was really just buffering. Real-
    # time lines let a reader (and us) see which phase a long build is in.
    try:
        sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
        sys.stderr.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001 — best-effort; never block a publish on this
        pass
    os.environ.setdefault("PYTHONUNBUFFERED", "1")

    parser = argparse.ArgumentParser(
        prog="vivarium-workbench-publish",
        description=(
            "Export a vivarium-dashboard workspace into a self-contained "
            "static bundle (investigations + studies + assets + config)."
        ),
    )
    parser.add_argument(
        "--workspace", default=".",
        help="Path to the workspace root (default: current directory).",
    )
    parser.add_argument(
        "--out", required=True,
        help="Output directory for the bundle (created if absent).",
    )
    parser.add_argument(
        "--interactive-url", default="",
        dest="interactive_url",
        help="URL of the interactive vivarium-dashboard version (injected into the snapshot banner).",
    )
    parser.add_argument(
        "--base-path", default="",
        dest="base_path",
        help=(
            "URL prefix for subpath hosting (e.g. /v2ecoli/dashboard). "
            "When set, every /assets/ and /bigraph-loom/ URL in the rendered "
            "shells is prefixed with this value, and basePath is injected into "
            "__DASH_CONFIG__ so data-source.js resolves /api/*.json URLs "
            "correctly.  Default '' keeps root-absolute (domain-root) behavior."
        ),
    )
    parser.add_argument(
        "--relative", action="store_true",
        help=(
            "Emit PAGE-RELATIVE asset/data paths so the bundle is self-contained "
            "under ANY path prefix (a Claude artifact, a GitHub Pages project "
            "site, an S3 prefix) — not just the domain root. Each page's "
            "/assets/, /api/, /bigraph-loom/, /studies/, /figures/ and /reports/ "
            "references are rewritten to ../-depth-relative ones and basePath is "
            "set to the page-relative prefix. Additive; cannot be combined with a "
            "non-empty --base-path (that is for one fixed prefix)."
        ),
    )
    parser.add_argument(
        "--shell", action="store_true",
        help=(
            "Build the HUB SHELL instead of a workspace bundle: the frontend assets "
            "+ a workspace-agnostic index.html whose data source is chosen from the "
            "URL at runtime (?ws=<name> / ?data=<url> / ?api=<url>). This is the "
            "single always-latest frontend for the vivaworkbench.org hub. Ignores "
            "--workspace/--interactive-url/--base-path/--strict."
        ),
    )
    parser.add_argument(
        "--strict", action="store_true",
        help=(
            "Treat study-completeness findings (a study that looks done but is "
            "inconsistent) as a publish-blocking error: refuse the publish instead "
            "of shipping with a warning banner. Also enabled by "
            "VIVARIUM_WORKBENCH_PUBLISH_STRICT=1."
        ),
    )
    parser.add_argument(
        "--make-runs-public", action="store_true", dest="make_runs_public",
        help=(
            "After the build, make public your private compose-api runs that carry each study's "
            "publish.yaml runs.collection_tag (docs/published-study.md). Asks first. Needs "
            "VIVARIUM_WORKBENCH_BACKEND_BASE_URL and a signed-in compose-api caller."
        ),
    )
    parser.add_argument(
        "--yes", action="store_true",
        help="With --make-runs-public: do not ask first (the only way to use it without a terminal).",
    )
    parser.add_argument(
        "--frozen", action="store_true",
        help=(
            "Read the enumeration layer (registry/catalog/composites/audit/...) from the "
            "committed reports/frozen/*.json instead of importing the model code. Strict: "
            "a missing or corrupt snapshot refuses the publish. Auto-enabled when "
            "reports/frozen/manifest.json exists. Create it with `vivarium-workbench freeze`."
        ),
    )
    parser.add_argument(
        "--with-runner-db", action="store_true", dest="with_runner_db",
        help=(
            "Wire the bundle for the live 'Recent runs' panel: inject "
            "recentRuns:{collection:'requests'} into the home page config and ship a "
            "bundle-root capabilities.json declaring the runner's `db`. The panel reads "
            "the runner's requests/ collection live when the bundle is hosted as a "
            "claude.ai artifact that has that db, and stays hidden otherwise (additive, "
            "fail-soft). The db must still be turned ON for the hosted artifact "
            "(declare_capabilities) — see docs/published-study.md. Default: off (a plain "
            "publish is unchanged)."
        ),
    )
    args = parser.parse_args(argv)
    if args.yes and not args.make_runs_public:
        parser.error("--yes only goes with --make-runs-public")
    if args.relative and args.base_path:
        parser.error("--relative cannot be combined with --base-path (one is any-prefix, the other a fixed prefix)")
    if args.shell:
        # The hub shell carries no workspace data and talks to no backend at
        # build time, so skip the workspace + named-backend resolution entirely.
        if args.make_runs_public:
            parser.error("--make-runs-public has no meaning with --shell")
        if args.relative:
            parser.error("--relative has no meaning with --shell (the hub shell's data source is chosen from the URL)")
        summary = build_shell(Path(args.out))
        print(json.dumps(summary, indent=2))
        return 0
    from vivarium_workbench.lib.backend_config import (
        BackendConfigError, named_backend, normalize_backend_base_url,
    )

    try:
        named = named_backend()
    except BackendConfigError as e:  # as every entry that reads the named backend: say so, never a traceback
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    from viva_core import frozen as _frozen

    use_frozen = args.frozen or _frozen.frozen_available(Path(args.workspace))
    # The package-discovery walk is expensive and otherwise re-runs once per
    # study (via the audit); memoize it for the duration of this build, then
    # restore so the global is never left patched (matters only if a process
    # reuses the interpreter, e.g. tests). In frozen mode the build never walks,
    # so the memo simply never fires — harmless to install either way.
    _restore_discovery = _memoize_discovery_walk()
    try:
        summary = _build_bundle_main(args, named, normalize_backend_base_url, use_frozen)
    except _frozen.FrozenModeViolation as e:
        print(f"ERROR: frozen snapshot missing/stale ({e}) -- run `vivarium-workbench freeze`", file=sys.stderr)
        return 2
    finally:
        _restore_discovery()
    print(json.dumps(summary, indent=2))
    if args.make_runs_public:
        from vivarium_workbench.lib.published_runs import publish_runs, terminal_confirm

        raise SystemExit(publish_runs(Path(args.out), yes=args.yes, confirm=terminal_confirm()))


def _build_bundle_main(args, named, normalize_backend_base_url, use_frozen):
    return build_bundle(
        Path(args.workspace), Path(args.out),
        frozen=use_frozen,
        interactive_url=args.interactive_url,
        base_path=args.base_path,
        relative=args.relative,
        strict=args.strict,
        compose_api_url=normalize_backend_base_url(named) if named else "",
        with_runner_db=args.with_runner_db,
    )


if __name__ == "__main__":
    raise SystemExit(main())
