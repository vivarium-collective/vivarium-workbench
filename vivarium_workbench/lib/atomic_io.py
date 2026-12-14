"""Back-compat shim: ``vivarium_workbench.lib.atomic_io`` is now ``viva_core.atomic_io``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.atomic_io`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import atomic_io as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.atomic_io import (  # noqa: F401
        Path as Path,
        annotations as annotations,
        atomic_write_text as atomic_write_text,
    )
