"""Tests for the workspace-agnostic live-runner bundle (`vwb publish-runner`)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from vivarium_workbench.lib.publish_runner import build_runner_bundle
from vivarium_workbench.lib.smoke import scaffold_workspace


def _scaffold(tmp_path: Path) -> Path:
    return scaffold_workspace(tmp_path, name="runner-ws")


def test_build_runner_bundle_emits_four_files(tmp_path: Path) -> None:
    ws = _scaffold(tmp_path)
    out = tmp_path / "bundle"
    summary = build_runner_bundle(ws, out)

    for name in ("index.html", "capabilities.json", "db-schema.md", "catalog.json"):
        assert (out / name).is_file(), f"missing {name}"
    assert set(summary["files"]) == {"index.html", "capabilities.json", "db-schema.md", "catalog.json"}
    assert summary["composites"] >= 1
    assert Path(summary["out"]).resolve() == out.resolve()


def test_index_html_is_model_generic(tmp_path: Path) -> None:
    """The generalised page must carry no Lotka-Volterra / prey / predator wording."""
    ws = _scaffold(tmp_path)
    out = tmp_path / "bundle"
    build_runner_bundle(ws, out)
    html = (out / "index.html").read_text(encoding="utf-8").lower()
    for word in ("prey", "predator", "lotka"):
        assert not re.search(word, html), f"model-specific word still present: {word}"
    # It is still a runner page with the generic observable/series machinery.
    assert "result.series" in html
    assert "summary" in html


def test_catalog_json_has_scaffold_composites(tmp_path: Path) -> None:
    ws = _scaffold(tmp_path)
    out = tmp_path / "bundle"
    build_runner_bundle(ws, out)
    catalog = json.loads((out / "catalog.json").read_text(encoding="utf-8"))
    assert isinstance(catalog, list) and catalog
    shorts = {c["short"] for c in catalog}
    # The scaffold ships lotka-volterra + increase-demo composites.
    assert "lotka-volterra" in shorts
    assert "increase-demo" in shorts
    for c in catalog:
        assert set(c) >= {"id", "short", "workspace", "description", "parameters"}
        assert c["id"]
        assert isinstance(c["parameters"], dict)
    # Lotka-Volterra declares parameters (types + defaults) carried through.
    lv = next(c for c in catalog if c["short"] == "lotka-volterra")
    assert lv["parameters"], "lotka-volterra should declare parameters"


def test_capabilities_json_has_db_rules(tmp_path: Path) -> None:
    ws = _scaffold(tmp_path)
    out = tmp_path / "bundle"
    build_runner_bundle(ws, out)
    caps = json.loads((out / "capabilities.json").read_text(encoding="utf-8"))
    rules = {r["path"]: r for r in caps["db"]["rules"]}
    assert rules["catalog"] == {"path": "catalog", "read": "view", "write": "owner"}
    assert rules["requests"] == {"path": "requests", "read": "view", "write": "interact"}
