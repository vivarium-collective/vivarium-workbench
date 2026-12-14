"""Back-compat shim: ``vivarium_workbench.lib.git_io`` is now ``viva_core.git_io``
(viva-core extraction, phase E1c). New code should import ``viva_core.git_io`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import git_io as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.git_io import (  # noqa: F401
        Any as Any,
        annotations as annotations,
        git_text as git_text,
    )
