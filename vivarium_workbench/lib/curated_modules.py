"""Back-compat shim: ``vivarium_workbench.lib.curated_modules`` is now ``viva_core.curated_modules``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.curated_modules`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import curated_modules as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.curated_modules import (  # noqa: F401
        CURATED_MODULES as CURATED_MODULES,
        CuratedModule as CuratedModule,
        annotations as annotations,
        as_dicts as as_dicts,
        dataclass as dataclass,
        known_names as known_names,
        resolve as resolve,
    )
