"""Back-compat shim: ``vivarium_workbench.lib.discovery_surface`` is now ``viva_core.discovery_surface``
(viva-core extraction, phase E1c). New code should import ``viva_core.discovery_surface`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import discovery_surface as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.discovery_surface import (  # noqa: F401
        Path as Path,
        _ev_state as _ev_state,
        _inputs as _inputs,
        annotations as annotations,
        build_discovery_delta as build_discovery_delta,
        build_engine_activity as build_engine_activity,
        build_evidence_integrity as build_evidence_integrity,
    )
