"""Back-compat shim: ``vivarium_workbench.lib.study_kind`` is now ``viva_core.study_kind``
(viva-core extraction, phase E1c). New code should import ``viva_core.study_kind`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import study_kind as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.study_kind import (  # noqa: F401
        DEFAULT_KIND as DEFAULT_KIND,
        VALID_KINDS as VALID_KINDS,
        annotations as annotations,
        infer_study_kind as infer_study_kind,
    )
