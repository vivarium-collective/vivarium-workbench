"""``workspace_files`` bundles the workspace files a document names, and leaves every other string alone.

A document can hold a string no file could be named by: an inline blueprint is hundreds of characters of YAML.
Asking the filesystem about it raises ``OSError`` (file name too long), which used to end the dispatch as an
internal server error. Such a string is not a file; it must pass through untouched.
"""
from __future__ import annotations

import pytest

from vivarium_workbench.lib.remote_run_compose import workspace_files


def _doc(value: str) -> dict:
    return {"state": {"node": {"config": {"blueprint": value, "other": 1}}}}


@pytest.mark.parametrize(
    "value",
    [
        "# a blueprint\n" + "domain:\n  extent_um: [160, 160]\n" * 40 + "/" * 3,   # inline YAML, with a slash
        "x/" * 300,                                                                  # longer than any file name
        "a" * 300 + ".yaml",
        "name\x00with-nul/file.yaml",
    ],
)
def test_a_string_no_file_could_be_named_by_passes_through_untouched(tmp_path, value):
    document = _doc(value)
    out, files = workspace_files(document, tmp_path)
    assert out == document
    assert files == {}


def test_a_workspace_file_the_document_names_still_travels_with_it(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "cells.csv").write_text("id,type\n1,A\n")
    out, files = workspace_files(_doc("data/cells.csv"), tmp_path)
    assert out["state"]["node"]["config"]["blueprint"] == "cells.csv"
    assert files == {"cells.csv": (tmp_path / "data" / "cells.csv").resolve()}


def test_a_path_outside_the_workspace_is_left_as_it_is(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside.csv"
    outside.write_text("id\n")
    document = _doc(str(outside))
    out, files = workspace_files(document, ws)
    assert out == document
    assert files == {}
