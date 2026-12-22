"""Resolve an investigation's figures — for the Figures tab + the ``↓ figures``
download.

Two categories per member study:

* **composites** — the post-study stitched ``figure_<N>.{svg,png}`` (the "final
  figures", one per figure study). These carry a number/title/caption and drive
  the Figures tab + per-figure downloads.
* **panels** — every *other* declared image visualization on the study (loom
  SVGs, sim PNGs, gifs). These are the raw study figures.

The ``↓ figures`` zip is the **full** archive: panels *and* composites across
all member studies, organized ``<study>/<filename>``.

Figures are auto-discovered from each study's ``visualizations[]``; an optional
``figures:`` block on the investigation overrides per-figure
number/title/caption/order/inclusion:

    figures:
      - study: fig-07
        number: 7          # optional (derived from figure_<N> / slug)
        title: "…"         # optional (derived from study.title)
        caption: "…"       # optional (derived from study.claim / purpose.mechanism)
        order: 1           # optional (derived from number)
        include: true      # optional (default true; false hides an auto figure)

The resolver never raises: a missing file, unreadable study, or malformed
``figures:`` entry is skipped so the rest still resolve.
"""
from __future__ import annotations

import io
import re
import zipfile
from html import escape as _escape
from pathlib import Path
from typing import Optional

from viva_core.investigation_members import investigation_member_slugs
from vivarium_workbench.lib.study_charts import (
    _resolve_figure_path,
    resolve_declared_figure_ref,
)
from viva_core.workspace_paths import WorkspacePaths, study_dir

# ``figure_7`` / ``figure-7`` → 7. The stitcher writes ``figure_<N>.svg``.
_COMPOSITE_RE = re.compile(r"figure[_-](\d+)$", re.IGNORECASE)
# ``fig-07`` / ``fig07`` → 7 (fallback figure number from the study slug).
_SLUG_NUM_RE = re.compile(r"fig[-_]?0*(\d+)", re.IGNORECASE)


def _load_investigation(ws_root: Path, name: str) -> Optional[dict]:
    f = WorkspacePaths.load(ws_root).investigations / name / "investigation.yaml"
    if not f.is_file():
        return None
    from vivarium_workbench.lib.study_spec import read_spec_yaml_cached
    return read_spec_yaml_cached(f) or None


def _load_study(ws_root: Path, slug: str) -> tuple[Optional[Path], dict]:
    from vivarium_workbench.lib.study_spec import read_spec_yaml_cached
    try:
        sdir = study_dir(ws_root, slug, must_exist=True)
    except Exception:
        return None, {}
    spec = read_spec_yaml_cached(sdir / "study.yaml")
    return sdir, spec


def _image_files(study_dir_path: Path, spec: dict) -> list[Path]:
    """Every declared downloadable-figure file on a study, in the order the
    study declares them. Deduped, existing files only. Resolution is shared with
    the render path via :func:`resolve_declared_figure_ref`, so it covers both
    the canonical ``address: <scheme>:<file>`` form and a bare file-pointer field
    (``path``/``file``/``chart``/``src``), for static images (svg/png/gif/jpg)
    *and* interactive HTML — an investigation of HTML charts still reports a
    figure count and its ``↓ figures`` zip carries them."""
    out: list[Path] = []
    seen: set[Path] = set()
    for entry in (spec.get("visualizations") or []):
        # Shared resolver with the render path: accepts both the canonical
        # ``address: <scheme>:<file>`` form and a bare file-pointer field
        # (``path``/``file``/``chart``/``src``) — images and self-contained HTML
        # — so a declared figure that renders is always also downloadable.
        ref, _is_iframe, _media = resolve_declared_figure_ref(entry)
        if not ref:
            continue
        p = _resolve_figure_path(study_dir_path, ref)
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _caption_for(spec: dict) -> str:
    claim = str(spec.get("claim") or "").strip()
    if claim:
        return claim
    mech = ((spec.get("purpose") or {}).get("mechanism")) if isinstance(spec.get("purpose"), dict) else ""
    return " ".join(str(mech or "").split())


def figures_staleness(ws_root) -> dict:
    """Per-study figure staleness, read from the figure-build manifest
    (``.pbg/figures/manifest.json``, written by ``scripts/build_all_figures.py``).

    A study is STALE when any of its figure nodes' declared input files (a saved
    loom view, a composite spec, a sim script) hash differently than when the
    figure was last built — i.e. the downloadable figure is out of date and the
    incremental builder would rebuild it. Returns ``{study: reason}``; empty when
    no manifest exists (the incremental pipeline hasn't run). Never raises — a
    freshness signal must never break the figures response."""
    import hashlib
    import json as _json

    ws_root = Path(ws_root).resolve()
    try:
        manifest = _json.loads((ws_root / ".pbg" / "figures" / "manifest.json").read_text())
    except (OSError, ValueError):
        return {}

    def _hash(rel: str) -> Optional[str]:
        try:
            return hashlib.sha256((ws_root / rel).read_bytes()).hexdigest()[:16]
        except OSError:
            return None

    stale: dict[str, str] = {}
    for key, rec in (manifest.items() if isinstance(manifest, dict) else []):
        study = str(key).split("/", 1)[0]
        if study in stale:
            continue
        for rel, recorded in (rec.get("inputs") or {}).items():
            if _hash(rel) != recorded:
                stale[study] = f"{rel} changed since last build"
                break
    return stale


def kick_figure_build(ws_root, inv_dir) -> bool:
    """Launch the investigation's declared incremental figure build in the
    BACKGROUND, so a saved loom view is reflected in the download with no manual
    rebuild — transparently. The build (investigation.yaml ``figures_build:``) is
    single-flight + self-coalescing (it re-checks for saves made while it runs),
    so this is safe to fire on every save. Returns True if launched. Never raises
    — a background figure rebuild must never break the save that triggered it."""
    import shlex
    import subprocess
    import sys as _sys

    import yaml as _yaml
    try:
        inv = _yaml.safe_load((Path(inv_dir) / "investigation.yaml").read_text()) or {}
        fb = inv.get("figures_build")
        if not fb:
            return False
        cmd = fb if isinstance(fb, str) else (fb.get("command")
                                              or f"python {fb.get('script', 'scripts/build_all_figures.py')}")
        parts = shlex.split(cmd)
        if parts and parts[0] == "python":  # resolve to the workspace's own python
            base = Path(ws_root).name.split("--")[0]
            for c in (Path(ws_root) / ".venv" / "bin" / "python",
                      Path(ws_root).parent / base / ".venv" / "bin" / "python"):
                if c.exists():
                    parts[0] = str(c)
                    break
            else:
                parts[0] = _sys.executable
        subprocess.Popen(parts, cwd=str(ws_root),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)  # detached: outlives the request
        return True
    except Exception:  # noqa: BLE001
        return False


