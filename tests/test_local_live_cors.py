"""Opt-in cross-origin READ for the shared hub frontend (Stage 2 "local-live").

`vwb serve --hub-origin <origin>` (→ VIVARIUM_WORKBENCH_HUB_ORIGINS) lets the hosted
hub frontend at that origin fetch this local server's GET endpoints, so
`vivaworkbench.org/app/?api=http://localhost:PORT` renders a running workspace.
Default (unset) is same-origin-only. Writes are NOT enabled (the CSRF guard still
rejects a cross-origin Origin on POST/DELETE).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from vivarium_workbench.api.app import _hub_origins_via_env

HUB = "https://vivaworkbench.org"


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    d = tmp_path / "ws"
    d.mkdir()
    return d


def test_hub_origins_via_env_parsing():
    assert _hub_origins_via_env({}) == []
    assert _hub_origins_via_env({"VIVARIUM_WORKBENCH_HUB_ORIGINS": ""}) == []
    assert _hub_origins_via_env(
        {"VIVARIUM_WORKBENCH_HUB_ORIGINS": " https://a.org/ , https://b.org ,"}
    ) == ["https://a.org", "https://b.org"]


def test_no_cors_header_without_env(inproc_client, ws, monkeypatch):
    monkeypatch.delenv("VIVARIUM_WORKBENCH_HUB_ORIGINS", raising=False)
    r = inproc_client(ws)._tc.get("/health", headers={"Origin": HUB})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_cors_header_for_allowed_origin(inproc_client, ws, monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_HUB_ORIGINS", HUB)
    r = inproc_client(ws)._tc.get("/health", headers={"Origin": HUB})
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") == HUB
    assert "Origin" in r.headers.get("vary", "")


def test_no_cors_header_for_other_origin(inproc_client, ws, monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_HUB_ORIGINS", HUB)
    r = inproc_client(ws)._tc.get("/health", headers={"Origin": "https://evil.example"})
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") is None


def test_trailing_slash_in_env_normalized(inproc_client, ws, monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_HUB_ORIGINS", HUB + "/, https://other.org")
    r = inproc_client(ws)._tc.get("/health", headers={"Origin": HUB})
    assert r.headers.get("access-control-allow-origin") == HUB


def test_preflight_options_answered(inproc_client, ws, monkeypatch):
    monkeypatch.setenv("VIVARIUM_WORKBENCH_HUB_ORIGINS", HUB)
    r = inproc_client(ws)._tc.options(
        "/api/workspace",
        headers={"Origin": HUB, "Access-Control-Request-Method": "GET"},
    )
    assert r.status_code == 204
    assert r.headers.get("access-control-allow-origin") == HUB
    assert "GET" in r.headers.get("access-control-allow-methods", "")


def test_preflight_grants_private_network_access(inproc_client, ws, monkeypatch):
    """Chromium's Private Network Access: a public HTTPS page (the hosted hub)
    fetching a loopback address sends ``Access-Control-Request-Private-Network``
    on the preflight; without the matching grant the browser blocks the GET."""
    monkeypatch.setenv("VIVARIUM_WORKBENCH_HUB_ORIGINS", HUB)
    r = inproc_client(ws)._tc.options(
        "/api/workspace",
        headers={
            "Origin": HUB,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert r.status_code == 204
    assert r.headers.get("access-control-allow-private-network") == "true"


def test_preflight_omits_private_network_grant_when_not_requested(
    inproc_client, ws, monkeypatch
):
    """The grant rides only when the browser asks for it (never volunteered)."""
    monkeypatch.setenv("VIVARIUM_WORKBENCH_HUB_ORIGINS", HUB)
    r = inproc_client(ws)._tc.options(
        "/api/workspace",
        headers={"Origin": HUB, "Access-Control-Request-Method": "GET"},
    )
    assert r.status_code == 204
    assert "access-control-allow-private-network" not in {
        k.lower() for k in r.headers
    }
