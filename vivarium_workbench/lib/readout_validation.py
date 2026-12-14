"""Back-compat shim: ``vivarium_workbench.lib.readout_validation`` is now ``viva_core.readout_validation``
(viva-core extraction, phase E1c). New code should import ``viva_core.readout_validation`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import readout_validation as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.readout_validation import (  # noqa: F401
        Any as Any,
        ResolvedReadout as ResolvedReadout,
        UnresolvedReadout as UnresolvedReadout,
        _RUNTIME_CATALOG_TYPES as _RUNTIME_CATALOG_TYPES,
        _TYPE_OBSERVABLE as _TYPE_OBSERVABLE,
        _in_structure as _in_structure,
        _labels_of as _labels_of,
        _leaf_paths as _leaf_paths,
        _leaf_units as _leaf_units,
        _parent_in_structure as _parent_in_structure,
        _port_units_of as _port_units_of,
        _result as _result,
        _schema_node_at as _schema_node_at,
        _unit_check as _unit_check,
        _units_compatible as _units_compatible,
        _validate_element as _validate_element,
        _validate_resolved as _validate_resolved,
        _walk_catalogs as _walk_catalogs,
        annotations as annotations,
        available_observables as available_observables,
        resolve_readout as resolve_readout,
        validate_readouts as validate_readouts,
    )
