"""Back-compat shim: ``vivarium_workbench.lib.json_serialize`` is now ``viva_core.json_serialize``
(viva-core extraction, phase E1c). New code should import ``viva_core.json_serialize`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import json_serialize as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.json_serialize import (  # noqa: F401
        Path as Path,
        _json_body as _json_body,
        _json_default as _json_default,
        _json_sanitize as _json_sanitize,
        _structured_array_to_json as _structured_array_to_json,
        annotations as annotations,
    )
