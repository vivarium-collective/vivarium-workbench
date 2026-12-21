"""``vwb local init`` — one-command local bootstrap for Vivarium / Claude Science.

From nothing to a working local run: a self-contained directory with its own uv
venv, ``vivarium-workbench`` installed (pinned from git, or editable clones of the
framework trio with ``--dev``), a scaffolded starter workspace, and a smoke check —
then it prints the next step for connecting the machine to Claude Science.

Companion to the hosted viva-mcp connector (docs: "Running Vivarium locally").
The orchestration is a pure *plan* (:func:`build_plan`) that :func:`execute` runs
step by step, so ``--dry-run`` shows exactly what will happen and the plan is
unit-tested without touching the network: every side effect is either a shell
``Step`` (run through an injectable ``runner``) or the in-process ``scaffold`` step.
"""
from __future__ import annotations

import json
import shlex
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

REPO_BASE = "https://github.com/vivarium-collective"

#: The framework repos a developer edits in ``--dev`` mode (installed editable).
#: Order matters only for clone output; pip resolves the set together.
DEV_REPOS: tuple[str, ...] = (
    "vivarium-workbench",
    "viva-superpowers",
    "discovery-engine",
)

DEFAULT_DIR = "~/claude-science/viva"


@dataclass
class Step:
    """One unit of the plan. ``kind`` is ``"shell"`` (run ``argv``) or
    ``"scaffold"`` (write the starter workspace in-process)."""

    kind: str
    argv: list[str] = field(default_factory=list)
    cwd: Path | None = None
    note: str = ""
    #: run with :func:`curated_modules.install_env` (source-changing ``UV_*``
    #: variables dropped) instead of the inherited environment
    curated_env: bool = False


@dataclass
class LocalInitPlan:
    root: Path
    venv: Path
    workspaces: Path
    starter: Path
    python: str | None
    dev: bool
    ref: str
    pypi: bool
    version: str
    extras: str
    with_modules: list[str]
    run_smoke: bool
    steps: list[Step]


def _venv_python(venv: Path) -> Path:
    return venv / "bin" / "python"


def _venv_vwb(venv: Path) -> Path:
    return venv / "bin" / "vwb"


def _running_version() -> str:
    """The version of vivarium-workbench running this command, for ``--pypi`` to pin.

    So ``local init --pypi`` installs the same published release you invoked (e.g.
    via ``uvx --from vivarium-workbench==X``). Empty if it can't be resolved — the
    caller then installs the latest release, unpinned."""
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version("vivarium-workbench")
    except PackageNotFoundError:
        return ""


