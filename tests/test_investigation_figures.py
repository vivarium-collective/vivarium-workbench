"""Unit tests for lib.investigation_figures (Investigation Figures feature)."""
import io
import zipfile

import yaml

from vivarium_workbench.lib import investigation_figures as figs


def _write(p, content):
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        p.write_bytes(content)
    else:
        p.write_text(content, encoding="utf-8")


def _make_ws(tmp_path, *, figures_block=None):
    """Minimal workspace: investigation 'inv' with two figure studies.

    fig-07 has a panel + a stitched composite (figure_7.svg + .png sibling);
    fig-99 has a panel but NO composite (exercises the panel-only path)."""
    inv = {"name": "inv", "title": "Inv", "studies": ["fig-07", "fig-99"]}
    if figures_block is not None:
        inv["figures"] = figures_block
    _write(tmp_path / "investigations" / "inv" / "investigation.yaml", yaml.safe_dump(inv))

    _write(tmp_path / "studies" / "fig-07" / "study.yaml", yaml.safe_dump({
        "name": "fig-07", "title": "Fig 7 — example", "claim": "seven works",
        "visualizations": [
            {"name": "7a", "address": "image:visualizations/panel-a.svg", "chart": "image"},
            {"name": "Figure 7 (composite)",
             "address": "image:visualizations/figure_7.svg", "chart": "image"},
        ],
    }))
    vd7 = tmp_path / "studies" / "fig-07" / "visualizations"
    _write(vd7 / "panel-a.svg", "<svg/>")
    _write(vd7 / "figure_7.svg", "<svg>composite7</svg>")
    _write(vd7 / "figure_7.png", b"\x89PNG\r\n\x1a\nfake")

    _write(tmp_path / "studies" / "fig-99" / "study.yaml", yaml.safe_dump({
        "name": "fig-99", "title": "Fig 99",
        "visualizations": [
            {"name": "99a", "address": "image:visualizations/only.svg", "chart": "image"},
        ],
    }))
    _write(tmp_path / "studies" / "fig-99" / "visualizations" / "only.svg", "<svg/>")
    return tmp_path


def test_autodiscovers_composites_and_panels(tmp_path):
    r = figs.build_investigation_figures(_make_ws(tmp_path), "inv")
    assert r["n_composites"] == 1
    c = r["composites"][0]
    assert c["study"] == "fig-07"
    assert c["number"] == 7                 # parsed from figure_7
    assert c["title"] == "Fig 7 — example"
    assert c["caption"] == "seven works"    # from study.claim
    assert c["png_rel"] and c["png_rel"].endswith("figure_7.png")  # sibling picked up
    # files = every panel + composite across BOTH member studies
    arcs = {f["arcname"] for f in r["files"]}
    assert arcs == {"fig-07/panel-a.svg", "fig-07/figure_7.svg", "fig-99/only.svg"}


def test_relative_ws_root_resolves(tmp_path, monkeypatch):
    # publish.py passes ws_root='.'; absolute-vs-relative relative_to() must not
    # silently drop every file (the bug that made snapshot staging emit nothing).
    _make_ws(tmp_path)
    monkeypatch.chdir(tmp_path)
    r = figs.build_investigation_figures(".", "inv")
    assert r["n_composites"] == 1
    assert len(r["files"]) == 3


def test_overrides_number_caption_order(tmp_path):
    ws = _make_ws(tmp_path, figures_block=[
        {"study": "fig-07", "number": 2, "caption": "custom", "order": 5},
    ])
    c = figs.build_investigation_figures(ws, "inv")["composites"][0]
    assert (c["number"], c["caption"], c["order"]) == (2, "custom", 5)


def test_include_false_hides_study(tmp_path):
    ws = _make_ws(tmp_path, figures_block=[{"study": "fig-07", "include": False}])
    r = figs.build_investigation_figures(ws, "inv")
    assert r["n_composites"] == 0
    assert all(f["study"] != "fig-07" for f in r["files"])  # its panels drop too


