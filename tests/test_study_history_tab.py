"""The served study detail page carries the read-only History tab (Task 5):
a pillar button and its panel section.
"""
from pathlib import Path


def _study_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    d = ws / "studies" / "alpha"
    d.mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: t\n")
    (d / "study.yaml").write_text(
        "schema_version: 4\nname: alpha\nbaseline:\n"
        "  - name: b\n    process: process-bigraph.composite.Composite\n"
    )
    return ws


def test_study_page_has_history_tab(inproc_client, tmp_path):
    ws = _study_ws(tmp_path)
    html = inproc_client(workspace=ws).get("/studies/alpha").text
    assert 'data-kind="history"' in html
    assert 'id="panel-history"' in html
