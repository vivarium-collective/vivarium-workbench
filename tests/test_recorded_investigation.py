"""Recorded external executions reuse Workbench files, DBs and MCP readers."""
import copy
from pathlib import Path

import pytest

from vivarium_workbench.lib.recorded_investigation import (
    FORMAT, import_recorded_workspace, read_recorded_evidence, validate_bundle,
)
from vivarium_workbench.lib import mcp_server, mcp_study


@pytest.fixture
def recorded_bundle():
    return {
        "format": FORMAT, "workspace": "test-recorded", "scope": "simulated", "source": {"engine":"test fixture"},
        "investigation": {"name":"test-inv","title":"Test","members":["test-study"],"status":"completed"},
        "studies":[{"schema_version":3,"name":"test-study","title":"Study","question":"Test?",
                    "status":"completed","baseline":[{"name":"base","composite":"test.model","params":{}}],
                    "recorded_evidence_cycle":"cycle"}],
        "cycles":[{"id":"cycle","status":"completed","synthesis":{"next_question":"Next?"}}],
        "runs":[{"run_id":"original-run","study":"test-study","model":"test.model","label":"Test",
                 "params":{"seed":1}, "provenance":{"authority":"simulated","execution_id":"original-execution"},
                 "samples":[{"step":1,"time":1,"state":{"conversion":0.1}},
                            {"step":2,"time":2,"state":{"conversion":0.2,"preview":{"field_C":[[1.,2.],[3.,4.]]}}}]}],
    }


def test_import_and_readback(tmp_path, recorded_bundle):
    ws=import_recorded_workspace(recorded_bundle,tmp_path/"workspace")
    assert not (ws/".pbg"/"composite-runs.db").exists()
    assert read_recorded_evidence(ws,"test-inv")["run_count"]==1
    study=mcp_study.tool_study_results(ws,"test-study")
    assert study["recorded_cycle"]["id"]=="cycle"
    assert study["runs"][0]["run_id"]=="original-run"
    result=mcp_server.tool_fetch_results(ws,"original-run")
    assert result["status"]=="completed" and result["time"]==[1,2]
    assert result["series"]["conversion"]==[0.1,0.2]
    assert result["recorded_provenance"]["execution_id"]=="original-execution"
    frames=mcp_server.tool_fetch_frames(ws,"original-run",field="field_C")
    assert frames["fields"][0]["n_frames"]==1
    assert frames["fields"][0]["grids"]==[[[1.,2.],[3.,4.]]]
    assert mcp_study.tool_discovery_status(ws,"test-inv")["read_only"]
    assert "read-only" in mcp_study.tool_discovery_next(ws,"test-inv")["error"]
    assert "cannot be executed" in mcp_study.tool_run_study(ws,"test-study")["error"]
    assert (ws/"reports/figures/test-study/recorded-evidence.html").exists()
    with pytest.raises(FileExistsError):
        import_recorded_workspace(recorded_bundle,ws)


@pytest.mark.parametrize("mutation",["duplicate","clock","path","nan"])
def test_fail_closed(recorded_bundle, mutation):
    bundle=copy.deepcopy(recorded_bundle)
    if mutation=="duplicate": bundle["runs"].append(bundle["runs"][0])
    elif mutation=="clock": bundle["runs"][0]["samples"].reverse()
    elif mutation=="path": bundle["runs"][0]["run_id"]="../escape"
    else: bundle["runs"][0]["samples"][0]["state"]["conversion"]=float("nan")
    with pytest.raises(ValueError):
        validate_bundle(bundle)


def test_spatial_functions_registered(tmp_path,recorded_bundle):
    pytest.importorskip("fastmcp")
    import asyncio
    from fastmcp import Client
    ws=import_recorded_workspace(recorded_bundle,tmp_path/"workspace")
    async def check():
        async with Client(mcp_server.build_mcp(ws)) as client:
            tools={t.name for t in await client.list_tools()}
            assert {"fetch_frames","render_movie","fetch_results","study_results"} <= tools
            out=await client.call_tool("fetch_frames",{"run_id":"original-run","field":"field_C"})
            assert out.data["fields"][0]["n_frames"]==1
    asyncio.run(check())