def build_investigation_figures(ws_root, name: str) -> dict:
    """Resolve ``name``'s figures.

    Returns::

        {
          "composites": [ {study, number, title, caption, order,
                           svg_rel, png_rel|None, stale, stale_reason?}, … ],
          "files":      [ {study, arcname, rel_path}, … ], # EVERY figure file
          "n_composites": int,
          "stale":      [ study, … ],   # studies whose figures are out of date
          "n_stale":    int,
        }

    ``*_rel`` paths are workspace-root-relative POSIX strings; the API/publish
    layers turn them into live vs snapshot URLs. ``stale`` reflects whether a
    figure's declared inputs changed since it was last built (see
    :func:`figures_staleness`) — so the download can say so instead of silently
    serving stale bytes.
    """
    ws_root = Path(ws_root).resolve()  # absolute → relative_to(ws_root) is safe when callers pass '.'
    inv = _load_investigation(ws_root, name) or {}
    slugs = investigation_member_slugs(inv)

    overrides: dict[str, dict] = {}
    for f in (inv.get("figures") or []):
        if isinstance(f, dict) and f.get("study"):
            overrides[str(f["study"])] = f

    composites: list[dict] = []
    files: list[dict] = []
    for slug in slugs:
        ov = overrides.get(slug, {})
        if ov.get("include") is False:
            continue
        sdir, spec = _load_study(ws_root, slug)
        if sdir is None:
            continue
        imgs = _image_files(sdir, spec)
        for p in imgs:
            try:
                rel = p.relative_to(ws_root).as_posix()
            except ValueError:
                continue
            files.append({"study": slug, "arcname": f"{slug}/{p.name}", "rel_path": rel})

        # Composite(s): figure_<N>.svg (the post-study stitched figure).
        slug_num = _SLUG_NUM_RE.match(slug)
        for csvg in imgs:
            m = _COMPOSITE_RE.match(csvg.stem)
            if not m or csvg.suffix.lower() != ".svg":
                continue
            number = ov.get("number") or int(m.group(1) if m else (slug_num.group(1) if slug_num else 0))
            png = csvg.with_suffix(".png")
            try:
                svg_rel = csvg.relative_to(ws_root).as_posix()
                png_rel = png.relative_to(ws_root).as_posix() if png.exists() else None
            except ValueError:
                continue
            composites.append({
                "study": slug,
                "number": number,
                "title": str(ov.get("title") or spec.get("title") or slug),
                "caption": str(ov.get("caption") or _caption_for(spec)),
                "order": ov.get("order", number),
                "svg_rel": svg_rel,
                "png_rel": png_rel,
            })

    composites.sort(key=lambda c: (c["order"], c["number"]))
    stale = figures_staleness(ws_root)
    for c in composites:
        c["stale"] = c["study"] in stale
        if c["stale"]:
            c["stale_reason"] = stale[c["study"]]
    # Studies with ANY downloadable output (on-disk figures OR native-gallery /
    # run viz.json panels) — so the investigation ↓ figures button enables even
    # when a study's figures are interactive HTML rather than static images.
    n_output_studies = sum(1 for s in slugs if study_has_outputs(ws_root, s))
    return {"composites": composites, "files": files, "n_composites": len(composites),
            "n_output_studies": n_output_studies,
            "stale": sorted(stale.keys()), "n_stale": len(stale)}


_EXT_MIME = {"svg": "image/svg+xml", "png": "image/png"}


def resolve_figure_file(ws_root, name: str, number: int, ext: str) -> Optional[Path]:
    """The composite figure file for ``Figure <number>`` in ``.<ext>`` (svg|png),
    or ``None``. Backs ``GET /api/investigation/<slug>/figure/<n>.<ext>``."""
    ext = ext.lower().lstrip(".")
    if ext not in _EXT_MIME:
        return None
    ws_root = Path(ws_root).resolve()  # absolute → relative_to(ws_root) is safe when callers pass '.'
    for c in build_investigation_figures(ws_root, name)["composites"]:
        if int(c["number"]) != int(number):
            continue
        rel = c["svg_rel"] if ext == "svg" else c.get("png_rel")
        if not rel:
            return None
        p = ws_root / rel
        return p if p.is_file() else None
    return None


_GALLERY_EXT = {".html", ".svg", ".png", ".gif", ".jpg", ".jpeg", ".webp"}


def _fig_label(text: str, fallback: str) -> str:
    """A figure's display label — the native header-band title (styled
    ``line-height:1.25``) when present in a rendered HTML panel, else the fallback."""
    m = re.search(r'line-height:1\.25">([^<]+)<', text or "")
    return (m.group(1).strip() if m else "") or fallback


