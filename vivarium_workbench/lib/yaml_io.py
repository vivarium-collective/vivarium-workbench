"""Back-compat shim: ``vivarium_workbench.lib.yaml_io`` is now ``viva_core.yaml_io``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.yaml_io`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import yaml_io as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.yaml_io import (  # noqa: F401
        Any as Any,
        Iterator as Iterator,
        Path as Path,
        SafeLoader as SafeLoader,
        Union as Union,
        annotations as annotations,
        in_parse_scope as in_parse_scope,
        load_yaml as load_yaml,
        load_yaml_text as load_yaml_text,
        parse_scope as parse_scope,
    )
