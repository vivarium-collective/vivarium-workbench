"""Back-compat shim: ``vivarium_workbench.lib.cycle_proposals_compat`` is now ``viva_core.cycle_proposals_compat``
(viva-core extraction, phase E1c). New code should import ``viva_core.cycle_proposals_compat`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import cycle_proposals_compat as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.cycle_proposals_compat import (  # noqa: F401
        annotations as annotations,
        finalize_proposals as finalize_proposals,
        hydrate_proposals as hydrate_proposals,
    )
