"""Back-compat shim: ``vivarium_workbench.lib.environments`` is now ``viva_core.environments``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.environments`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import environments as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.environments import (  # noqa: F401
        Any as Any,
        ENVIRONMENTS_FILE as ENVIRONMENTS_FILE,
        Optional as Optional,
        Path as Path,
        annotations as annotations,
        default_environment_name as default_environment_name,
        load_environments as load_environments,
        resolve_environment as resolve_environment,
        verify as verify,
    )
