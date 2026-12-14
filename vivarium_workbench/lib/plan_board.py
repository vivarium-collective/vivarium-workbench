"""Back-compat shim: ``vivarium_workbench.lib.plan_board`` is now ``viva_core.plan_board``
(viva-core extraction, phase E1c). New code should import ``viva_core.plan_board`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import plan_board as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.plan_board import (  # noqa: F401
        Any as Any,
        Optional as Optional,
        _CONFIRMED as _CONFIRMED,
        _criterion_met as _criterion_met,
        annotations as annotations,
        build_plan_board as build_plan_board,
    )