def test_investigation_zip_contents(tmp_path):
    blob = figs.build_figures_zip(_make_ws(tmp_path), "inv")
    assert blob
    names = set(zipfile.ZipFile(io.BytesIO(blob)).namelist())
    # Panels live under <study>/; the stitched composite figures are grouped under
    # final/ (svg + png), matching the downloadable bundle layout; plus a navigable
    # index.html gallery at the root.
    assert names == {
        "fig-07/panel-a.svg", "fig-99/only.svg",
        "final/figure_7.svg", "final/figure_7.png",
        "index.html",
    }


def test_study_zip_contents(tmp_path):
    ws = _make_ws(tmp_path)
    blob = figs.build_study_figures_zip(ws, "fig-07")
    names = set(zipfile.ZipFile(io.BytesIO(blob)).namelist())
    assert names == {"panel-a.svg", "figure_7.svg"}   # declared image viz only
    assert figs.build_study_figures_zip(ws, "no-such-study") is None


def _make_html_ws(tmp_path):
    """Investigation whose member study declares only INTERACTIVE (html) charts,
    the way a v2ecoli comparison study does (address: html:viz/<file>.html)."""
    _write(tmp_path / "investigations" / "inv" / "investigation.yaml",
           yaml.safe_dump({"name": "inv", "title": "Inv", "studies": ["html-01"]}))
    _write(tmp_path / "studies" / "html-01" / "study.yaml", yaml.safe_dump({
        "name": "html-01", "title": "HTML charts",
        "visualizations": [
            {"name": "mass", "address": "html:viz/mass.html", "chart": "html"},
            {"name": "flux", "address": "html:viz/flux.html", "chart": "html"},
        ],
    }))
    _write(tmp_path / "studies" / "html-01" / "viz" / "mass.html", "<html>mass</html>")
    _write(tmp_path / "studies" / "html-01" / "viz" / "flux.html", "<html>flux</html>")
    return tmp_path


def test_html_charts_count_as_figures(tmp_path):
    # An investigation of interactive HTML charts still reports a figure total
    # (drives n_figures → the `↓ figures` button shows) even with no image viz.
    r = figs.build_investigation_figures(_make_html_ws(tmp_path), "inv")
    arcs = {f["arcname"] for f in r["files"]}
    assert arcs == {"html-01/mass.html", "html-01/flux.html"}
    assert r["n_composites"] == 0            # html is a panel, never a stitched composite


def test_html_charts_ride_along_in_zip(tmp_path):
    # …and the `↓ figures` zip carries the HTML files (type-agnostic bundle).
    blob = figs.build_figures_zip(_make_html_ws(tmp_path), "inv")
    assert blob
    names = set(zipfile.ZipFile(io.BytesIO(blob)).namelist())
    assert names == {"html-01/mass.html", "html-01/flux.html", "index.html"}


def test_study_outputs_zip_includes_html_report(tmp_path):
    # A study whose output is an HTML dashboard (declared via embed_visualizations),
    # with a sibling asset in its viz/ dir. `↓ outputs` must bundle both.
    _write(tmp_path / "studies" / "dash-01" / "study.yaml", yaml.safe_dump({
        "name": "dash-01", "title": "Dashboard study",
        "embed_visualizations": [{"name": "dash", "url": "/studies/dash-01/viz/index.html"}],
    }))
    _write(tmp_path / "studies" / "dash-01" / "viz" / "index.html", "<html>dashboard</html>")
    _write(tmp_path / "studies" / "dash-01" / "viz" / "data.json", "{}")
    blob = figs.build_study_outputs_zip(tmp_path, "dash-01")
    assert blob is not None
    names = set(zipfile.ZipFile(io.BytesIO(blob)).namelist())
    assert "viz/index.html" in names           # the HTML report itself
    assert "viz/data.json" in names            # sibling assets travel with it
    # a study with neither figures nor embedded HTML → None
    _write(tmp_path / "studies" / "empty-01" / "study.yaml", yaml.safe_dump({"name": "empty-01"}))
    assert figs.build_study_outputs_zip(tmp_path, "empty-01") is None


