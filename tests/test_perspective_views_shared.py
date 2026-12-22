"""Tests for lib.perspective_views.read_shared — the workspace-shared perspective
→ view-set defaults read from .pbg/ui/perspectives.json."""

from __future__ import annotations

import json
from pathlib import Path

from vivarium_workbench.lib import perspective_views


def _write(ws: Path, payload: str) -> None:
    d = ws / ".pbg" / "ui"
    d.mkdir(parents=True, exist_ok=True)
    (d / "perspectives.json").write_text(payload, encoding="utf-8")


def test_absent_file_is_empty(tmp_path: Path) -> None:
    assert perspective_views.read_shared(tmp_path) == {}


def test_reads_valid_map(tmp_path: Path) -> None:
    _write(tmp_path, json.dumps({"modules": ["registry", "code"], "investigations": ["studies"]}))
    assert perspective_views.read_shared(tmp_path) == {
        "modules": ["registry", "code"],
        "investigations": ["studies"],
    }


def test_malformed_json_is_empty(tmp_path: Path) -> None:
    _write(tmp_path, "{not json")
    assert perspective_views.read_shared(tmp_path) == {}


def test_non_object_top_level_is_empty(tmp_path: Path) -> None:
    _write(tmp_path, json.dumps(["registry", "code"]))
    assert perspective_views.read_shared(tmp_path) == {}


def test_drops_non_conforming_entries(tmp_path: Path) -> None:
    _write(
        tmp_path,
        json.dumps(
            {
                "modules": ["registry", 7, "code", None],  # non-str items dropped
                "bad_value": "registry",                     # non-list value dropped entirely
                "github": [],                                # empty list kept
            }
        ),
    )
    assert perspective_views.read_shared(tmp_path) == {
        "modules": ["registry", "code"],
        "github": [],
    }


def test_str_ws_root_accepted(tmp_path: Path) -> None:
    _write(tmp_path, json.dumps({"market": ["registry"]}))
    assert perspective_views.read_shared(str(tmp_path)) == {"market": ["registry"]}
