"""Claude-Science field-report P0 batch: F3 (uv system python), F4 (composite arg
aliases), F2b (sandbox-aware smoke)."""

from vivarium_workbench.lib import local_init, mcp_server, smoke


def test_f3_local_init_prefers_system_python():
    plan = local_init.build_plan("/tmp/ci-science-x", pypi=True)
    venv_steps = [s for s in plan.steps if "uv" in s.argv and "venv" in s.argv]
    assert venv_steps, "no uv venv step"
    assert all("--python-preference" in s.argv and "system" in s.argv for s in venv_steps)


def test_f4_composite_arg_aliases_are_uniform():
    # Every tool that takes a composite accepts composite / composite_id / id →
    # its own canonical name (one failed call per guess before this).
    def canon(tool: str, name: str) -> str:
        return mcp_server._TOOL_PARAM_ALIASES.get(tool, {}).get(name, name)
    for tool, canonical in (("run_simulation", "composite_id"),
                            ("run_ensemble", "generator"),
                            ("check_composite", "composite")):
        for alias in ("composite", "composite_id", "id"):
            assert canon(tool, alias) == canonical, (tool, alias)
    # and the alias layer actually rewrites a guessed arg on check_composite
    assert mcp_server._apply_param_aliases("check_composite", {"composite_id": "x"}) == {"composite": "x"}


def test_f2b_smoke_server_check_skips_when_sandboxed(monkeypatch, tmp_path):
    def _refuse():
        raise OSError("bind: permission denied")
    monkeypatch.setattr(smoke, "_free_port", _refuse)
    ok, detail = smoke._check_server(tmp_path)
    assert ok is True and detail.startswith("skipped: sandboxed")