def test_study_outputs_zip_includes_figures_too(tmp_path):
    # An image-figure study: outputs.zip is a superset of figures.zip, images
    # organized under figures/.
    ws = _make_ws(tmp_path)
    blob = figs.build_study_outputs_zip(ws, "fig-07")
    assert blob is not None
    names = set(zipfile.ZipFile(io.BytesIO(blob)).namelist())
    assert {"figures/panel-a.svg", "figures/figure_7.svg"} <= names


def test_outputs_include_committed_native_gallery_panel(tmp_path):
    # The common case: a study declares visualizations[] as interactive
    # Visualization CLASSES (address: local:<Class>) — NOT static image files the
    # figure resolver can see — whose rendered panel is committed under viz/. The
    # study's Visualizations tab clearly renders, so its outputs must be
    # downloadable (previously reported "no downloadable outputs").
    _write(tmp_path / "studies" / "cls-01" / "study.yaml", yaml.safe_dump({
        "name": "cls-01", "title": "Class-viz study",
        "visualizations": [{"name": "vent", "address": "local:VentReactorTimeseries"}],
    }))
    _write(tmp_path / "studies" / "cls-01" / "viz" / "vent.html", "<html>vent</html>")
    assert figs.study_has_outputs(tmp_path, "cls-01") is True
    names = {arc for _, arc in figs.study_output_files(tmp_path, "cls-01")}
    assert "viz/vent.html" in names
    blob = figs.build_study_outputs_zip(tmp_path, "cls-01")
    assert blob is not None
    assert "viz/vent.html" in set(zipfile.ZipFile(io.BytesIO(blob)).namelist())


def test_outputs_include_rendered_run_viz_json_panels(tmp_path):
    # A study with NO committed figures/viz on disk, but whose latest completed run
    # rendered native-gallery panels into .pbg/runs/<id>/viz.json (what the
    # Visualizations tab actually shows). Those panels must be downloadable too.
    run_id = "pkg.mod.gen__123__abc"
    _write(tmp_path / "studies" / "run-01" / "study.yaml", yaml.safe_dump({
        "name": "run-01", "title": "Run-panel study",
        "visualizations": [{"name": "decision", "address": "local:DecisionMap"}],
        "runs": [{"name": run_id, "status": "completed", "canonical": True}],
    }))
    _write(tmp_path / ".pbg" / "runs" / run_id / "viz.json",
           '{"decision-map": "<div>a real rendered plotly panel</div>"}')
    panels = figs.study_output_html_panels(tmp_path, "run-01")
    assert "decision-map" in panels
    assert figs.study_has_outputs(tmp_path, "run-01") is True
    blob = figs.build_study_outputs_zip(tmp_path, "run-01")
    assert blob is not None
    assert "visualizations/decision-map.html" in set(
        zipfile.ZipFile(io.BytesIO(blob)).namelist())


def test_study_truly_without_outputs_has_none(tmp_path):
    # A study with no figures, no committed viz, and no rendered run → no download.
    _write(tmp_path / "studies" / "bare-01" / "study.yaml",
           yaml.safe_dump({"name": "bare-01", "title": "Bare"}))
    assert figs.study_has_outputs(tmp_path, "bare-01") is False
    assert figs.build_study_outputs_zip(tmp_path, "bare-01") is None


def test_resolve_figure_file(tmp_path):
    ws = _make_ws(tmp_path)
    assert figs.resolve_figure_file(ws, "inv", 7, "svg").name == "figure_7.svg"
    assert figs.resolve_figure_file(ws, "inv", 7, "png").name == "figure_7.png"
    assert figs.resolve_figure_file(ws, "inv", 7, "gif") is None    # bad ext
    assert figs.resolve_figure_file(ws, "inv", 99, "svg") is None   # no composite


