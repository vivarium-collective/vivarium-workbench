"""Back-compat shim: ``vivarium_workbench.lib.frozen`` is now ``viva_core.frozen``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1c executor-seam tier).
New code should import ``viva_core.frozen`` directly. Aliased via sys.modules so runtime
behaviour is identical to the original module (shared identity, module-level state,
monkeypatching); the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import frozen as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.frozen import (  # noqa: F401
        FrozenModeViolation as FrozenModeViolation,
        Path as Path,
        annotations as annotations,
        frozen_available as frozen_available,
        read_frozen as read_frozen,
    )
