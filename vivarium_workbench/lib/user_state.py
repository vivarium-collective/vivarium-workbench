"""Back-compat shim: ``vivarium_workbench.lib.user_state`` is now ``viva_core.user_state``
(viva-core extraction, phase E1c). New code should import ``viva_core.user_state`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import user_state as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.user_state import (  # noqa: F401
        Any as Any,
        Path as Path,
        _LOCK as _LOCK,
        _private_dir as _private_dir,
        _read_trust as _read_trust,
        _trust_file as _trust_file,
        annotations as annotations,
        append_command_log as append_command_log,
        atomic_write_text as atomic_write_text,
        command_log_path as command_log_path,
        config_dir as config_dir,
        datetime as datetime,
        grant_trust as grant_trust,
        is_trusted as is_trusted,
        list_trusted as list_trusted,
        revoke_trust as revoke_trust,
        timezone as timezone,
        workspace_id as workspace_id,
    )