def test_missing_investigation_is_empty(tmp_path):
    _make_ws(tmp_path)
    assert figs.build_investigation_figures(tmp_path, "nope") == {
        "composites": [], "files": [], "n_composites": 0, "n_output_studies": 0,
        "stale": [], "n_stale": 0,
    }


def test_summary_carries_n_figures(tmp_path):
    # The investigation card gates its ↓ figures action on this count, which now
    # reflects EVERY downloadable figure file (panels + composites across member
    # studies), not just stitched composites — so a panel-only investigation still
    # gets the action. This ws has 3 figure files (fig-07: panel-a + figure_7;
    # fig-99: only).
    from vivarium_workbench.lib import investigation_status as ist
    ws = _make_ws(tmp_path)
    out = ist.build_iset_summary(ws, study_has_runs=lambda s, spec: False)
    row = [r for r in out if r["name"] == "inv"][0]
    assert row["n_figures"] == 3


def test_publish_staging_paths(tmp_path):
    # Locks the exact zip paths the frontend builds in snapshot mode:
    #   <base>/figures/<inv>/figures.zip  and  <base>/figures/studies/<slug>.zip
    ws = _make_ws(tmp_path)
    out_dir = tmp_path / "bundle"
    inv_zip = figs.build_figures_zip(ws, "inv")
    (out_dir / "figures" / "inv" / "figures.zip").parent.mkdir(parents=True)
    (out_dir / "figures" / "inv" / "figures.zip").write_bytes(inv_zip)
    for slug in ("fig-07", "fig-99"):
        blob = figs.build_study_figures_zip(ws, slug)
        assert blob is not None
        dst = out_dir / "figures" / "studies" / f"{slug}.zip"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob)
    assert (out_dir / "figures" / "inv" / "figures.zip").is_file()
    assert (out_dir / "figures" / "studies" / "fig-07.zip").is_file()
    assert (out_dir / "figures" / "studies" / "fig-99.zip").is_file()


def _make_path_field_ws(tmp_path):
    """Investigation whose study declares figures via the bare `path:` field
    (no `address:` scheme) — the non-canonical form some workspaces used. The
    figures must still count toward n_figures + ride along in the `↓ figures` zip."""
    _write(tmp_path / "investigations" / "inv" / "investigation.yaml",
           yaml.safe_dump({"name": "inv", "title": "Inv", "studies": ["pf-01"]}))
    _write(tmp_path / "studies" / "pf-01" / "study.yaml", yaml.safe_dump({
        "name": "pf-01", "title": "Path-field figures",
        "visualizations": [
            {"name": "pop", "path": "viz/pop.html"},
            {"name": "spatial", "path": "viz/spatial.html"},
        ],
    }))
    _write(tmp_path / "studies" / "pf-01" / "viz" / "pop.html", "<html>pop</html>")
    _write(tmp_path / "studies" / "pf-01" / "viz" / "spatial.html", "<html>spatial</html>")
    return tmp_path


def test_path_field_html_counts_as_figures(tmp_path):
    r = figs.build_investigation_figures(_make_path_field_ws(tmp_path), "inv")
    arcs = {f["arcname"] for f in r["files"]}
    assert arcs == {"pf-01/pop.html", "pf-01/spatial.html"}


def test_path_field_html_rides_along_in_zip(tmp_path):
    blob = figs.build_figures_zip(_make_path_field_ws(tmp_path), "inv")
    assert blob
    names = set(zipfile.ZipFile(io.BytesIO(blob)).namelist())
    assert names == {"pf-01/pop.html", "pf-01/spatial.html", "index.html"}


