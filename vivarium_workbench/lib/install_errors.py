"""Back-compat shim: ``vivarium_workbench.lib.install_errors`` is now ``viva_core.install_errors``
(viva-core extraction, phase E1c). New code should import ``viva_core.install_errors`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import install_errors as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.install_errors import (  # noqa: F401
        InstallDiagnosis as InstallDiagnosis,
        annotations as annotations,
        dataclass as dataclass,
        diagnose as diagnose,
    )
