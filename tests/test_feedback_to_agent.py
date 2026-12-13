"""Tests for the "Send to agent" feedback channel (lib.feedback_agent_views +
the /api/feedback-to-agent route): a collected {meta, annotations} payload is
dropped into <ws>/.pbg/agent-inbox/ as a self-locating Markdown briefing."""
from __future__ import annotations

from pathlib import Path

import yaml

from vivarium_workbench.lib import feedback_agent_views as fav


def _located_body() -> dict:
    return {
        "meta": {"investigation": "paper-figures", "study": "fig-01", "reviewer": "Eran"},
        "annotations": {
            "note-fig01a": [
                {
                    "text": "this node label is clipped",
                    "region": "Visualizations › Figure: fig01a-draft-processes",
                    "section": "Visualizations",
                    "figure": "fig01a-draft-processes.svg",
                    "spot": "top-left (~22% across, ~15% down)",
                    "quote": "gene_expression",
                }
            ],
        },
    }


def test_feedback_to_agent_writes_located_briefing(tmp_path: Path) -> None:
    body, status = fav.feedback_to_agent(tmp_path, _located_body())
    assert status == 200
    assert body["sent"] is True and body["count"] == 1
    out = Path(body["path"])
    # Landed inside the workspace agent inbox.
    assert out.parent == tmp_path / ".pbg" / fav.AGENT_INBOX
    assert out.is_file()
    text = out.read_text(encoding="utf-8")
    # The briefing carries the self-locating context, not just the note.
    assert "**Study:** fig-01" in text
    assert "**Section:** Visualizations" in text
    assert "**Figure:** fig01a-draft-processes.svg" in text
    assert "**Spot in figure:** top-left (~22% across, ~15% down)" in text
    assert "> gene_expression" in text
    assert "this node label is clipped" in text


def test_feedback_to_agent_empty_annotations_is_400(tmp_path: Path) -> None:
    body, status = fav.feedback_to_agent(tmp_path, {"meta": {"study": "s1"}, "annotations": {}})
    assert status == 400
    assert body["sent"] is False and "annotations" in body["error"]
    assert not (tmp_path / ".pbg" / fav.AGENT_INBOX).exists()


def test_feedback_to_agent_slug_cannot_escape_inbox(tmp_path: Path) -> None:
    # A hostile/path-like study name must not place the briefing outside the
    # inbox — it falls back to a safe slug and stays inside .pbg/agent-inbox.
    body, status = fav.feedback_to_agent(
        tmp_path,
        {"meta": {"study": "../../etc/evil"}, "annotations": {"s": [{"text": "x"}]}},
    )
    assert status == 200
    out = Path(body["path"])
    assert out.parent == tmp_path / ".pbg" / fav.AGENT_INBOX
    assert out.is_file()
    # Nothing was written outside the workspace.
    assert not (tmp_path.parent / "etc").exists()


def test_feedback_to_agent_counts_multiple_comments(tmp_path: Path) -> None:
    body, status = fav.feedback_to_agent(
        tmp_path,
        {
            "meta": {"study": "fig-01"},
            "annotations": {
                "a": [{"text": "one"}],
                "b": [{"text": "two"}, {"text": "three"}],
            },
        },
    )
    assert status == 200 and body["count"] == 3
    text = Path(body["path"]).read_text(encoding="utf-8")
    assert "### 1." in text and "### 3." in text


def _ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text(yaml.safe_dump({"name": "ws"}))
    return ws


def test_route_feedback_to_agent(inproc_client, tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    c = inproc_client(workspace=ws)
    r = c.post(
        "/api/feedback-to-agent",
        json={
            "meta": {"study": "fig-01", "reviewer": "Eran"},
            "annotations": {"note-x": [{"text": "please fix", "section": "Overview"}]},
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["sent"] is True and data["count"] == 1
    out = Path(data["path"])
    assert out.is_file()
    assert "**Section:** Overview" in out.read_text(encoding="utf-8")


def test_route_feedback_to_agent_empty_is_400(inproc_client, tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    c = inproc_client(workspace=ws)
    r = c.post("/api/feedback-to-agent", json={"meta": {}, "annotations": {}})
    assert r.status_code == 400
    assert r.json()["sent"] is False


# ── Post issue (GitHub) ──────────────────────────────────────────────────────

import types  # noqa: E402

from vivarium_workbench import gen_readme  # noqa: E402
from vivarium_workbench.lib import github_auth  # noqa: E402


def _issue_body() -> dict:
    return {
        "meta": {"study": "fig-01"},
        "annotations": {"n": [{"text": "cut off", "section": "Visualizations", "figure": "fig01a"}]},
    }


def test_feedback_to_issue_opens_issue(tmp_path: Path, monkeypatch) -> None:
    calls = {}

    def fake_api(method, path, *, token, payload=None, **kw):
        calls.update(method=method, path=path, token=token, payload=payload)
        return 201, {"html_url": "https://github.com/o/r/issues/7", "number": 7}

    monkeypatch.setattr(gen_readme, "repo_slug", lambda _ws: "o/r")
    monkeypatch.setattr(github_auth, "current_session", lambda: types.SimpleNamespace(token="tok"))
    monkeypatch.setattr(github_auth, "api_request", fake_api)

    body, status = fav.feedback_to_issue(tmp_path, _issue_body())
    assert status == 200
    assert body["posted"] is True and body["number"] == 7
    assert body["url"] == "https://github.com/o/r/issues/7"
    # It posted to the right repo with the located briefing as the body.
    assert calls["method"] == "POST" and calls["path"] == "/repos/o/r/issues"
    assert "**Section:** Visualizations" in calls["payload"]["body"]
    assert "fig-01" in calls["payload"]["title"]


def test_feedback_to_issue_no_remote_is_400(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(gen_readme, "repo_slug", lambda _ws: None)
    body, status = fav.feedback_to_issue(tmp_path, _issue_body())
    assert status == 400 and body["posted"] is False


def test_feedback_to_issue_not_signed_in_is_401(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(gen_readme, "repo_slug", lambda _ws: "o/r")
    monkeypatch.setattr(github_auth, "current_session", lambda: None)
    body, status = fav.feedback_to_issue(tmp_path, _issue_body())
    assert status == 401 and body["posted"] is False


def test_feedback_to_issue_empty_is_400(tmp_path: Path) -> None:
    body, status = fav.feedback_to_issue(tmp_path, {"meta": {}, "annotations": {}})
    assert status == 400 and body["posted"] is False


def test_feedback_to_issue_github_error_is_502(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(gen_readme, "repo_slug", lambda _ws: "o/r")
    monkeypatch.setattr(github_auth, "current_session", lambda: types.SimpleNamespace(token="tok"))
    monkeypatch.setattr(
        github_auth, "api_request",
        lambda *a, **k: (422, {"message": "Validation Failed"}),
    )
    body, status = fav.feedback_to_issue(tmp_path, _issue_body())
    assert status == 502 and body["posted"] is False
    assert "Validation Failed" in body["error"]
