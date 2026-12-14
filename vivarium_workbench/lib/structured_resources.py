"""Back-compat shim: ``vivarium_workbench.lib.structured_resources`` is now ``viva_core.structured_resources``
(viva-core extraction, phase E1c). New code should import ``viva_core.structured_resources`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import structured_resources as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.structured_resources import (  # noqa: F401
        Any as Any,
        Optional as Optional,
        Path as Path,
        TYPE_ORDER as TYPE_ORDER,
        _GLOB_REL as _GLOB_REL,
        _HIDDEN_TYPES as _HIDDEN_TYPES,
        _PRIMARY_REL as _PRIMARY_REL,
        _REFERENCE_TYPE as _REFERENCE_TYPE,
        _group_resources as _group_resources,
        _ordered_types as _ordered_types,
        annotations as annotations,
        load_structured_resources as load_structured_resources,
        manifest_path as manifest_path,
    )