def test_figures_zip_index_is_navigable_gallery(tmp_path):
    # The ↓ figures zip carries a navigable index.html: a sidebar entry per study
    # and a card per figure that links to the in-zip file (iframe for HTML, download).
    blob = figs.build_figures_zip(_make_html_ws(tmp_path), "inv")
    zf = zipfile.ZipFile(io.BytesIO(blob))
    idx = zf.read("index.html").decode()
    names = set(zf.namelist())
    assert "<title>inv — figure gallery</title>" in idx
    # every src/download ref in the index resolves to a real zip member
    import re
    refs = set(re.findall(r'src="([^"#]+)"', idx)) | set(re.findall(r'href="([^"#]+)" download', idx))
    local = {r for r in refs if not r.startswith("http")}
    assert local and local <= names
    assert 'href="html-01/mass.html" download' in idx  # per-figure download link


def test_build_figures_gallery_page_embeds_figures_inline(tmp_path):
    """The standalone gallery (open-figures-in-browser) returns a self-contained
    HTML page with every figure embedded as a data: URI — no external file refs."""
    html = figs.build_figures_gallery_page(_make_ws(tmp_path), "inv")
    assert html is not None
    assert html.lstrip().lower().startswith("<!doctype html>")
    # declared figures are inlined as data: URIs (not relative in-zip paths), so
    # the page stands alone with no external requests
    assert "data:image/svg+xml;base64," in html
    assert 'src="data:' in html and "/studies/" not in html  # nothing links to a file path
    # the gallery names the investigation and groups by study
    assert "inv" in html
    assert "fig-07" in html and "fig-99" in html


def test_build_figures_gallery_page_none_without_figures(tmp_path):
    """No figures → None (the route turns this into a 404), never a broken page."""
    inv = {"name": "empty", "title": "Empty", "studies": []}
    _write(tmp_path / "investigations" / "empty" / "investigation.yaml",
           __import__("yaml").safe_dump(inv))
    assert figs.build_figures_gallery_page(tmp_path, "empty") is None


def test_gallery_has_download_zip_button(tmp_path):
    """The standalone gallery carries a top 'download figures (zip)' control that
    builds a .zip of every figure client-side from the inlined data: URIs — so the
    download actually contains the figures (the old 'download HTML' serialized the
    DOM and shipped a figure-less page)."""
    html = figs.build_figures_gallery_page(_make_ws(tmp_path), "inv")
    assert html is not None
    assert 'id="dl-zip-btn"' in html and "__dlFiguresZip" in html and "JSZip" in html
    # it FETCHES each figure's src (so it works for both inlined data: URIs in the live
    # standalone gallery AND relative files in the read-only snapshot), and bundles a
    # browsable index.html — not a figure-less DOM dump.
    assert "fetch(it.src)" in html and "index.html" in html
    assert "__dlPageHtml" not in html  # the old figure-less "download HTML" is gone


def test_gallery_svg_figures_offer_png_download(tmp_path):
    """Every SVG figure card carries a client-side '↓ PNG' button (canvas raster)
    next to its native '↓ download', so SVG-only figures can be saved as PNG in
    both the live standalone gallery and the read-only snapshot. The converter
    FETCHes the SVG text (works for data: URIs and relative files) and exports
    via canvas toBlob('image/png')."""
    html = figs.build_figures_gallery_page(_make_ws(tmp_path), "inv")
    assert html is not None
    # A PNG button is rendered and wired to the converter.
    assert 'onclick="__dlFigPng(this)"' in html
    assert "&#8595; PNG" in html
    # The converter is present and does a client-side raster → PNG.
    assert "window.__dlFigPng" in html
    assert "toBlob(" in html and "image/png" in html
    # One PNG button per SVG figure card, and none on the raster PNG composite.
    import re as _re
    n_svg_imgs = len(_re.findall(r'<img[^>]+src="[^"]*(?:image/svg|\.svg)[^"]*"', html))
    assert n_svg_imgs >= 3  # panel-a, only.svg, figure_7 composite (at least)
    assert html.count('onclick="__dlFigPng(this)"') == n_svg_imgs


