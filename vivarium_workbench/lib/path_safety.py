"""Back-compat shim: ``vivarium_workbench.lib.path_safety`` is now ``viva_core.path_safety``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.path_safety`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import path_safety as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.path_safety import (  # noqa: F401
        APIError as APIError,
        Any as Any,
        IDENTIFIER_FIELDS as IDENTIFIER_FIELDS,
        Iterable as Iterable,
        Mapping as Mapping,
        Optional as Optional,
        PROTECTED_DIRS as PROTECTED_DIRS,
        Path as Path,
        annotations as annotations,
        check_identifiers as check_identifiers,
        is_plain_name as is_plain_name,
        plain_name as plain_name,
        resolve_inside as resolve_inside,
    )