_GALLERY_CSS = (
    ":root{--ink:#1e293b;--soft:#475569;--muted:#94a3b8;--line:#e2e8f0;--bg:#f1f5f9;--teal:#0d9488}"
    "*{box-sizing:border-box}body{margin:0;font-family:Inter,system-ui,sans-serif;color:var(--ink);background:var(--bg)}"
    ".wrap{display:flex;align-items:flex-start;max-width:1400px;margin:0 auto}"
    "nav{position:sticky;top:0;align-self:flex-start;width:300px;height:100vh;overflow:auto;"
    "padding:20px 14px;border-right:1px solid var(--line);background:#fff;font-size:13px}"
    "nav h1{font-size:15px;margin:0 0 4px}nav .sub{color:var(--soft);font-size:12px;margin:0 0 14px}"
    "nav a{display:block;color:var(--soft);text-decoration:none;padding:3px 8px;border-radius:6px;line-height:1.35}"
    "nav a:hover{background:var(--bg);color:var(--ink)}nav .s{margin-top:10px;font-weight:600;color:var(--ink)}"
    "nav .f{padding-left:18px;font-size:12px}main{flex:1;min-width:0;padding:22px 26px}"
    ".grp{scroll-margin-top:14px}.grp>h2{font-size:17px;margin:26px 0 2px}.grp>.role{color:var(--soft);font-size:12.5px;margin:0 0 12px}"
    ".card{background:#fff;border:1px solid var(--line);border-radius:12px;margin:14px 0;overflow:hidden;scroll-margin-top:14px}"
    ".card .bar{display:flex;align-items:center;gap:10px;padding:9px 14px;border-bottom:1px solid var(--line);background:#fcfdfe}"
    ".card .bar .name{font-weight:600;font-size:13px}"
    ".card .bar .dl{margin-left:auto;font:inherit;font-size:12px;cursor:pointer;background:#fff;text-decoration:none;color:var(--teal);"
    "border:1px solid var(--teal);border-radius:999px;padding:3px 11px;white-space:nowrap}"
    ".card .bar .dl+.dl{margin-left:0}"
    ".card .bar .dl:hover{background:var(--teal);color:#fff}.card .bar .dl[disabled]{opacity:.6;cursor:default}"
    ".card iframe,.card img{width:100%;border:0;display:block}.card img{padding:14px;background:#fff}"
    ".hdr{padding:24px 26px 0}.hdr h1{font-size:22px;margin:0 0 4px}.hdr p{color:var(--soft);font-size:13.5px;max-width:860px;margin:0}"
    # --- mobile: the side menu becomes an off-canvas drawer; images go full-width ---
    ".menu-btn{display:none;position:fixed;top:12px;left:12px;z-index:65;align-items:center;gap:6px;"
    "font:inherit;font-size:13px;font-weight:600;cursor:pointer;border:1px solid var(--line);"
    "background:#fff;color:var(--soft);border-radius:8px;padding:8px 12px;box-shadow:0 2px 8px rgba(0,0,0,.1)}"
    ".menu-btn:active{background:var(--bg)}"
    ".backdrop{display:none;position:fixed;inset:0;background:rgba(15,23,42,.45);z-index:55}"
    ".backdrop.show{display:block}"
    "@media(max-width:760px){"
    ".wrap{display:block;max-width:none}"
    ".menu-btn{display:inline-flex}"
    "nav{position:fixed;top:0;left:0;z-index:60;width:84%;max-width:320px;height:100vh;"
    "transform:translateX(-100%);transition:transform .25s ease;will-change:transform;"
    "box-shadow:0 0 28px rgba(0,0,0,.22)}"
    "nav.open{transform:none}"
    "nav a{padding:10px 12px;line-height:1.3}nav .f{padding-left:22px;font-size:12.5px}"
    "main{padding:58px 12px 28px}"
    ".hdr{padding:0 2px 2px}.hdr h1{font-size:19px}.hdr p{font-size:13px}"
    ".grp>h2{font-size:16px;margin:22px 0 2px}"
    ".card{margin:12px 0;border-radius:10px}.card img{padding:6px}"
    ".card .bar{padding:9px 12px}"
    "#dl-zip-btn{top:auto!important;bottom:14px!important;right:14px!important}"
    "}"
)


# Mobile drawer toggle for the side menu. On phones the nav is an off-canvas
# drawer (CSS @media above); this opens/closes it and closes it after a jump link
# is tapped so the chosen figure is immediately in view. Placed in the body BEFORE
# the zip button so it is kept when `_indexHtml()` strips the zip control from the
# downloaded copy — the zipped gallery stays mobile-friendly too.
_GALLERY_NAV_JS = (
    "<script>"
    "function __figToggleNav(){var n=document.getElementById('fignav'),"
    "b=document.getElementById('figbackdrop');if(!n)return;var o=n.classList.toggle('open');"
    "if(b)b.classList.toggle('show',o);var t=document.querySelector('.menu-btn');"
    "if(t)t.setAttribute('aria-expanded',o?'true':'false');}"
    "function __figCloseNav(){var n=document.getElementById('fignav'),"
    "b=document.getElementById('figbackdrop');if(n)n.classList.remove('open');"
    "if(b)b.classList.remove('show');var t=document.querySelector('.menu-btn');"
    "if(t)t.setAttribute('aria-expanded','false');}"
    "document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('#fignav a');"
    "if(a)__figCloseNav();});"
    "document.addEventListener('keydown',function(e){if(e.key==='Escape')__figCloseNav();});"
    "</script>"
)