def test_gallery_page_includes_native_gallery_html_not_only_declared(tmp_path):
    """Regression: an investigation whose figures are committed interactive HTML
    under a study's ``viz/`` (NOT declared as ``visualizations:``) previously
    rendered an EMPTY gallery -> ``build_figures_gallery_page`` returned None ->
    ``/figures.html`` 404'd "no figures", even though ``/figures.zip`` shipped
    them. The gallery must now use the same sources as the zip (native-gallery
    outputs), so "open figures in browser" works wherever the zip does."""
    inv = {"name": "inv2", "title": "Inv2", "studies": ["s1"]}
    _write(tmp_path / "investigations" / "inv2" / "investigation.yaml", yaml.safe_dump(inv))
    # A study with NO declared visualizations[] — just a committed viz/ HTML panel.
    _write(tmp_path / "studies" / "s1" / "study.yaml",
           yaml.safe_dump({"name": "s1", "title": "Study One"}))
    _write(tmp_path / "studies" / "s1" / "viz" / "community-redundancy.html",
           "<html><body>interactive chart</body></html>")
    ws = tmp_path

    # The declared-only collector sees nothing (this is what the old gallery used).
    assert (figs.build_investigation_figures(ws, "inv2").get("files") or []) == []
    # ...but the gallery page AND the zip both include the native-gallery HTML now.
    page = figs.build_figures_gallery_page(ws, "inv2")
    assert page is not None, "gallery page must not be None when viz/ HTML figures exist"
    # charset=utf-8: a data:text/html URI defaults to US-ASCII, so UTF-8 panels
    # (—, ·, ≥, Δ…) must declare it or render as mojibake inside the iframe.
    assert "data:text/html;charset=utf-8;base64," in page, "the interactive HTML figure must be inlined as UTF-8"
    assert figs.build_figures_zip(ws, "inv2") is not None


# --- study-scoped standalone gallery (study "Figures → Open in browser") -----


def test_build_study_figures_gallery_page_embeds_figures_inline(tmp_path):
    """The study-scoped standalone gallery (study "Figures → Open in browser")
    returns a self-contained HTML page with the study's figures embedded as
    data: URIs — the study analog of build_figures_gallery_page, so the study
    action opens a real figure gallery in a new tab like the investigation one."""
    ws = _make_ws(tmp_path)
    html = figs.build_study_figures_gallery_page(ws, "fig-07")
    assert html is not None
    assert html.lstrip().lower().startswith("<!doctype html>")
    # declared image panels are inlined as data: URIs (stands alone, no external refs)
    assert "data:image/svg+xml;base64," in html
    assert 'src="data:' in html and "/studies/" not in html
    # the page is titled by the study, not an investigation
    assert "Fig 7" in html


def test_build_study_figures_gallery_page_includes_native_html_panels(tmp_path):
    """A study whose figures are interactive viz/ HTML (not declared image viz)
    still produces a non-empty gallery — the same native-gallery source that
    build_study_outputs_zip ships, inlined as data:text/html."""
    _write(tmp_path / "studies" / "html-02" / "study.yaml", yaml.safe_dump({
        "name": "html-02", "title": "HTML-only study",
        "visualizations": [{"name": "mass", "address": "local:MassChart", "chart": "html"}],
    }))
    _write(tmp_path / "studies" / "html-02" / "viz" / "mass.html",
           "<html><body><h1>Mass</h1></body></html>")
    html = figs.build_study_figures_gallery_page(tmp_path, "html-02")
    assert html is not None
    assert "data:text/html;charset=utf-8;base64," in html