def build_plan(
    root: str | Path,
    *,
    dev: bool = False,
    pypi: bool = False,
    python: str | None = None,
    ref: str = "main",
    extras: str = "",
    with_modules: "list[str] | None" = None,
    run_smoke: bool = True,
) -> LocalInitPlan:
    """Construct the (pure) plan. No side effects — safe to render for ``--dry-run``.

    ``dev``   → clone the framework trio and install editable, instead of a pinned
                install, so edits to the checkouts take effect immediately.
    ``pypi``  → install the published release from PyPI instead of from git. Needs no
                network beyond PyPI, so it works in a restricted sandbox (e.g. Claude's
                *Run code on this computer*) where git hosts are unreachable. Pins the
                version of the CLI you ran. Mutually exclusive with ``dev``.
    ``ref``   → the git ref/tag the pinned (git) install resolves (default ``main``);
                ignored under ``pypi``.
    ``extras``→ e.g. ``"[vivaapi]"`` to include the viva-api (SMS) backend plugin.
    ``with_modules`` → extra curated simulator modules to install into the venv
                (keys or dist names from :mod:`curated_modules`, or ``"all"``).
                These are PyPI-only, so they work in any install mode, sandbox
                included. An unknown name raises ``ValueError``.
    """
    if dev and pypi:
        raise ValueError("choose at most one of dev / pypi")
    from viva_core import curated_modules

    mods, unknown = curated_modules.resolve(with_modules)
    if unknown:
        raise ValueError(
            "unknown module(s) for --with: " + ", ".join(unknown)
            + "; choose from: " + ", ".join(curated_modules.known_names()) + ", all"
        )
    module_dists = [m.dist for m in mods]
    root = Path(root).expanduser().resolve()
    venv = root / ".venv"
    workspaces = root / "workspaces"
    starter = workspaces / "starter"
    version = _running_version() if pypi else ""
    steps: list[Step] = []

    # 1 — the self-contained venv. Prefer the system interpreter (F3: a sandboxed VM
    # often blocks releases.astral.sh, so uv's default attempt to download a managed
    # Python is denied; `system` uses an existing interpreter when one matches and only
    # falls back to a managed download if none does).
    venv_cmd = ["uv", "venv", "--python-preference", "system"]
    if python:
        venv_cmd += ["--python", python]
    venv_cmd.append(str(venv))
    steps.append(Step("shell", venv_cmd, note=f"create a uv venv at {venv}"))

    # 2 — install the stack into that venv.
    pip = ["uv", "pip", "install", "--python", str(_venv_python(venv))]
    if dev:
        src = root / "src"
        for repo in DEV_REPOS:
            steps.append(Step(
                "shell",
                ["git", "clone", "--depth", "1", f"{REPO_BASE}/{repo}.git", str(src / repo)],
                note=f"clone {repo}",
            ))
        editable: list[str] = []
        for repo in DEV_REPOS:
            editable += ["-e", str(src / repo)]
        steps.append(Step(
            "shell", pip + editable,
            note="install the framework trio editable (dev mode)",
        ))
    elif pypi:
        # PyPI-only install — no git host needed, so it works in a restricted sandbox.
        # The published wheel's dependencies all resolve from PyPI; pin the running
        # version so the workspace matches the CLI that scaffolded it.
        pin = f"=={version}" if version else ""
        spec = f"vivarium-workbench{extras}{pin}"
        steps.append(Step("shell", pip + [spec], note=f"install {spec} from PyPI"))
    else:
        # The canonical install is from git (vivarium-workbench pulls bigraph-loom /
        # viva-superpowers / discovery-engine as direct git deps, which a PyPI wheel
        # cannot declare), so a pinned install pins the git ref.
        spec = f"vivarium-workbench{extras} @ git+{REPO_BASE}/vivarium-workbench.git@{ref}"
        steps.append(Step("shell", pip + [spec], note=f"install vivarium-workbench @ {ref}"))

    # 2a — fastmcp (= the `mcp` extra), so the starter's viva-local connector runs
    # from THIS persistent venv rather than an ephemeral `uv run --with` overlay.
    # That is what makes the connector's install_module persist across restarts
    # (see _pin_starter_mcp_json). fastmcp is on PyPI, so this stays sandbox-safe.
    steps.append(Step(
        "shell", pip + ["fastmcp>=4.0"],
        note="install fastmcp (viva-local MCP connector)",
    ))

    # 2b — curated simulator modules (optional; PyPI-only, so safe in any mode).
    # viva-core's pinned, config-free command, run from the venv directory (created
    # in step 1, nothing there for uv to read) with the curated install environment.
    if mods:
        steps.append(Step(
            "shell", curated_modules.install_command(mods, str(_venv_python(venv))),
            cwd=venv, curated_env=True,
            note="add curated simulator modules: " + ", ".join(m.key for m in mods),
        ))

    # 3 — a runnable starter workspace (handled in-process by execute()).
    steps.append(Step("scaffold", note=f"scaffold a starter workspace at {starter}"))

    # 4 — verify the whole local spine.
    if run_smoke:
        steps.append(Step(
            "shell", [str(_venv_vwb(venv)), "smoke"],
            note="smoke-check the local spine (server + env worker + a tiny run)",
        ))

    return LocalInitPlan(
        root=root, venv=venv, workspaces=workspaces, starter=starter,
        python=python, dev=dev, ref=ref, pypi=pypi, version=version, extras=extras,
        with_modules=module_dists, run_smoke=run_smoke, steps=steps,
    )