# A fixed top-right "download this page as .html" control for the standalone
# gallery — so the HTML can be saved without hunting for an Export menu. Prefers
# the current URL's served bytes; falls back to serializing the live DOM.
_GALLERY_DL_BTN = r"""<button id="dl-zip-btn" onclick="__dlFiguresZip(this)" title="Download every figure in this gallery as a .zip (one file per figure, grouped by study)" style="position:fixed;top:14px;right:16px;z-index:50;font:inherit;font-size:12.5px;cursor:pointer;border:1px solid var(--line);background:#fff;color:var(--soft);border-radius:8px;padding:7px 11px;box-shadow:0 2px 8px rgba(0,0,0,0.08);white-space:nowrap">&#8595; figures (zip)</button><script>
(function(){
  // Build a .zip of every figure IN THE BROWSER, by FETCHING each figure's src. This works
  // whether the figures are inlined as data: URIs (the live standalone gallery) OR published as
  // relative files alongside this page (the read-only snapshot) — fetch() resolves both a data:
  // URI and a same-origin relative URL. A browsable index.html (this page, minus the download
  // control) is included so the zip opens as a gallery with each figure next to it.
  function _ensureJSZip(){
    if(window.JSZip) return Promise.resolve(window.JSZip);
    return new Promise(function(res,rej){ var s=document.createElement('script');
      s.src='https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js';
      s.onload=function(){ window.JSZip?res(window.JSZip):rej(new Error('JSZip missing')); };
      s.onerror=function(){ rej(new Error('JSZip failed to load')); }; document.head.appendChild(s); });
  }
  var _EXT={'image/svg+xml':'svg','image/png':'png','image/gif':'gif','image/jpeg':'jpg','image/webp':'webp','text/html':'html'};
  function _slug(t){ return String(t==null?'':t).trim().replace(/[^\w.-]+/g,'-').replace(/^-+|-+$/g,'').slice(0,80)||'figure'; }
  // The in-zip path: a relative snapshot src is already "<study>/<file>.<ext>" — keep it so the
  // bundled index.html's links resolve; a data: URI has no name, so derive it from study + label.
  function _arc(src, study, label, mime){
    if(src.indexOf('data:')===0){ return study+'/'+label+'.'+(_EXT[(mime||'').split(';')[0]]||'bin'); }
    var p=src.split('?')[0].split('#')[0]; try{ p=decodeURIComponent(p); }catch(e){}
    if(/^(https?:)?\/\//.test(p)||p.charAt(0)==='/'){ var parts=p.replace(/^.*?:\/\/[^/]+/,'').split('/').filter(Boolean); p=parts.slice(-2).join('/'); }
    return p.replace(/^\.?\/+/,'')||(study+'/'+label); }
  function _indexHtml(){ var d=document.documentElement.cloneNode(true);
    try{ var b=d.querySelector('#dl-zip-btn'); if(b){ var nx=b.nextElementSibling; b.parentNode.removeChild(b); if(nx&&nx.tagName==='SCRIPT') nx.parentNode.removeChild(nx); } }catch(e){}
    return '<!doctype html>\n'+d.outerHTML; }
  window.__dlFiguresZip=function(btn){ var old=btn?btn.textContent:''; if(btn){btn.disabled=true;btn.textContent='zipping…';}
    _ensureJSZip().then(function(JSZip){ var zip=new JSZip(), used={}, items=[];
      document.querySelectorAll('main section.grp').forEach(function(sec){ var h=sec.querySelector('h2'); var study=_slug(h?h.textContent:'study');
        sec.querySelectorAll('.card').forEach(function(card){ var m=card.querySelector('img[src],iframe[src]'); if(!m) return;
          var src=m.getAttribute('src'); if(!src) return; var nm=card.querySelector('.name');
          items.push({src:src, study:study, label:_slug(nm?nm.textContent:'figure')}); }); });
      if(!items.length){ if(btn){btn.disabled=false;btn.textContent=old;} alert('No figures found in this gallery.'); return; }
      try{ zip.file('index.html', _indexHtml()); }catch(e){}
      return Promise.all(items.map(function(it){
        return fetch(it.src).then(function(r){ if(!r.ok) throw 0; return r.blob(); }).then(function(blob){
          return blob.arrayBuffer().then(function(buf){ var arc=_arc(it.src, it.study, it.label, blob.type), base=arc, k=2;
            while(used[arc]){ var dot=base.lastIndexOf('.'); arc=dot>0?base.slice(0,dot)+'-'+k+base.slice(dot):base+'-'+k; k++; }
            used[arc]=1; zip.file(arc, buf); }); }).catch(function(){ /* unreachable figure — skip */ }); }))
      .then(function(){ return zip.generateAsync({type:'blob'}); }).then(function(blob){ var name=(document.title||'figures').replace(/[^\w.-]+/g,'_')||'figures';
        var a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=name+'.zip'; document.body.appendChild(a); a.click();
        setTimeout(function(){URL.revokeObjectURL(a.href);a.remove();},4000); if(btn){btn.disabled=false;btn.textContent=old;} });
    }).catch(function(e){ if(btn){btn.disabled=false;btn.textContent=old;} alert('Could not build the zip: '+((e&&e.message)||e)); }); };
})();
</script>"""


# Client-side "↓ PNG" for a single SVG figure card: fetch the figure's SVG text
# (resolves both a data: URI and a same-origin relative file), rasterize it onto a
# 2× canvas, and save a PNG. No server round-trip and no stored PNGs — so it works
# identically in the live standalone gallery and the published read-only snapshot.
_GALLERY_PNG_JS = r"""<script>
(function(){
  function _slug(t){ return String(t==null?'':t).trim().replace(/[^\w.-]+/g,'-').replace(/^-+|-+$/g,'').slice(0,80)||'figure'; }
  // Best-effort intrinsic size from an <svg> string: width/height (pt→px) else viewBox.
  function _dims(txt){ var w=0,h=0,m;
    m=/<svg[^>]*\bwidth="([\d.]+)(pt|px)?"/i.exec(txt); if(m) w=parseFloat(m[1])*(m[2]==='pt'?4/3:1);
    m=/<svg[^>]*\bheight="([\d.]+)(pt|px)?"/i.exec(txt); if(m) h=parseFloat(m[1])*(m[2]==='pt'?4/3:1);
    if(!(w>0&&h>0)){ var vb=/viewBox="\s*[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)/i.exec(txt); if(vb){ w=w||parseFloat(vb[1]); h=h||parseFloat(vb[2]); } }
    return [w,h]; }
  window.__dlFigPng=function(btn){
    var card=btn.closest('.card'); if(!card) return;
    var img=card.querySelector('img[src]'); if(!img){ alert('This figure cannot be converted to PNG.'); return; }
    var nm=card.querySelector('.name'); var fname=_slug(nm?nm.textContent:'figure')+'.png';
    var src=img.getAttribute('src'); var old=btn.textContent; btn.disabled=true; btn.textContent='rendering…';
    function fail(msg){ btn.disabled=false; btn.textContent=old; alert(msg||'Could not render this figure to PNG.'); }
    fetch(src).then(function(r){ if(!r.ok) throw 0; return r.text(); }).then(function(svgTxt){
      var d=_dims(svgTxt), w=d[0]||img.naturalWidth||img.clientWidth||1200, h=d[1]||img.naturalHeight||img.clientHeight||800, scale=2;
      var im=new Image();
      im.onload=function(){ try{
        var c=document.createElement('canvas'); c.width=Math.round(w*scale); c.height=Math.round(h*scale);
        var ctx=c.getContext('2d'); ctx.fillStyle='#fff'; ctx.fillRect(0,0,c.width,c.height); ctx.drawImage(im,0,0,c.width,c.height);
        c.toBlob(function(blob){ if(!blob){ fail(); return; }
          var a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=fname; document.body.appendChild(a); a.click();
          setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); },4000); btn.disabled=false; btn.textContent=old;
        },'image/png'); }catch(e){ fail(); } };
      im.onerror=function(){ fail(); };
      im.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svgTxt);
    }).catch(function(){ fail('Could not load this figure to convert.'); });
  };
})();
</script>"""


