"""``export_composite`` — the MCP tool that writes a composite as the document compose-api runs.

It builds on the workspace's own interpreter through the env-worker, like the remote run does, and runs nothing.
"""
from __future__ import annotations

import asyncio
import json
import re
import subprocess
import zipfile
from pathlib import Path

import pytest

from vivarium_workbench.lib import mcp_server, remote_run, smoke
from vivarium_workbench.lib.pbg_export import export_composite_pbg

LV = "pbg_smoke.composites.lotka-volterra"


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="mcp-ws")


def _addresses(node: object) -> list[str]:
    if not isinstance(node, dict):
        return []
    own = [node["address"]] if isinstance(node.get("address"), str) else []
    return own + [a for value in node.values() for a in _addresses(value)]


def test_writes_exactly_what_the_exporter_writes_for_compose_api(ws: Path, tmp_path: Path):
    out = mcp_server.tool_export_composite(ws, "lotka-volterra")
    assert out["ok"] is True, out
    assert out["id"] == LV
    path = Path(out["path"])
    assert path == ws.resolve() / ".pbg" / "exports" / "lotka-volterra.pbg"

    direct = export_composite_pbg(ws, LV, tmp_path / "direct.pbg", address_form="registry")
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written == json.loads(direct.read_text(encoding="utf-8"))
    # compose-api refuses `local:!` and bare names: every class must be a dotted module path
    found = _addresses(written)
    assert found and all(re.fullmatch(r"local:[A-Za-z_]\w*(\.[A-Za-z_]\w*)+", a) for a in found), found
    assert sorted(out["addresses"]) == sorted(set(found))


def test_overrides_reach_the_document(ws: Path):
    plain = mcp_server.tool_export_composite(ws, "lotka-volterra", path="plain.pbg")
    changed = mcp_server.tool_export_composite(ws, "lotka-volterra", path="changed.pbg", overrides={"alpha": 1.75})
    assert plain["ok"] and changed["ok"], (plain, changed)
    assert "1.75" not in (ws / "plain.pbg").read_text()
    assert "1.75" in (ws / "changed.pbg").read_text()


@pytest.mark.parametrize("path", ["../escape.pbg", "/tmp/escape-export-composite.pbg", "study.yaml", "workspace.yaml"])
def test_refuses_to_write_outside_the_workspace_or_over_other_files(ws: Path, path: str):
    before = (ws / "workspace.yaml").read_text()
    out = mcp_server.tool_export_composite(ws, "lotka-volterra", path=path)
    assert out["ok"] is False
    assert "inside the workspace" in out["error"]
    assert (ws / "workspace.yaml").read_text() == before
    target = Path(path) if Path(path).is_absolute() else (ws / path)
    assert path == "workspace.yaml" or not target.resolve().exists()


def test_unknown_composite_names_what_is_available(ws: Path):
    out = mcp_server.tool_export_composite(ws, "no-such-composite")
    assert out["ok"] is False
    assert "not found" in out["error"] and "lotka-volterra" in out["available"]


def test_a_bad_parameter_is_an_error_and_writes_nothing(ws: Path):
    out = mcp_server.tool_export_composite(ws, "lotka-volterra", path="bad.pbg", overrides={"no_such_parameter": 1})
    assert out["ok"] is False
    assert "no_such_parameter" in str(out["error"])
    assert not (ws / "bad.pbg").exists()


def test_a_workspace_environment_without_the_workbench_is_named(monkeypatch: pytest.MonkeyPatch):
    """The env-worker runs on the workspace's interpreter, which may not have the workbench installed."""
    import sys

    from vivarium_workbench import env_worker

    monkeypatch.setitem(sys.modules, "vivarium_workbench.lib.remote_run_compose", None)  # its import now fails
    out = env_worker._composite_export({"ref": LV})
    assert "does not have vivarium-workbench" in out["__error__"] and sys.executable in out["__error__"]


def _generator(ws: Path, name: str, body: str) -> str:
    """A composite generator in the scaffold package; returns its id."""
    (ws / "pbg_smoke" / "composites" / f"{name}.py").write_text(
        "from process_bigraph.composite_generator import composite_generator\n\n\n"
        f"@composite_generator(name='{name}', description='test', parameters={{}})\n"
        f"def {name}(core=None):\n    return {body}\n", encoding="utf-8")
    return f"pbg_smoke.composites.{name}.{name}"


