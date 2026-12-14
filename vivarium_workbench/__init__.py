"""Vivarium dashboard - web UI + REST API for process-bigraph workspaces."""
from importlib import metadata as _metadata

try:
    # Single source of truth: the installed distribution's version (pyproject).
    # Derived — never hand-edited — so it can't drift from pyproject the way a
    # hardcoded literal did (it was stuck at "0.1.0" while the package shipped
    # 0.6.x, so `whoami` and other `__version__` readers reported the wrong
    # version). set_version.sh bumps pyproject; this follows automatically.
    __version__ = _metadata.version("vivarium-workbench")
except _metadata.PackageNotFoundError:  # a bare, uninstalled source tree
    __version__ = "0.0.0+unknown"

# Register the workbench's run-execution layer as viva-core's process-wide default executor,
# so viva_core domain modules reach it via viva_core.executor.current() on every path. The
# import is light (LocalExecutor forwards lazily; no pool is created here).
from vivarium_workbench.lib.local_executor import register_default as _register_default
_register_default()
