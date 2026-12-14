"""Back-compat shim: ``vivarium_workbench.lib.composite_recipes`` is now ``viva_core.composite_recipes``
(viva-core extraction, phase E1c). New code should import ``viva_core.composite_recipes`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import composite_recipes as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.composite_recipes import (  # noqa: F401
        Any as Any,
        _follow_dotted_path as _follow_dotted_path,
        annotations as annotations,
        apply_parameter_overrides as apply_parameter_overrides,
        apply_process_overrides as apply_process_overrides,
        walk_state_snapshot as walk_state_snapshot,
        walk_state_tree as walk_state_tree,
    )
