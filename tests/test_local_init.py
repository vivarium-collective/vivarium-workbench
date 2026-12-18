"""``vwb local init`` — one-command local bootstrap (lib/local_init.py).

The plan is pure, so these assert the step sequence and the scaffold without
touching the network: shell steps run through an injectable fake ``runner`` and
the ``scaffold`` step writes a real, parseable workspace to a tmp dir.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from vivarium_workbench.lib import local_init


def test_pinned_plan_installs_from_git_ref(tmp_path: Path):
    plan = local_init.build_plan(tmp_path / "viva", ref="v0.6.14")
    shells = [s for s in plan.steps if s.kind == "shell"]
    # venv first
    assert shells[0].argv[:2] == ["uv", "venv"]
    # a single pinned vivarium-workbench install from the git ref; no clones
    installs = [s for s in shells if "install" in s.argv
                and any("vivarium-workbench" in a for a in s.argv)]
    assert len(installs) == 1
    spec = installs[0].argv[-1]
    assert spec == (
        "vivarium-workbench @ git+https://github.com/vivarium-collective/"
        "vivarium-workbench.git@v0.6.14"
    )
    assert not any(s.argv[:2] == ["git", "clone"] for s in shells)


def test_dev_plan_clones_and_installs_trio_editable(tmp_path: Path):
    plan = local_init.build_plan(tmp_path / "viva", dev=True)
    shells = [s for s in plan.steps if s.kind == "shell"]
    clones = [s for s in shells if s.argv[:2] == ["git", "clone"]]
    assert {s.argv[-2].rsplit("/", 1)[-1].removesuffix(".git") for s in clones} == set(
        local_init.DEV_REPOS
    )
    install = next(s for s in shells if "install" in s.argv)
    # editable (-e) for each repo, no pinned git spec
    assert install.argv.count("-e") == len(local_init.DEV_REPOS)
    assert not any("git+" in a for a in install.argv)


def test_vivaapi_extra_threads_into_the_spec(tmp_path: Path):
    plan = local_init.build_plan(tmp_path / "viva", extras="[vivaapi]")
    install = next(s for s in plan.steps if s.kind == "shell" and "install" in s.argv)
    assert install.argv[-1].startswith("vivarium-workbench[vivaapi] @ git+")


def test_pypi_plan_installs_from_pypi_without_git(tmp_path: Path):
    from importlib.metadata import version

    plan = local_init.build_plan(tmp_path / "viva", pypi=True)
    assert plan.pypi is True
    install = next(s for s in plan.steps if s.kind == "shell" and "install" in s.argv)
    spec = install.argv[-1]
    # the whole point of --pypi: no git host is contacted (works in a sandbox)
    assert "git+" not in spec
    assert not any("git" in a for a in install.argv)
    # pins the running version, so the workspace matches the CLI that scaffolded it
    assert spec == f"vivarium-workbench=={version('vivarium-workbench')}"
    assert "pypi (" in local_init.render_plan(plan)


def test_pypi_and_dev_are_mutually_exclusive(tmp_path: Path):
    with pytest.raises(ValueError):
        local_init.build_plan(tmp_path / "viva", dev=True, pypi=True)


def test_with_modules_adds_a_pypi_install_step(tmp_path: Path):
    # B: --with installs curated modules (by key or dist) into the venv, after the
    # main install, as their PyPI dist names — works in any mode.
    plan = local_init.build_plan(tmp_path / "viva", pypi=True, with_modules=["cpm", "viva-munk"])
    assert plan.with_modules == ["viva-cpm", "viva-munk"]
    installs = [s for s in plan.steps if s.kind == "shell" and "install" in s.argv]
    # the main install, then the curated-modules install: viva-core's pinned,
    # config-free command (PyPI only), run from the venv dir with the curated env
    from viva_core import curated_modules

    mods, _ = curated_modules.resolve(["cpm", "munk"])
    curated = installs[-1]
    assert curated.argv == [
        "uv", "pip", "install", "--no-config",
        "--default-index", "https://pypi.org/simple",
        "--python", str(local_init._venv_python(plan.venv)),
        *[f"{m.dist}=={m.version}" for m in mods],
    ]
    assert curated.cwd == plan.venv and curated.curated_env is True
    assert not any(s.curated_env for s in plan.steps if s is not curated)
    assert "with:" in local_init.render_plan(plan)


def test_execute_runs_the_curated_install_without_uv_source_variables(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(local_init.shutil, "which", lambda _: "/usr/bin/uv")
    monkeypatch.setenv("UV_EXTRA_INDEX_URL", "http://127.0.0.1:9/simple")
    monkeypatch.setenv("UV_OVERRIDE", str(tmp_path / "override.txt"))
    plan = local_init.build_plan(tmp_path / "viva", with_modules=["munk"], run_smoke=False)
    envs: dict[str, "dict | None"] = {}

    def runner(argv, cwd, env):
        envs[argv[-1]] = env
        return 0

    rc = local_init.execute(plan, writer=lambda *_: None, runner=runner)
    assert rc == 0
    from viva_core import curated_modules

    pin = curated_modules.requirement(curated_modules.resolve(["munk"])[0][0])
    curated_env = envs[pin]
    assert curated_env is not None
    assert "UV_EXTRA_INDEX_URL" not in curated_env and "UV_OVERRIDE" not in curated_env
    assert curated_env.get("PATH") == os.environ.get("PATH")
    # every other step inherits the environment unchanged
    assert all(env is None for a, env in envs.items() if a != pin)


def test_with_modules_all_expands_to_every_curated_module(tmp_path: Path):
    from viva_core import curated_modules

    plan = local_init.build_plan(tmp_path / "viva", with_modules=["all"])
    assert plan.with_modules == [m.dist for m in curated_modules.CURATED_MODULES]


def test_with_modules_unknown_name_is_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match="unknown module"):
        local_init.build_plan(tmp_path / "viva", with_modules=["not-a-real-module"])


def test_no_with_modules_adds_no_extra_install(tmp_path: Path):
    plan = local_init.build_plan(tmp_path / "viva")
    assert plan.with_modules == []
    # no curated-module install step (the base vivarium-workbench + fastmcp steps
    # are always present and are not curated-module installs).
    installs = [s for s in plan.steps if s.kind == "shell" and "install" in s.argv
                and not any("vivarium-workbench" in a for a in s.argv)
                and not any("fastmcp" in a for a in s.argv)]
    assert installs == []


def test_no_smoke_drops_the_smoke_step(tmp_path: Path):
    assert any(
        s.argv[-1:] == ["smoke"]
        for s in local_init.build_plan(tmp_path / "viva").steps
        if s.kind == "shell"
    )
    assert not any(
        s.argv[-1:] == ["smoke"]
        for s in local_init.build_plan(tmp_path / "viva", run_smoke=False).steps
        if s.kind == "shell"
    )


def test_dry_run_runs_nothing_and_prints_the_plan(tmp_path: Path):
    plan = local_init.build_plan(tmp_path / "viva")
    out: list[str] = []
    calls: list[list[str]] = []

    rc = local_init.execute(
        plan, dry_run=True, writer=out.append,
        runner=lambda argv, cwd, env: calls.append(argv) or 0,
    )
    assert rc == 0
    assert calls == []  # nothing ran
    assert not (tmp_path / "viva").exists()  # nothing created
    text = "\n".join(out)
    assert "dry run" in text.lower()
    assert "uv venv" in text


def test_execute_scaffolds_a_parseable_starter_workspace(tmp_path: Path, monkeypatch):
    # make uv "present" so execute proceeds; stub every shell step to a no-op.
    monkeypatch.setattr(local_init.shutil, "which", lambda _: "/usr/bin/uv")
    plan = local_init.build_plan(tmp_path / "viva")
    ran: list[list[str]] = []

    rc = local_init.execute(
        plan, writer=lambda *_: None,
        runner=lambda argv, cwd, env: ran.append(argv) or 0,
    )
    assert rc == 0
    ws = tmp_path / "viva" / "workspaces" / "starter"
    data = yaml.safe_load((ws / "workspace.yaml").read_text())
    assert data["name"] == "starter"
    assert data["package_path"] == "pbg_smoke"
    assert (ws / "pbg_smoke" / "composites" / "increase-demo.composite.yaml").is_file()
    # the smoke step was dispatched to the runner (as the venv's vwb)
    assert any(a[-1] == "smoke" for a in ran)


def test_execute_aborts_on_a_failing_step(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(local_init.shutil, "which", lambda _: "/usr/bin/uv")
    plan = local_init.build_plan(tmp_path / "viva")
    rc = local_init.execute(
        plan, writer=lambda *_: None,
        runner=lambda argv, cwd, env: 1,  # first shell step fails
    )
    assert rc == 1
    # it stopped before scaffolding
    assert not (tmp_path / "viva" / "workspaces" / "starter").exists()


def test_execute_requires_uv(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(local_init.shutil, "which", lambda _: None)
    out: list[str] = []
    rc = local_init.execute(
        local_init.build_plan(tmp_path / "viva"),
        writer=out.append, runner=lambda argv, cwd, env: 0,
    )
    assert rc == 2
    assert "uv" in "\n".join(out)


def test_next_step_message_names_the_host_and_add_compute(tmp_path: Path):
    plan = local_init.build_plan(tmp_path / "viva")
    msg = local_init.next_step_message(plan)
    assert "Add compute" in msg
    assert "Run this on" in msg
    assert str(plan.starter) in msg


def test_plan_installs_fastmcp_for_the_connector(tmp_path: Path):
    # The starter's viva-local connector must run from the init venv (persistent),
    # not an ephemeral `uv run --with` env, so install_module persists. That needs
    # fastmcp (= the `mcp` extra) in the venv, in every install mode.
    for kw in ({"pypi": True}, {"ref": "v0.6.14"}, {"dev": True}):
        plan = local_init.build_plan(tmp_path / f"viva-{next(iter(kw))}", **kw)
        assert any(
            s.kind == "shell" and any("fastmcp" in a for a in s.argv) for s in plan.steps
        ), f"no fastmcp install step for {kw}"


def test_pin_starter_mcp_json_points_at_the_venv(tmp_path: Path):
    import json
    starter = tmp_path / "ws"; starter.mkdir()
    venv = tmp_path / ".venv"
    local_init._pin_starter_mcp_json(starter, venv)
    cfg = json.loads((starter / ".mcp.json").read_text())
    entry = cfg["mcpServers"]["viva-local"]
    assert entry["command"] == str(local_init._venv_vwb(venv))
    assert entry["args"] == ["mcp", "--workspace", "."]
    assert "uv" not in entry["command"].rsplit("/", 1)[-1]  # a real interpreter, not `uv run --with`
