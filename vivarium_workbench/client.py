"""In-kernel Python API — the first-class Claude Science path (field-report P1).

The library form of the viva-local MCP connector, for Claude Science cells and scripts::

    from vivarium_workbench.client import Workbench
    wb = Workbench(".")
    run = wb.run_simulation("grazed-chemostat", t_end=500, params={"glucose_feed": 3.0})
    df = wb.fetch_results(run.id, points=1001).to_pandas()   # tidy: time, observable, value

Every method calls a viva-local tool **in-process**: the workspace is resolved once, the
run happens in the cell (so it is in the notebook's own execution + export trail), and
nothing shells out or reloads the workspace per call — the subprocess-per-call reload and
missing-from-the-record friction the connector had from a chat. The whole ~40-tool surface
is reachable generically via :meth:`Workbench.call`; the common run loop has typed helpers.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


class Result:
    """A ``fetch_results`` payload, with a tidy-DataFrame helper. Dict-like
    (``r["series"]`` / ``r.get(...)``) over the raw tool output."""

    def __init__(self, raw: dict):
        self.raw = raw if isinstance(raw, dict) else {"error": raw}
        self.run_id = self.raw.get("run_id")
        self.status = self.raw.get("status")
        self.time: list = self.raw.get("time") or []
        self.series: dict = self.raw.get("series") or {}
        self.observables: list = self.raw.get("observables") or []

    def to_pandas(self):
        """A tidy (long) DataFrame: one row per ``(time, observable, value)``. Requires
        pandas (``pip install pandas`` / the data-science kernel already has it)."""
        import pandas as pd

        rows = [
            {"time": t, "observable": obs, "value": v}
            for obs, vals in self.series.items()
            for t, v in zip(self.time, vals or [])
        ]
        return pd.DataFrame(rows, columns=["time", "observable", "value"])

    def __getitem__(self, key: str) -> Any:
        return self.raw[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.raw.get(key, default)

    def __repr__(self) -> str:
        return f"<Result run_id={self.run_id!r} status={self.status!r} observables={len(self.observables)}>"


class Run:
    """A handle on a launched run: its ``id`` and ``status``, plus ``.results()`` to
    fetch the trajectory. Dict-like over the raw run payload."""

    def __init__(self, wb: "Workbench", raw: dict):
        self._wb = wb
        self.raw = raw if isinstance(raw, dict) else {"error": raw}
        self.id = self.raw.get("run_id")
        self.status = self.raw.get("status")
        self.error = self.raw.get("error")

    def results(self, *, points: int = 100, max_series: int = 16, include_viz: bool = False) -> "Result":
        return self._wb.fetch_results(str(self.id or ""), points=points, max_series=max_series, include_viz=include_viz)

    def refresh(self) -> dict:
        """The run's current status (for a run launched with ``wait=False``)."""
        return self._wb.simulation_status(str(self.id or ""))

    def get(self, key: str, default: Any = None) -> Any:
        return self.raw.get(key, default)

    def __repr__(self) -> str:
        return f"<Run id={self.id!r} status={self.status!r}" + (f" error={self.error!r}>" if self.error else ">")


class Workbench:
    """An in-process handle on a process-bigraph workspace. Resolve it once, then call
    tools as methods — no server, no subprocess, no per-call reload."""

    def __init__(self, workspace: "str | Path" = "."):
        self.ws_root = Path(workspace).expanduser().resolve()
        if not (self.ws_root / "workspace.yaml").is_file():
            raise FileNotFoundError(
                f"not a vivarium workspace (no workspace.yaml at {self.ws_root}). "
                "Create one with `vivarium-workbench local init` or `vwb scaffold-workspace`."
            )

    # -- browse -------------------------------------------------------------- #
    def catalog(self) -> dict:
        """The ecosystem module catalog — installed + one-step-installable simulators."""
        return self._m().tool_catalog(self.ws_root)

    def list_composites(self) -> dict:
        """The workspace's composites (id, short name, declared parameters)."""
        return self._m().tool_list_composites(self.ws_root)

    def list_simulators(self) -> dict:
        """The simulator process classes available to compose in this workspace."""
        return self._m().tool_list_simulators(self.ws_root)

    def install_module(self, name: str) -> dict:
        """Install a curated simulator module (a key like ``"cpm"`` or a dist name)."""
        return self._m().tool_install_module(self.ws_root, name)

    def check_composite(self, composite: str, overrides: "dict | None" = None) -> dict:
        """Type-check a composite's wiring (shared stores / port types) before running."""
        return self.call("check_composite", composite=composite, overrides=overrides)

    # -- run ----------------------------------------------------------------- #
    def run_simulation(self, composite: str, *, t_end: "int | None" = None,
                       steps: "int | None" = None, params: "dict | None" = None,
                       wait: bool = True, include_viz: bool = False) -> "Run":
        """Run a composite. ``t_end`` / ``steps`` is the number of SIMULATED TIME UNITS to
        advance (not process updates); the result carries ``n_updates``. ``wait=True``
        (the default here, unlike the connector) blocks for the result so the cell is
        self-contained. ``params`` overrides declared parameters."""
        raw = self._m().tool_run_composite(
            self.ws_root, composite,
            steps=(t_end if t_end is not None else (steps if steps is not None else 5)),
            params=params, wait=wait,
        )
        if isinstance(raw, dict):
            if not include_viz:
                raw.pop("viz_html", None)  # F5: the full Plotly page, off by default
            if "n_updates" not in raw and raw.get("history_rows") is not None:
                raw["n_updates"] = raw["history_rows"]  # F6: updates vs time units
        return Run(self, raw)

    def run_ensemble(self, generator: str, *, sweep: dict, observable: str = "",
                     reduce: str = "final", steps: int = 100, interval: float = 1.0,
                     executor: str = "serial", max_concurrency: "int | None" = None) -> dict:
        """Sweep a composite over a parameter grid (``sweep={axis: [values]}``) and
        reduce each cell's series (final/min/max/mean/…) at ``observable``."""
        return self._m().tool_run_ensemble(
            self.ws_root, generator, sweep=sweep, observable=observable, reduce=reduce,
            steps=steps, interval=interval, executor=executor, max_concurrency=max_concurrency,
        )

    def simulation_status(self, run_id: str) -> dict:
        """Poll a run's status (for a run launched with ``wait=False``)."""
        return self._m().tool_run_status(self.ws_root, run_id)

    def fetch_results(self, run_id: str, *, points: int = 100, max_series: int = 16,
                      include_viz: bool = False) -> "Result":
        """A completed run's observables + a bounded, downsampled trajectory. Use
        ``.to_pandas()`` for a tidy (time, observable, value) frame."""
        return Result(self._m().tool_fetch_results(
            self.ws_root, run_id, points=points, max_series=max_series, include_viz=include_viz))

    # -- generic surface + escape hatch -------------------------------------- #
    def call(self, tool: str, **kwargs: Any) -> Any:
        """Call ANY viva-local tool by name with keyword args (the full surface —
        studies, the discovery loop, figures, etc.). Composite-arg aliases apply."""
        return self._m().call_tool(self.ws_root, tool, kwargs)

    def tools(self) -> list[str]:
        """Every tool name callable via :meth:`call`."""
        return sorted(self._m().TOOLS)

    @staticmethod
    def _m():
        from vivarium_workbench.lib import mcp_server
        return mcp_server

    def __repr__(self) -> str:
        return f"<Workbench {self.ws_root}>"
