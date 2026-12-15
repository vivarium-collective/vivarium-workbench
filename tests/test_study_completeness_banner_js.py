"""The investigation page must NOT render a study-completeness banner.

The old snapshot-only banner (a loud strip at the top of the investigation page)
was removed: it duplicated the "Needs attention" tab and over-reported in the
published bundle (flagging "no runs" because runs.db is not bundled, and
"composite does not resolve" without consulting the frozen registry). The Needs
attention tab (lib/needs_attention.scan_investigation) is the single surface now.

publish.py still bakes api/study-completeness/<inv>.json for the publish --strict
gate + CI, and data-source still exposes the snapshot-only loader, but no UI
renders a banner from it.

Static assertions over the source (no browser).
"""
from pathlib import Path

import vivarium_workbench


def _static(name: str) -> str:
    return (Path(vivarium_workbench.__file__).parent / "static" / name).read_text(
        encoding="utf-8"
    )


def test_data_source_loader_is_snapshot_only():
    # The loader is retained (publish still bakes the JSON for the --strict gate);
    # it is simply no longer consumed by a banner.
    ds = _static("data-source.js")
    anchor = ds.index("async loadStudyCompleteness(")
    body = ds[anchor:anchor + 400]
    # returns null in live mode (no live endpoint); reads the baked .json in snapshot
    assert 'cfg().mode !== "snapshot"' in body and "return null" in body
    assert '"/api/study-completeness/" + encodeURIComponent(slug) + ".json"' in body


def test_completeness_banner_is_not_rendered():
    js = _static("walkthrough.js")
    # The banner renderer, its wiring, and its DOM node are all gone.
    assert "_renderStudyCompletenessBanner" not in js
    assert "inv-completeness-banner" not in js
    assert "done but need attention" not in js
