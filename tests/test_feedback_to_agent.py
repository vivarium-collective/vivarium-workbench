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


def test_route_accepts_broken_study_card_payload(inproc_client, tmp_path: Path) -> None:
    """The failed-to-load error card's inline script builds this exact
    {meta, annotations} shape (study_page._spec_error_card); the endpoint must
    accept it and write a briefing that names the broken study and carries the
    structural error as context. Guards the card↔endpoint payload contract."""
    ws = _ws(tmp_path)
    c = inproc_client(workspace=ws)
    r = c.post(
        "/api/feedback-to-agent",
        json={
            "meta": {
                "study": "mcv-02-annual-divergence",
                "reviewer": "reviewer",
                "generated_at": "2026-12-19T10:00:00.000Z",
                "source": "study-failed-to-load",
            },
            "annotations": {
                "study-failed-to-load": [
                    {
                        "region": "Study failed to load",
                        "section": "study.yaml (failed to load)",
                        "text": "this study won't open for review",
                        "quote": "variants[0] ('vendored') must declare 'source' or 'extends'",
                    }
                ]
            },
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["sent"] is True and data["count"] == 1
    out = Path(data["path"])
    assert out.is_file()
    # The inbox file is named for the broken study…
    assert "mcv-02-annual-divergence" in out.name
    text = out.read_text(encoding="utf-8")
    # …and the briefing carries the note + the structural error as context.
    assert "**Study:** mcv-02-annual-divergence" in text
    assert "this study won't open for review" in text
    assert "> variants[0] ('vendored') must declare 'source' or 'extends'" in text


def test_route_feedback_to_agent_empty_is_400(inproc_client, tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    c = inproc_client(workspace=ws)
    r = c.post("/api/feedback-to-agent", json={"meta": {}, "annotations": {}})
    assert r.status_code == 400
    assert r.json()["sent"] is False


# ── Post issue (GitHub) ──────────────────────────────────────────────────────

from urllib.parse import parse_qs, urlparse  # noqa: E402

from vivarium_workbench import gen_readme  # noqa: E402


def _issue_body() -> dict:
    return {
        "meta": {"study": "fig-01"},
        "annotations": {"n": [{"text": "cut off", "section": "Visualizations", "figure": "fig01a"}]},
    }


def test_feedback_to_issue_builds_compose_url(tmp_path: Path, monkeypatch) -> None:
    # "Post issue" no longer files anything itself (and needs no signed-in GitHub
    # session): it returns a prefilled GitHub "new issue" compose URL that the
    # reviewer opens, reviews, and submits in their own browser.
    monkeypatch.setattr(gen_readme, "repo_slug", lambda _ws: "o/r")
    body, status = fav.feedback_to_issue(tmp_path, _issue_body())
    assert status == 200
    assert body["posted"] is False and body["compose"] is True
    u = urlparse(body["url"])
    assert u.netloc == "github.com" and u.path == "/o/r/issues/new"
    # Title + the located-briefing body are prefilled on the draft.
    q = parse_qs(u.query)
    assert "fig-01" in q["title"][0]
    assert "**Section:** Visualizations" in q["body"][0]
    assert body["title"] == q["title"][0] and body["count"] == 1


def test_feedback_to_issue_no_remote_is_400(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(gen_readme, "repo_slug", lambda _ws: None)
    body, status = fav.feedback_to_issue(tmp_path, _issue_body())
    assert status == 400 and body["posted"] is False


def test_feedback_to_issue_empty_is_400(tmp_path: Path) -> None:
    body, status = fav.feedback_to_issue(tmp_path, {"meta": {}, "annotations": {}})
    assert status == 400 and body["posted"] is False