def figures_gallery_index_html(inv_name: str, groups: list[tuple[str, Optional[str], list[tuple[str, str, bool]]]]) -> str:
    """One navigable ``index.html`` for a figures export. ``groups`` is an ordered
    list of ``(heading, subtitle_or_None, [(arcname, label, is_html), …])``. Each
    figure is shown inline (HTML via a lazy iframe, image via ``<img>``) with its
    own download link, and the left sidebar jumps to each group. Arcnames are the
    in-zip relative paths, so the page works wherever the zip is extracted."""
    n_fig = sum(len(items) for _, _, items in groups)
    nav, body = [], []
    for heading, subtitle, items in groups:
        gid = re.sub(r"[^A-Za-z0-9_-]+", "-", heading).strip("-") or "group"
        nav.append(f'<div class="s"><a href="#{gid}">{_escape(heading)}</a></div>')
        body.append(f'<section class="grp" id="{gid}"><h2>{_escape(heading)}</h2>'
                    + (f'<p class="role">{_escape(subtitle)}</p>' if subtitle else ""))
        for arc, label, is_html in items:
            aid = re.sub(r"[^A-Za-z0-9_-]+", "-", arc).strip("-")
            nav.append(f'<a class="f" href="#{aid}">{_escape(label)}</a>')
            if is_html:
                tall = any(k in arc for k in ("three-view", "energy-budget", "internalization", "window", "network"))
                media = f'<iframe loading="lazy" src="{_escape(arc)}" height="{900 if tall else 640}"></iframe>'
            else:
                media = f'<img loading="lazy" src="{_escape(arc)}" alt="{_escape(label)}">'
            # Offer a rasterized ↓ PNG next to the native download for SVG figures
            # (client-side canvas conversion, so it works for both the inline-data:
            # standalone gallery and the relative-file snapshot).
            lo = arc.lower().split("?")[0]
            is_svg = (not is_html) and ("image/svg" in lo or lo.endswith(".svg"))
            png_btn = ('<button class="dl png" type="button" onclick="__dlFigPng(this)" '
                       'title="Download this figure as a PNG raster">&#8595; PNG</button>') if is_svg else ""
            # Name the download button after the figure's real format (SVG / HTML /
            # PNG…) instead of a generic "download". The source is a data: URI in the
            # standalone gallery (read the MIME) and a relative file in the zip/snapshot
            # (read the extension); unknown → fall back to "download".
            if lo.startswith("data:"):
                _mime = lo[5:].split(";")[0].split(",")[0]
                fmt = {"image/svg+xml": "svg", "image/png": "png", "image/gif": "gif",
                       "image/jpeg": "jpg", "image/webp": "webp", "text/html": "html"}.get(
                    _mime, "html" if is_html else "")
            else:
                _base = lo.rsplit("/", 1)[-1]
                fmt = _base.rsplit(".", 1)[-1] if "." in _base else ("html" if is_html else "")
            dl_txt = fmt.upper() if fmt else "download"
            dl_title = f"Download this figure ({fmt})" if fmt else "Download this figure"
            body.append(f'<div class="card" id="{aid}"><div class="bar"><span class="name">{_escape(label)}</span>'
                        f'{png_btn}<a class="dl" href="{_escape(arc)}" download title="{_escape(dl_title)}">'
                        f'&#8595; {_escape(dl_txt)}</a></div>{media}</div>')
        body.append("</section>")
    hdr = (f'<div class="hdr"><h1>{_escape(inv_name)} &mdash; figure gallery</h1>'
           f'<p>{n_fig} figures across {len(groups)} studies. Use the list on the left to jump to any '
           f'study; each figure has its own &#8595; download.</p></div>')
    return (f'<!doctype html><html lang=en><head><meta charset=utf-8>'
            f'<meta name=viewport content="width=device-width,initial-scale=1">'
            f'<title>{_escape(inv_name)} — figure gallery</title>'
            f'<link rel=preconnect href="https://fonts.googleapis.com">'
            f'<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap" rel=stylesheet>'
            f'<style>{_GALLERY_CSS}</style></head><body>'
            f'<button class="menu-btn" onclick="__figToggleNav()" aria-expanded="false" '
            f'aria-controls="fignav" aria-label="Show or hide the figure list">&#9776; Figures</button>'
            f'<div id="figbackdrop" class="backdrop" onclick="__figCloseNav()"></div>'
            f'<div class="wrap">'
            f'<nav id="fignav"><h1>Figures</h1><p class="sub">{n_fig} figures &middot; {len(groups)} studies</p>'
            + "".join(nav) + '</nav><main>' + hdr + "".join(body) + '</main></div>'
            + _GALLERY_NAV_JS + _GALLERY_DL_BTN + _GALLERY_PNG_JS + '</body></html>')


