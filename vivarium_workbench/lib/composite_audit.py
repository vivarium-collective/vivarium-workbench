"""Back-compat shim: ``vivarium_workbench.lib.composite_audit`` is now ``viva_core.composite_audit``
(viva-core extraction, phase E1c). New code should import ``viva_core.composite_audit`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import composite_audit as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.composite_audit import (  # noqa: F401
        Any as Any,
        _INCOMPLETE_BELOW as _INCOMPLETE_BELOW,
        _addr_str as _addr_str,
        _audit_wiring as _audit_wiring,
        _node_name as _node_name,
        _safe_units as _safe_units,
        _short_type as _short_type,
        _store_key as _store_key,
        annotations as annotations,
        audit_composite as audit_composite,
    )
