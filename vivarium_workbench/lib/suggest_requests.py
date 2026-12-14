"""Back-compat shim: ``vivarium_workbench.lib.suggest_requests`` is now ``viva_core.suggest_requests``
(viva-core extraction, phase E1c). New code should import ``viva_core.suggest_requests`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import suggest_requests as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.suggest_requests import (  # noqa: F401
        Path as Path,
        REQUEST_DIR as REQUEST_DIR,
        RESPONSE_DIR as RESPONSE_DIR,
        VALID_KINDS as VALID_KINDS,
        annotations as annotations,
        read_response as read_response,
        write_request as write_request,
    )