def build_figures_gallery_page(ws_root, name: str) -> Optional[str]:
    """A STANDALONE (self-contained) HTML figure gallery for one investigation —
    every member study's figure files embedded inline as ``data:`` URIs, grouped
    by study, so the page opens in the browser with no further requests. Reuses
    :func:`figures_gallery_index_html` (the same gallery the zip ships). Returns
    ``None`` when the investigation has no displayable figures. Backs
    ``GET /api/investigation/<slug>/figures.html`` (the "open figures in the
    browser" action)."""
    import base64

    _MIME = {
        ".svg": "image/svg+xml", ".png": "image/png", ".gif": "image/gif",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
        # charset=utf-8 so the nested figure iframe decodes as UTF-8, not Latin-1
        # (a bare text/html data URI mojibakes scientific Unicode: —, ✓, Δ, →, ±).
        ".html": "text/html;charset=utf-8",
    }
    ws_root = Path(ws_root).resolve()
    figs = build_investigation_figures(ws_root, name)
    entries = figs.get("files") or []
    composites = figs.get("composites") or []
    inv = _load_investigation(ws_root, name) or {}
    slugs = investigation_member_slugs(inv)

    seen_arc: set[str] = set()
    written_src: set[Path] = set()
    # slug -> list of (data_uri, label, is_html, stem) — stem drives per-study dedup.
    gallery: "dict[str, list[tuple[str, str, bool, str]]]" = {}
    final_items: "list[tuple[str, str, bool, str]]" = []

    def _inline(src: Path) -> "Optional[str]":
        suf = src.suffix.lower()
        if suf not in _GALLERY_EXT or not src.is_file():
            return None
        try:
            raw = src.read_bytes()
        except OSError:
            return None
        return "data:" + _MIME.get(suf, "application/octet-stream") + ";base64," + \
            base64.b64encode(raw).decode("ascii")

    def _label(arc: str, src: "Optional[Path]", is_html: bool) -> str:
        stem = Path(arc).stem
        if is_html and src is not None:
            try:
                return _fig_label(src.read_text(errors="replace"), stem)
            except OSError:
                return stem
        if stem == "model-loom":
            return "Model structure (loom)"
        return stem.replace("-", " ").replace("_", " ").strip() or stem

    # 1. Declared panels (skip the stitched figure_<N>, which go to Final figures).
    for e in entries:
        if _COMPOSITE_RE.match(Path(e["rel_path"]).stem):
            continue
        arc = e["arcname"]
        if arc in seen_arc:
            continue
        src = ws_root / str(e.get("rel_path") or "")
        du = _inline(src)
        if du is None:
            continue
        seen_arc.add(arc)
        try:
            written_src.add(src.resolve())
        except OSError:
            pass
        is_html = Path(arc).suffix.lower() == ".html"
        gallery.setdefault(str(e.get("study") or ""), []).append(
            (du, _label(arc, src, is_html), is_html, Path(arc).stem))

    # 2. Composites -> Final figures.
    for c in composites:
        for rel in (c.get("svg_rel"), c.get("png_rel")):
            if not rel:
                continue
            du = _inline(ws_root / rel)
            if du is None:
                continue
            is_svg = str(rel).endswith(".svg")
            label = ("Figure " + str(c.get("number")) + " — " + str(c.get("title"))) \
                if is_svg else Path(rel).stem
            final_items.append((du, label, False, Path(rel).stem))

    # 3. Native-gallery outputs per study (committed viz/ + the latest run's
    #    viz.json HTML panels) — the SAME interactive-HTML figures the figures.zip
    #    ships. Without this, an investigation whose figures are interactive HTML
    #    (not declared ``visualizations:``) rendered an empty gallery -> 404.
    for slug in slugs:
        try:
            for p, arc in study_output_files(ws_root, slug):
                try:
                    if p.resolve() in written_src:
                        continue
                except OSError:
                    pass
                zarc = slug + "/" + arc
                if zarc in seen_arc:
                    continue
                du = _inline(p)
                if du is None:
                    continue
                seen_arc.add(zarc)
                is_html = p.suffix.lower() == ".html"
                gallery.setdefault(slug, []).append(
                    (du, _label(zarc, p, is_html), is_html, p.stem))
            for pname, html in study_output_html_panels(ws_root, slug).items():
                arc = slug + "/visualizations/" + _safe_panel_name(pname)
                if arc in seen_arc:
                    continue
                seen_arc.add(arc)
                du = "data:text/html;charset=utf-8;base64," + base64.b64encode(html.encode("utf-8")).decode("ascii")
                gallery.setdefault(slug, []).append((du, _fig_label(html, pname), True, Path(pname).stem))
        except Exception:  # noqa: BLE001 — one bad study never breaks the gallery
            continue

    # Assemble groups: Final first, then each study in member order; dedup a study's
    # items by stem (a committed viz/<name>.html and its re-rendered run panel are
    # one figure). Strip the stem before handing groups to the renderer (3-tuples).
    def _dedup(items: "list[tuple[str, str, bool, str]]") -> "list[tuple[str, str, bool]]":
        seen_stems: set[str] = set()
        out: list = []
        for du, label, is_html, stem in items:
            if stem in seen_stems:
                continue
            seen_stems.add(stem)
            out.append((du, label, is_html))
        return out

    groups: list = []
    if final_items:
        groups.append(("Final figures", None, _dedup(final_items)))
    for slug in slugs:
        items = gallery.get(slug)
        if not items:
            continue
        _, spec = _load_study(ws_root, slug)
        groups.append((str(spec.get("title") or slug), slug, _dedup(items)))
    if not groups:
        return None
    return figures_gallery_index_html(name, groups)


