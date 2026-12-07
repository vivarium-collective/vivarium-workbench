"""A structured numpy array (a cell's per-molecule table) survives the composite export and reads back as the same array."""
from __future__ import annotations

import json

import numpy as np
from bigraph_schema.json_codec import bigraph_json_hook

from vivarium_workbench.lib.pbg_export import _document_value


def _table() -> np.ndarray:
    dtype = np.dtype([("id", "<U50"), ("count", "<i8"), ("mass", "<f8")])
    return np.array([("GENE-A[c]", 3, 1.5), ("GENE-B[c]", 0, 2.25)], dtype=dtype)


def test_structured_array_round_trips_through_the_export_encoder():
    table = _table()
    text = json.dumps({"state": {"bulk": table}}, default=_document_value)
    back = json.loads(text, object_hook=bigraph_json_hook)["state"]["bulk"]
    assert isinstance(back, np.ndarray)
    assert back.dtype == table.dtype
    assert back.shape == table.shape
    assert back.tolist() == table.tolist()


def test_plain_arrays_and_scalars_still_export_as_before():
    text = json.dumps({"a": np.arange(3), "s": np.float64(2.5)}, default=_document_value)
    assert json.loads(text) == {"a": [0, 1, 2], "s": 2.5}


def test_unsupported_values_are_still_refused():
    import pytest

    with pytest.raises(TypeError, match="cannot export"):
        _document_value(object())


def test_a_pint_quantity_scalar_and_array_round_trip_through_the_export_encoder():
    from bigraph_schema.units import get_quantity_registry

    ureg = get_quantity_registry()
    scalar = ureg.Quantity(2.5, "fg")
    array = ureg.Quantity(np.array([1, 2], dtype=np.int64), "count")
    text = json.dumps({"mass": scalar, "counts": array}, default=_document_value)
    back = json.loads(text, object_hook=bigraph_json_hook)
    assert back["mass"].magnitude == 2.5
    assert str(back["mass"].units) == "femtogram"
    assert back["counts"].magnitude.dtype == np.int64
    assert back["counts"].magnitude.tolist() == [1, 2]