def test_build_study_figures_gallery_page_none_without_figures(tmp_path):
    """No figures → None (the route turns this into a 404), never a broken page."""
    _write(tmp_path / "studies" / "bare-02" / "study.yaml", yaml.safe_dump({
        "name": "bare-02", "title": "Bare",
    }))
    assert figs.build_study_figures_gallery_page(tmp_path, "bare-02") is None
    assert figs.build_study_figures_gallery_page(tmp_path, "no-such-study") is None


# ── gallery redesign: grid-default + lightbox + collapsible/scroll-synced nav ──
def _sample_gallery() -> str:
    return figs.figures_gallery_index_html("inv-atlas", [
        ("Study 0 — library", "intro", [
            ("s0/lib.svg", "library", False),      # image (SVG → ↓ PNG)
            ("s0/net.html", "network", True),      # interactive HTML
        ]),
        ("Study 1 — base", None, [("s1/model.svg", "model", False)]),
    ])


def test_gallery_defaults_to_reading_with_view_toggle():
    html = _sample_gallery()
    # Reading (single-column, figures inline) is the default view, with a
    # Grid/Reading toggle that persists.
    assert 'class="gallery view-list"' in html
    assert "__figSetView('grid')" in html and "__figSetView('list')" in html
    assert 'class="vt active" type="button" data-view="list"' in html
    # Cards live in a per-study .cards grid container.
    assert html.count('<div class="cards">') == 2


def test_gallery_cards_carry_data_for_lightbox_and_zip():
    html = _sample_gallery()
    # Every card carries its figure on data-* so the lightbox and the zip collector
    # work regardless of which view (grid hides the iframe) is on screen.
    assert 'data-arc="s0/lib.svg" data-label="library" data-html="0" data-svg="1"' in html
    assert 'data-arc="s0/net.html" data-label="network" data-html="1" data-svg="0"' in html
    # The zip collector reads data-arc (not img/iframe src, which grid omits).
    assert "card.getAttribute('data-arc')" in html


def test_gallery_html_figure_has_placeholder_and_iframe():
    html = _sample_gallery()
    # HTML figures keep the live iframe (reading view) AND a typed placeholder
    # (grid view shows the placeholder instead of a heavy iframe thumbnail).
    assert '<iframe loading="lazy" src="s0/net.html"' in html
    assert 'class="ph"' in html and "Interactive HTML" in html


def test_gallery_lightbox_present_with_controls():
    html = _sample_gallery()
    assert 'id="figlb"' in html and 'class="lb-stage"' in html
    for fn in ("__figLbOpen", "__figLbStep", "__figLbClose", "__figLbPng"):
        assert fn in html, f"missing lightbox fn {fn}"
    # Lightbox PNG reuses the shared SVG→canvas helper.
    assert "__dlFigPngFromImg" in html


def test_gallery_nav_is_collapsible_and_scroll_synced():
    html = _sample_gallery()
    # Compact side-nav: per-study collapse (▾ toggle over a .f-list) + collapse-to-rail.
    assert 'class="s-tog"' in html and '__figTogStudy' in html
    assert 'class="f-list"' in html
    assert "__figToggleRail" in html and 'class="rail-btn"' in html
    # Scrollspy highlights the nav entry in view (IntersectionObserver).
    assert "IntersectionObserver" in html


def test_gallery_preserves_existing_controls():
    html = _sample_gallery()
    # ↓ PNG for SVG, per-figure ↓ download, the fixed zip button, and the mobile drawer.
    assert "__dlFigPng(this)" in html                      # SVG → PNG
    assert '<a class="dl" href="s0/lib.svg" download' in html
    assert 'id="dl-zip-btn"' in html and "__dlFiguresZip" in html
    assert "__figToggleNav" in html and 'class="menu-btn"' in html


def test_gallery_fills_width_no_centered_cap():
    # The old centered max-width:1400px left wide side margins; the gallery now
    # spans full width and fills the viewport height.
    assert "max-width:1400px" not in figs._GALLERY_CSS
    assert "min-height:100%" in figs._GALLERY_CSS
