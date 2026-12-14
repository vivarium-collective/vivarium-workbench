"""Back-compat shim: ``vivarium_workbench.lib.param_enforcement`` is now ``viva_core.param_enforcement``
(viva-core extraction, phase E1c). New code should import ``viva_core.param_enforcement`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import param_enforcement as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.param_enforcement import (  # noqa: F401
        Any as Any,
        ParamViolation as ParamViolation,
        _MISSING as _MISSING,
        _values_match as _values_match,
        annotations as annotations,
        check_enforced_params as check_enforced_params,
        dataclass as dataclass,
        format_violations as format_violations,
        load_enforced_params as load_enforced_params,
    )
