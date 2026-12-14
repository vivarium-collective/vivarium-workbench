"""Back-compat shim: ``vivarium_workbench.lib.run_store`` is now ``viva_core.run_store``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1c). New code should
import ``viva_core.run_store`` directly. Aliased via sys.modules so runtime behaviour is
identical (shared identity, module-level state, monkeypatching); the TYPE_CHECKING
re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import run_store as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.run_store import (  # noqa: F401
        Path as Path,
        ZARR_STORE_STEM as ZARR_STORE_STEM,
        annotations as annotations,
        detect_kind as detect_kind,
        iter_zarr_stores as iter_zarr_stores,
        zarr_store_path as zarr_store_path,
        zarr_store_path_for_db as zarr_store_path_for_db,
    )
