"""Routes surfacing discovery_delta and the evidence-integrity ledger."""
import pytest
import yaml


def _ws(tmp_path):
    (tmp_path / "workspace.yaml").write_text("name: test-ws\n")
    inv = tmp_path / "investigations" / "demo-inv"
    inv.mkdir(parents=True)
    (inv / "investigation.yaml").write_text(yaml.safe_dump({"name": "demo-inv", "studies": []}))


def test_discovery_delta_route(tmp_path, inproc_client):
    pytest.importorskip("discovery_engine")
    _ws(tmp_path)
    r = inproc_client(workspace=tmp_path).get("/api/discovery-delta/demo-inv")
    assert r.status_code == 200
    d = r.json()
    assert d["available"] is True
    for k in ("added_or_qualified", "gated", "regressions", "proposals", "changed", "unchanged"):
        assert k in d
    assert d["unchanged"] is True  # no prior snapshot -> graceful


def test_evidence_integrity_route(tmp_path, inproc_client):
    pytest.importorskip("discovery_engine")
    _ws(tmp_path)
    r = inproc_client(workspace=tmp_path).get("/api/evidence-integrity/demo-inv")
    assert r.status_code == 200
    d = r.json()
    assert d["available"] is True
    assert isinstance(d["ledger"], list) and "summary" in d and "by_study" in d


def test_engine_activity_route_empty(tmp_path, inproc_client):
    pytest.importorskip("discovery_engine")
    _ws(tmp_path)
    r = inproc_client(workspace=tmp_path).get("/api/engine-activity/demo-inv")
    assert r.status_code == 200
    d = r.json()
    assert d["available"] is True
    assert d["decisions"] == [] and d["decisions_total"] == 0
    assert d["discoveries"] == []
    assert d["discovery_counts"] == {"candidate": 0, "promoted": 0, "held": 0}


def test_engine_activity_route_projects_log_and_ledger(tmp_path, inproc_client):
    pytest.importorskip("discovery_engine")
    (tmp_path / "workspace.yaml").write_text("name: test-ws\n")
    inv = tmp_path / "investigations" / "demo-inv"
    inv.mkdir(parents=True)
    (inv / "investigation.yaml").write_text(yaml.safe_dump({
        "name": "demo-inv", "studies": [],
        "decision_log": [
            {"at": "2026-12-01T00:00:00Z", "actor": "engine", "target": "s1",
             "consequence": "seed_study", "rationale": "frontier gap s1"},
            {"at": "2026-12-01T00:01:00Z", "actor": "engine", "target": "s2",
             "consequence": "author_finding", "rationale": "verified flip"},
        ],
        "discovery_ledger": [
            {"id": "fc:aaa", "phase": "candidate",
             "discovery": {"finding": "f1", "statement": "X contributes to Y"}},
            {"id": "fc:bbb", "phase": "promoted", "discovery_id": "d:bbb",
             "discovery": {"finding": "f2", "statement": "Z is necessary"}},
        ],
    }))
    r = inproc_client(workspace=tmp_path).get("/api/engine-activity/demo-inv")
    assert r.status_code == 200
    d = r.json()
    assert d["available"] is True
    # decisions are reverse-chronological (newest first) and capped-count reported
    assert d["decisions_total"] == 2
    assert [x["consequence"] for x in d["decisions"]] == ["author_finding", "seed_study"]
    # discoveries projected with phase + a human label
    labels = {x["id"]: x["label"] for x in d["discoveries"]}
    assert labels["fc:aaa"] == "X contributes to Y"
    assert d["discovery_counts"]["candidate"] >= 1 and d["discovery_counts"]["promoted"] >= 1
