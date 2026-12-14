"""Back-compat shim: ``vivarium_workbench.lib.cycle_cache`` is now ``viva_core.cycle_cache``
(viva-core extraction, phase E1c). New code should import ``viva_core.cycle_cache`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import cycle_cache as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.cycle_cache import (  # noqa: F401
        _CACHE as _CACHE,
        _MAX as _MAX,
        _fingerprint as _fingerprint,
        annotations as annotations,
        cached_run_cycle as cached_run_cycle,
        clear_cache as clear_cache,
    )