def build_figures_zip(ws_root, name: str) -> Optional[bytes]:
    """Zip EVERY figure file across the investigation's member studies, with a
    navigable ``index.html`` at the root (a sidebar table of contents → each figure
    shown inline with its own download link). The per-study PANELS are arranged
    ``<study>/<filename>``; the post-study stitched figures (``figure_<N>.{svg,png}``)
    are ALSO collected together into a single top-level ``final/`` folder so the
    finished figures sit side by side, not buried one-per-study. Returns ``None``
    when the investigation has no figure files. Backs
    ``GET /api/investigation/<slug>/figures.zip``."""
    ws_root = Path(ws_root).resolve()  # absolute → relative_to(ws_root) is safe when callers pass '.'
    figs = build_investigation_figures(ws_root, name)
    entries = figs["files"]
    composites = figs["composites"]
    inv = _load_investigation(ws_root, name) or {}
    slugs = investigation_member_slugs(inv)
    buf = io.BytesIO()
    wrote = False
    # Gallery index: displayable figures grouped by study, in member order.
    gallery: dict[str, list[tuple[str, str, bool]]] = {}
    final_items: list[tuple[str, str, bool]] = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        seen: set[str] = set()
        written_src: set[Path] = set()   # resolved disk paths already in the zip

        def _write(src: Path, arc: str) -> bool:
            nonlocal wrote
            if arc in seen or not src.is_file():
                return False
            seen.add(arc)
            try:
                zf.write(src, arc)
                wrote = True
                try:
                    written_src.add(src.resolve())
                except OSError:
                    pass
                return True
            except OSError:
                return False

        def _record(bucket: list, arc: str, src: Optional[Path] = None, label: Optional[str] = None) -> None:
            suf = Path(arc).suffix.lower()
            if suf not in _GALLERY_EXT:
                return
            is_html = suf == ".html"
            if label is None:
                stem = Path(arc).stem
                if is_html and src:
                    try:
                        label = _fig_label(src.read_text(errors="replace"), stem)
                    except OSError:
                        label = stem
                elif stem == "model-loom":
                    label = "Model structure (loom)"
                else:
                    label = stem.replace("-", " ").replace("_", " ").strip() or stem
            bucket.append((arc, label, is_html))

        # Panels, per study — but NOT the stitched figure_<N> (those go to final/).
        for e in entries:
            if _COMPOSITE_RE.match(Path(e["rel_path"]).stem):
                continue
            src = ws_root / e["rel_path"]
            if _write(src, e["arcname"]):
                _record(gallery.setdefault(e["study"], []), e["arcname"], src)

        # final/: every stitched figure together, figure_<N>.{svg,png}.
        for c in composites:
            for rel in (c.get("svg_rel"), c.get("png_rel")):
                if rel and _write(ws_root / rel, f"final/{Path(rel).name}"):
                    _record(final_items, f"final/{Path(rel).name}",
                            label=f"Figure {c.get('number')} — {c.get('title')}" if rel.endswith(".svg") else Path(rel).stem)

        # Native-gallery outputs per study (committed viz/ + the latest run's
        # viz.json panels) — so studies whose figures are interactive HTML, not
        # static images, are included too. Mirrors build_study_outputs_zip.
        for slug in slugs:
            try:
                for p, arc in study_output_files(ws_root, slug):
                    # Skip a file already in the zip via a DECLARED figure (same file,
                    # different arcname) so declared-html studies aren't double-added.
                    try:
                        if p.resolve() in written_src:
                            continue
                    except OSError:
                        pass
                    zip_arc = f"{slug}/{arc}"
                    if _write(p, zip_arc):
                        _record(gallery.setdefault(slug, []), zip_arc, p)
                for pname, html in study_output_html_panels(ws_root, slug).items():
                    arc = f"{slug}/visualizations/{_safe_panel_name(pname)}"
                    if arc in seen:
                        continue
                    seen.add(arc)
                    try:
                        zf.writestr(arc, html)
                        wrote = True
                        _record(gallery.setdefault(slug, []), arc, label=_fig_label(html, pname))
                    except (OSError, ValueError):
                        pass
            except Exception:  # noqa: BLE001 — one bad study never breaks the zip
                continue

        # The navigable index: a sidebar TOC → each figure inline + download.
        try:
            groups: list[tuple[str, Optional[str], list[tuple[str, str, bool]]]] = []
            if final_items:
                groups.append(("Final figures", None, final_items))
            for slug in slugs:
                items = gallery.get(slug)
                if not items:
                    continue
                # Dedup by figure stem: a committed viz/<name>.html and the re-rendered
                # visualizations/<name>.html run panel are the same figure — keep the first.
                seen_stems: set[str] = set()
                deduped = []
                for arc, label, is_html in items:
                    st = Path(arc).stem
                    if st in seen_stems:
                        continue
                    seen_stems.add(st)
                    deduped.append((arc, label, is_html))
                _, spec = _load_study(ws_root, slug)
                groups.append((str(spec.get("title") or slug), slug, deduped))
            if groups:
                zf.writestr("index.html", figures_gallery_index_html(name, groups))
                wrote = True
        except Exception:  # noqa: BLE001 — the index must never break the zip
            pass
    return buf.getvalue() if wrote else None


def study_figure_files(ws_root, slug: str) -> list[Path]:
    """Every declared image-figure file on a single study (panels + its own
    composite). Backs the study-scoped ``↓ figures``."""
    ws_root = Path(ws_root).resolve()  # absolute → relative_to(ws_root) is safe when callers pass '.'
    sdir, spec = _load_study(ws_root, slug)
    if sdir is None:
        return []
    return _image_files(sdir, spec)


def build_study_figures_zip(ws_root, slug: str) -> Optional[bytes]:
    """Zip a single study's figures (flat, ``<filename>``), or ``None`` when the
    study has none. Backs ``GET /api/study/<slug>/figures.zip``."""
    imgs = study_figure_files(ws_root, slug)
    if not imgs:
        return None
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        seen: set[str] = set()
        for p in imgs:
            if p.name in seen or not p.is_file():
                continue
            seen.add(p.name)
            try:
                zf.write(p, p.name)
            except OSError:
                continue
    return buf.getvalue()


def study_output_files(ws_root, slug: str) -> list[tuple[Path, str]]:
    """``(abs_path, arcname)`` for a study's downloadable OUTPUT FILES ON DISK:
    image figures (under ``figures/``), embedded HTML report pages + their sibling
    ``viz/`` assets, and every committed native-gallery panel under the study's
    ``viz/`` directory (under ``viz/…``). Backs the study-scoped ``↓ figures`` /
    ``↓ outputs`` — a superset of ``study_figure_files``.

    Three disk sources, deduped by arcname:

    * ``figures/<file>`` — declared static-image ``visualizations[]``.
    * ``viz/…`` from ``embed_visualizations[].url`` entries pointing at this
      study's own ``/studies/<slug>/viz/…`` (a self-contained dashboard is just
      its ``index.html``; an asset-referencing viewer travels with the other files
      in its ``viz/`` directory).
    * ``viz/…`` — ANY file committed under the study's ``viz/`` directory. The
      declared ``visualizations[]`` are commonly interactive Visualization CLASSES
      (``address: local:<Class>``) whose rendered panels land here, not as a
      static image the resolver can see — so a study whose Visualizations tab
      clearly renders still has downloadable outputs. This is the future-proof
      catch-all: whatever the gallery shows on disk, the zip carries.

    In-memory panels rendered into a run's ``viz.json`` (never committed to disk)
    are added separately by :func:`study_output_html_panels`. Never raises."""
    ws_root = Path(ws_root).resolve()
    sdir, spec = _load_study(ws_root, slug)
    if sdir is None:
        return []
    out: list[tuple[Path, str]] = []
    seen: set[str] = set()

    def _add(p: Path, arc: str) -> None:
        if arc not in seen and p.is_file():
            seen.add(arc)
            out.append((p, arc))

    for p in _image_files(sdir, spec):
        _add(p, f"figures/{p.name}")
    prefix = f"/studies/{slug}/"
    for entry in (spec.get("embed_visualizations") or []):
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if not url.startswith(prefix):
            continue  # only this study's local viz outputs (skip remote/other-study URLs)
        html_path = (ws_root / url[1:]).resolve()
        try:
            html_path.relative_to(sdir)  # containment guard: never escape the study dir
        except ValueError:
            continue
        if not html_path.is_file():
            continue
        for f in sorted(html_path.parent.iterdir()):
            if f.is_file():
                _add(f, str(f.relative_to(sdir)))
    # Committed native-gallery panels: every file under the study's own viz/ dir.
    viz_dir = sdir / "viz"
    if viz_dir.is_dir():
        for f in sorted(viz_dir.rglob("*")):
            if f.is_file():
                _add(f, str(f.relative_to(sdir)))
    return out


