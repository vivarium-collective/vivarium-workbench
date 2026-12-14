"""Back-compat shim: ``vivarium_workbench.lib.run_environment`` is now ``viva_core.run_environment``
(viva-core extraction, phase E1c). New code should import ``viva_core.run_environment`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import run_environment as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.run_environment import (  # noqa: F401
        Any as Any,
        InvalidEnvironment as InvalidEnvironment,
        NAME as NAME,
        _encodable as _encodable,
        annotations as annotations,
        checked as checked,
    )