def render_plan(plan: LocalInitPlan, *, dry_run: bool = False) -> str:
    head = "Plan (dry run — nothing will be done):" if dry_run else "Plan:"
    if plan.dev:
        mode = "dev (editable)"
    elif plan.pypi:
        mode = "pypi (" + (plan.version or "latest") + ")"
    else:
        mode = "pinned (" + plan.ref + ")"
    lines = [head, f"  target: {plan.root}", f"  mode:   {mode}"]
    if plan.with_modules:
        lines.append(f"  with:   {', '.join(plan.with_modules)}")
    for i, step in enumerate(plan.steps, 1):
        lines.append(f"  {i}. {step.note}")
        if step.kind == "shell":
            lines.append(f"       $ {shlex.join(step.argv)}")
    return "\n".join(lines)


def next_step_message(plan: LocalInitPlan) -> str:
    host = socket.gethostname()
    serve = f"{_venv_vwb(plan.venv)} serve --workspace {plan.starter}"
    return (
        "\n✓ Local Vivarium is ready.\n\n"
        f"  Workspace:  {plan.starter}\n"
        f"  Serve it:   {serve}\n\n"
        "Next — connect this machine to Claude Science:\n"
        "  In Claude, open Compute → Add compute, run the command it shows here,\n"
        f'  then say:   "Run this on {host}".\n\n'
        "Once connected, the viva-local connector is available — ask Claude to\n"
        '  "orient the workspace" for the playbook, then run a composite or start a\n'
        "  study. Full guide: docs/claude-science.md.\n"
    )


def _run(argv: list[str], cwd: Path | None, env: "dict[str, str] | None" = None) -> int:
    return subprocess.run(argv, cwd=str(cwd) if cwd else None, env=env, check=False).returncode


def _scaffold_starter(workspaces: Path) -> Path:
    """Write the persistent starter workspace; return its root."""
    from vivarium_workbench.lib import smoke
    workspaces.mkdir(parents=True, exist_ok=True)
    # Real new users get the worked, gradeable example study (the base scaffold
    # used by the smoke check / test fixtures stays empty).
    return smoke.scaffold_workspace(
        workspaces, name="starter", with_example_study=True)


def _pin_starter_mcp_json(starter: Path, venv: Path) -> None:
    """Point the starter's viva-local connector at THIS venv's ``vwb``.

    The generic smoke scaffold writes the portable ``uv run --with fastmcp`` form,
    which spins up a fresh ephemeral environment per invocation — so the connector's
    ``install_module`` installs into that throwaway env and nothing persists. A
    local-init venv already has fastmcp (step 2a), so pin the connector to it: the
    command becomes a persistent interpreter, and ``install_module`` lands in the
    venv and survives restarts. ``vwb mcp`` resolves ``--workspace .`` against cwd,
    which Claude/clients set to the workspace."""
    cfg = {"mcpServers": {"viva-local": {
        "command": str(_venv_vwb(venv)), "args": ["mcp", "--workspace", "."]}}}
    (starter / ".mcp.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def execute(
    plan: LocalInitPlan,
    *,
    dry_run: bool = False,
    writer=print,
    runner=None,
) -> int:
    """Run the plan. ``runner(argv, cwd, env) -> int`` is injectable for tests
    (``env`` is None to inherit the environment); the ``scaffold`` step always runs
    in-process. Returns a process exit code."""
    runner = runner or _run
    writer(render_plan(plan, dry_run=dry_run))
    if dry_run:
        return 0

    if shutil.which("uv") is None:
        writer(
            "\nerror: 'uv' is required but was not found on PATH.\n"
            "       install it: https://docs.astral.sh/uv/getting-started/installation/"
        )
        return 2

    plan.root.mkdir(parents=True, exist_ok=True)
    n = len(plan.steps)
    for i, step in enumerate(plan.steps, 1):
        writer(f"[{i}/{n}] {step.note}")
        if step.kind == "scaffold":
            ws = _scaffold_starter(plan.workspaces)
            _pin_starter_mcp_json(ws, plan.venv)  # viva-local runs from the venv → install_module persists
            writer(f"       → {ws}")
            continue
        env = None
        if step.curated_env:
            from viva_core import curated_modules

            env = curated_modules.install_env()
        rc = runner(step.argv, step.cwd, env)
        if rc != 0:
            writer(f"       FAILED (exit {rc}): {' '.join(step.argv)}")
            return rc

    writer(next_step_message(plan))
    return 0