def study_output_html_panels(ws_root, slug: str) -> dict:
    """``{panel_name: html}`` for the study's latest completed run — the exact
    native-gallery panels the Visualizations/Results tab renders from that run's
    ``.pbg/runs/<run_id>/viz.json``. These are rendered HTML strings that are NOT
    committed to disk, so they complement the on-disk files in
    :func:`study_output_files`. Returns ``{}`` when there is no completed run,
    no ``viz.json``, or on any error (never raises)."""
    try:
        from vivarium_workbench.lib.study_native_gallery import (
            build_study_native_gallery,
        )
        gallery = build_study_native_gallery(Path(ws_root), slug)
        panels = gallery.get("panels") or {}
        return {str(k): v for k, v in panels.items()
                if isinstance(v, str) and v.strip()}
    except Exception:  # noqa: BLE001 — a download helper must never raise
        return {}


def study_has_outputs(ws_root, slug: str) -> bool:
    """Whether a study has ANY downloadable visualization output — on-disk figures
    / viz panels OR rendered run ``viz.json`` panels. The single predicate shared by
    the ``↓ figures`` card gate (``has_figures``) and ``build_study_outputs_zip``, so
    the link shows exactly when the zip would have content. Never raises."""
    try:
        if study_output_files(ws_root, slug):
            return True
        return bool(study_output_html_panels(ws_root, slug))
    except Exception:  # noqa: BLE001
        return False


def _safe_panel_name(name: str) -> str:
    """A filesystem-safe ``<name>.html`` arcname for a rendered viz.json panel."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name)).strip("-_") or "panel"
    return stem if stem.lower().endswith(".html") else stem + ".html"


def build_study_outputs_zip(ws_root, slug: str) -> Optional[bytes]:
    """Zip a single study's downloadable outputs, or ``None`` when it has none.
    Backs ``GET /api/study/<slug>/outputs.zip``. Includes the on-disk files
    (image figures under ``figures/``, embedded HTML reports + their ``viz/``
    assets, and committed native-gallery panels under ``viz/``) PLUS the latest
    run's rendered native-gallery panels under ``visualizations/<name>.html`` —
    so whatever the study's Visualizations tab shows is downloadable."""
    items = study_output_files(ws_root, slug)
    panels = study_output_html_panels(ws_root, slug)
    if not items and not panels:
        return None
    seen_arc: set[str] = set()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for p, arc in items:
            if arc in seen_arc or not p.is_file():
                continue
            try:
                zf.write(p, arc)
                seen_arc.add(arc)
            except OSError:
                continue
        for name, html in panels.items():
            arc = f"visualizations/{_safe_panel_name(name)}"
            if arc in seen_arc:
                continue
            try:
                zf.writestr(arc, html)
                seen_arc.add(arc)
            except (OSError, ValueError):
                continue
    return buf.getvalue()


def build_study_figures_gallery_page(ws_root, slug: str) -> Optional[str]:
    """A STANDALONE (self-contained) HTML figure gallery for ONE study — its
    figure files embedded inline as ``data:`` URIs, so the page opens in the
    browser with no further requests. The study-scoped analog of
    :func:`build_figures_gallery_page`; reuses :func:`figures_gallery_index_html`
    (the same renderer the investigation gallery and the zip use). Returns
    ``None`` when the study has no displayable figures. Backs
    ``GET /api/study/<slug>/figures.html`` (the study "open figures in the
    browser" action, mirroring the investigation one)."""
    import base64

    _MIME = {
        ".svg": "image/svg+xml", ".png": "image/png", ".gif": "image/gif",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
        # charset=utf-8 so the nested figure iframe decodes as UTF-8, not Latin-1
        # (a bare text/html data URI mojibakes scientific Unicode: —, ✓, Δ, →, ±).
        ".html": "text/html;charset=utf-8",
    }
    ws_root = Path(ws_root).resolve()
    _, spec = _load_study(ws_root, slug)

    def _inline(src: Path) -> "Optional[str]":
        suf = src.suffix.lower()
        if suf not in _GALLERY_EXT or not src.is_file():
            return None
        try:
            raw = src.read_bytes()
        except OSError:
            return None
        return "data:" + _MIME.get(suf, "application/octet-stream") + ";base64," + \
            base64.b64encode(raw).decode("ascii")

    def _label(arc: str, src: "Optional[Path]", is_html: bool) -> str:
        stem = Path(arc).stem
        if is_html and src is not None:
            try:
                return _fig_label(src.read_text(errors="replace"), stem)
            except OSError:
                return stem
        if stem == "model-loom":
            return "Model structure (loom)"
        return stem.replace("-", " ").replace("_", " ").strip() or stem

    seen_arc: set[str] = set()
    items: "list[tuple[str, str, bool, str]]" = []
    # On-disk outputs: declared image panels (figures/…), embedded HTML reports +
    # viz assets, and committed native-gallery panels under viz/… — the SAME set
    # build_study_outputs_zip ships.
    try:
        for p, arc in study_output_files(ws_root, slug):
            if arc in seen_arc:
                continue
            du = _inline(p)
            if du is None:
                continue
            seen_arc.add(arc)
            is_html = p.suffix.lower() == ".html"
            items.append((du, _label(arc, p, is_html), is_html, p.stem))
        # The latest run's rendered viz.json HTML panels (never committed to disk).
        for pname, html in study_output_html_panels(ws_root, slug).items():
            arc = "visualizations/" + _safe_panel_name(pname)
            if arc in seen_arc:
                continue
            seen_arc.add(arc)
            du = "data:text/html;charset=utf-8;base64," + base64.b64encode(html.encode("utf-8")).decode("ascii")
            items.append((du, _fig_label(html, pname), True, Path(pname).stem))
    except Exception:  # noqa: BLE001 — a view helper must never raise
        pass

    # Dedup by stem (a committed viz/<name>.html and its re-rendered run panel are
    # one figure), mirroring build_figures_gallery_page's _dedup.
    seen_stems: set[str] = set()
    group_items: "list[tuple[str, str, bool]]" = []
    for du, label, is_html, stem in items:
        if stem in seen_stems:
            continue
        seen_stems.add(stem)
        group_items.append((du, label, is_html))
    if not group_items:
        return None
    title = str(spec.get("title") or slug)
    return figures_gallery_index_html(title, [(title, slug, group_items)])
