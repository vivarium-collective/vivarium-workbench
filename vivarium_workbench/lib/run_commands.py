"""Back-compat shim: ``vivarium_workbench.lib.run_commands`` is now ``viva_core.run_commands``
(viva-core extraction, phase E1c). New code should import ``viva_core.run_commands`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import run_commands as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.run_commands import (  # noqa: F401
        CLI as CLI,
        _steps_suffix as _steps_suffix,
        annotations as annotations,
        composite_run_command as composite_run_command,
        investigation_run_command as investigation_run_command,
        process_run_command as process_run_command,
        study_run_commands as study_run_commands,
    )