def test_an_edited_composite_is_exported_as_it_is_now(ws: Path):
    composite = _generator(ws, "marked", "{'marker': 1111}")
    first = mcp_server.tool_export_composite(ws, composite)
    assert first["ok"] and "1111" in Path(first["path"]).read_text(), first
    _generator(ws, "marked", "{'marker': 2222222}")
    again = mcp_server.tool_export_composite(ws, composite)
    assert again["ok"] and "2222222" in Path(again["path"]).read_text(), again


def test_workspace_files_the_composite_names_travel_with_it(ws: Path):
    (ws / "models").mkdir()
    (ws / "models" / "model.xml").write_text("<sbml/>", encoding="utf-8")
    composite = _generator(ws, "reads_a_file", "{'model_file': 'models/model.xml'}")
    out = mcp_server.tool_export_composite(ws, composite)
    assert out["ok"] is True and out["files"] == ["model.xml"] and out["path"].endswith("reads_a_file.omex"), out
    with zipfile.ZipFile(out["path"]) as omex:
        assert sorted(omex.namelist()) == ["model.xml", "reads_a_file.pbg"]
        assert json.loads(omex.read("reads_a_file.pbg"))["model_file"] == "model.xml"


def test_a_composite_that_records_nothing_is_warned_about(ws: Path):
    out = mcp_server.tool_export_composite(ws, _generator(ws, "silent", "{'marker': 1}"))
    assert out["ok"] and "no emitter" in out["warning"]
    assert "warning" not in mcp_server.tool_export_composite(ws, "lotka-volterra")


def test_only_exports_are_ever_replaced(ws: Path):
    (ws / "mine.pbg").write_text("hand written", encoding="utf-8")
    refused = mcp_server.tool_export_composite(ws, "lotka-volterra", path="mine.pbg")
    assert refused["ok"] is False and "already exists" in refused["error"]
    assert (ws / "mine.pbg").read_text() == "hand written"
    assert mcp_server.tool_export_composite(ws, "lotka-volterra")["ok"]
    assert mcp_server.tool_export_composite(ws, "lotka-volterra")["ok"]  # the default path is re-exported in place


def test_refuses_git_internals_and_symlinks_out_of_the_workspace(ws: Path, tmp_path: Path):
    (ws / ".git").mkdir(exist_ok=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (ws / "link").symlink_to(outside)
    for path in (".git/refs.pbg", ".GIT/refs.pbg", "link/escaped.pbg"):
        out = mcp_server.tool_export_composite(ws, "lotka-volterra", path=path)
        assert out["ok"] is False and "inside the workspace" in out["error"], (path, out)
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("path", ["a-directory.pbg", "a-file/under.pbg", "~no-such-user-here/x.pbg"])
def test_an_unusable_path_is_a_structured_error(ws: Path, path: str):
    (ws / "a-directory.pbg").mkdir()
    (ws / "a-file").write_text("", encoding="utf-8")
    out = mcp_server.tool_export_composite(ws, "lotka-volterra", path=path)
    assert out["ok"] is False and out["error"], out


def test_exports_do_not_make_the_workspace_look_modified(ws: Path):
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    subprocess.run(["git", "add", "-A"], cwd=ws, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base"], cwd=ws, check=True)
    assert mcp_server.tool_export_composite(ws, "lotka-volterra")["ok"]
    status = subprocess.run(["git", "status", "--porcelain", "--", ".pbg/exports", *remote_run._not_workspace_code(ws)],
                            cwd=ws, capture_output=True, text=True, check=True).stdout
    assert "exports" not in status, status


def test_the_mcp_server_offers_the_tool_and_it_writes(ws: Path):
    fastmcp = pytest.importorskip("fastmcp")

    async def call():
        async with fastmcp.Client(mcp_server.build_mcp(ws)) as client:
            names = [t.name for t in await client.list_tools()]
            result = await client.call_tool("export_composite", {"composite": "lotka-volterra"})
            return names, result

    names, result = asyncio.run(call())
    assert "export_composite" in names
    assert result.structured_content["ok"] is True and Path(result.structured_content["path"]).is_file()
