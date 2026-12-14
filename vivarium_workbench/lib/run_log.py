"""Back-compat shim: ``vivarium_workbench.lib.run_log`` is now ``viva_core.run_log``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.run_log`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import run_log as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.run_log import (  # noqa: F401
        Path as Path,
        RUN_LOG_RELPATH as RUN_LOG_RELPATH,
        annotations as annotations,
        append_deleted_event as append_deleted_event,
        append_run_event as append_run_event,
        fold_runs_jsonl as fold_runs_jsonl,
        tombstoned_run_ids as tombstoned_run_ids,
    )
