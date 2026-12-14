"""Back-compat shim: ``vivarium_workbench.lib.spec_migration`` is now ``viva_core.spec_migration``
(viva-core extraction, phase E1c). New code should import ``viva_core.spec_migration`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import spec_migration as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.spec_migration import (  # noqa: F401
        _atomic_write as _atomic_write,
        annotations as annotations,
        migrate_study_to_v2_vocabulary as migrate_study_to_v2_vocabulary,
        migrate_v2_to_v3 as migrate_v2_to_v3,
        migrate_v3_to_v4 as migrate_v3_to_v4,
    )
