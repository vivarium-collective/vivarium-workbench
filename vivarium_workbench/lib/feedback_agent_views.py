"""``POST /api/feedback-to-agent`` builder — hand collected inline feedback
straight to a local coding agent (Claude Code / Codex) instead of only writing a
YAML into the workspace.

The study page's capture widget (``static/study-feedback.js``) collects a
reviewer's notes as a canonical ``{meta, annotations}`` payload. "Save to
workspace" persists them for the ``/viva-*`` responder skills; "Send to agent"
(this view) drops the SAME payload, rendered as a readable Markdown briefing,
into the workspace **agent inbox** — ``<ws>/.pbg/agent-inbox/`` — a well-known
folder a running agent session watches, so a reviewer's note reaches the agent
directly (the agent fixes the figure, edits the prose, …) with no copy-paste.

Local-only and best-effort: it writes a file under the workspace and returns the
path. There is no network egress — the agent is another process on the same
machine. In the read-only published bundle there is no backend, so the widget
never calls this.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

from vivarium_workbench.lib.atomic_io import atomic_write_text
from vivarium_workbench.lib.path_safety import plain_name

AGENT_INBOX = "agent-inbox"


def _ts() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def _render_markdown(meta: dict, annotations: dict) -> str:
    """Render the feedback payload as a readable agent briefing."""
    lines = ["# Reviewer feedback from the workbench", ""]
    inv = meta.get("investigation") or ""
    study = meta.get("study") or ""
    who = meta.get("reviewer") or "reviewer"
    when = meta.get("generated_at") or _dt.datetime.now().isoformat(timespec="seconds")
    if inv:
        lines.append(f"- **Investigation:** {inv}")
    if study:
        lines.append(f"- **Study:** {study}")
    lines.append(f"- **Reviewer:** {who}")
    lines.append(f"- **Captured:** {when}")
    lines.append("")
    lines.append("## Comments")
    lines.append("")
    n = 0
    for sid, entries in (annotations or {}).items():
        if not isinstance(entries, list):
            continue
        for e in entries:
            if not isinstance(e, dict):
                continue
            n += 1
            region = e.get("region") or sid
            disp = e.get("disposition")
            tag = {"ok": " 👍", "revise": " ✏️"}.get(disp or "", "")
            lines.append(f"### {n}. {region}{tag}")
            # Self-locating context so the agent knows WHERE this was said.
            if e.get("section"):
                lines.append(f"- **Section:** {e['section']}")
            if e.get("figure"):
                lines.append(f"- **Figure:** {e['figure']}")
            if e.get("spot"):
                lines.append(f"- **Spot in figure:** {e['spot']}")
            lines.append(f"- `{sid}`")
            quote = e.get("quote")
            if quote:
                lines.append("")
                lines.append(f"> {quote}")
            text = e.get("text") or e.get("note") or ""
            lines.append("")
            lines.append(text if text else "_(no note)_")
            lines.append("")
    if not n:
        lines.append("_(no comments)_")
        lines.append("")
    return "\n".join(lines) + "\n"


def _parse_payload(body: dict) -> "tuple[dict, dict, int]":
    """Pull ``meta``, ``annotations`` and the comment count out of a payload."""
    body = body or {}
    raw_meta = body.get("meta")
    meta: dict = raw_meta if isinstance(raw_meta, dict) else {}
    raw_ann = body.get("annotations")
    annotations: dict = raw_ann if isinstance(raw_ann, dict) else {}
    count = 0
    for v in annotations.values():
        if isinstance(v, list):
            count += len(v)
    return meta, annotations, count


def feedback_to_agent(ws_root: Path, body: dict) -> "tuple[dict, int]":
    """POST /api/feedback-to-agent: drop a ``{meta, annotations}`` payload into
    the workspace agent inbox as a Markdown briefing a watching agent can act on.

    Body::

        {meta: {investigation?, study?, reviewer?, generated_at?, ...},
         annotations: {section_id: [{text|note, quote?, disposition?, region?}], ...}}

    Returns ``({sent: True, path, count}, 200)`` on success.

    - 400 ``{sent: False, error: "annotations required"}`` — nothing to send.
    - 500 ``{sent: False, error: ...}`` — write failure.
    """
    meta, annotations, count = _parse_payload(body)
    if not count:
        return {"sent": False, "error": "annotations required"}, 400
    try:
        inbox = Path(ws_root) / ".pbg" / AGENT_INBOX
        inbox.mkdir(parents=True, exist_ok=True)
        # plain_name keeps the slug from escaping the inbox dir; a path-like or
        # otherwise invalid name falls back to "feedback" rather than failing.
        raw = str(meta.get("study") or meta.get("investigation") or "feedback")
        try:
            slug = plain_name(raw)
        except Exception:
            slug = "feedback"
        out = inbox / f"{_ts()}-{slug}.md"
        atomic_write_text(out, _render_markdown(meta, annotations))
        return {"sent": True, "path": str(out), "count": count}, 200
    except Exception as exc:  # best-effort, surface the reason
        return {"sent": False, "error": f"{type(exc).__name__}: {exc}"}, 500


def feedback_to_issue(ws_root: Path, body: dict) -> "tuple[dict, int]":
    """POST /api/feedback-to-issue: open a GitHub issue from the collected
    ``{meta, annotations}`` feedback, using the workspace's GitHub remote and the
    signed-in GitHub session (the same auth the Branches tab uses). The issue body
    is the SAME Markdown briefing as "Send to agent".

    Returns ``({posted: True, url, number, count}, 200)`` on success.

    - 400 — no comments, or the workspace has no GitHub remote.
    - 401 — not signed in to GitHub (connect in the Branches tab).
    - 502 — the GitHub API call failed.
    """
    meta, annotations, count = _parse_payload(body)
    if not count:
        return {"posted": False, "error": "annotations required"}, 400

    from vivarium_workbench import gen_readme
    from vivarium_workbench.lib import github_auth

    slug = gen_readme.repo_slug(Path(ws_root))
    if not slug:
        return {"posted": False, "error": "workspace has no GitHub remote"}, 400
    session = github_auth.current_session()
    if not session or not session.token:
        return {
            "posted": False,
            "error": "not signed in to GitHub — connect in the Branches tab first",
        }, 401

    subject = meta.get("study") or meta.get("investigation") or "study"
    plural = "s" if count != 1 else ""
    title = f"Reviewer feedback: {subject} ({count} comment{plural})"
    md = _render_markdown(meta, annotations)
    try:
        status, resp = github_auth.api_request(
            "POST", f"/repos/{slug}/issues", token=session.token,
            payload={"title": title, "body": md},
        )
    except Exception as exc:
        return {"posted": False, "error": f"{type(exc).__name__}: {exc}"}, 502
    if status not in (200, 201) or not isinstance(resp, dict):
        msg = resp.get("message") if isinstance(resp, dict) else str(resp)
        return {"posted": False, "error": f"GitHub API error ({status}): {msg}"}, 502
    return {
        "posted": True,
        "url": resp.get("html_url"),
        "number": resp.get("number"),
        "count": count,
    }, 200
