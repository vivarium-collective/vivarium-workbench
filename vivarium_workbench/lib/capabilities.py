"""Back-compat shim: ``vivarium_workbench.lib.capabilities`` is now ``viva_core.capabilities``
(viva-core extraction, phase E1c). New code should import ``viva_core.capabilities`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import capabilities as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.capabilities import (  # noqa: F401
        CAPABILITY_TAGS as CAPABILITY_TAGS,
        CATEGORY_TO_TAG as CATEGORY_TO_TAG,
        annotations as annotations,
    )
