"""Back-compat shim: ``vivarium_workbench.lib.session_registry`` is now ``viva_core.session_registry``
(viva-core extraction, phase E1c). New code should import ``viva_core.session_registry`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import session_registry as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.session_registry import (  # noqa: F401
        Path as Path,
        SESSION_COOKIE as SESSION_COOKIE,
        SESSION_HEADER as SESSION_HEADER,
        SessionEntry as SessionEntry,
        _LOCK as _LOCK,
        _REGISTRY as _REGISTRY,
        annotations as annotations,
        clear as clear,
        dataclass as dataclass,
        drop as drop,
        get as get,
        mint_key as mint_key,
        rebind as rebind,
    )
