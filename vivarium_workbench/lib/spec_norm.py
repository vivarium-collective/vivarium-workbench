"""Back-compat shim: ``vivarium_workbench.lib.spec_norm`` is now ``viva_core.spec_norm``
(viva-core extraction, phase E1c). New code should import ``viva_core.spec_norm`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import spec_norm as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.spec_norm import (  # noqa: F401
        annotations as annotations,
        normalize_requirements as normalize_requirements,
    )
