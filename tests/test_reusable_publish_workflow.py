"""The reusable `publish-workbench.yml` (workflow_call) builds from a lockfile,
never a loose @main re-resolve, and supports both the subdir and custom-domain
publish shapes. Structural assertions on the YAML (a live run is validated by
the pilot, not pytest)."""

from pathlib import Path

import yaml

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "publish-workbench.yml"


def test_workflow_exists_and_parses():
    assert WF.is_file(), "reusable publish-workbench.yml missing"
    doc = yaml.safe_load(WF.read_text())
    # YAML parses "on:" as the boolean True key; accept either.
    on = doc.get("on", doc.get(True))
    assert "workflow_call" in on, "must be a reusable workflow_call workflow"
    inputs = on["workflow_call"]["inputs"]
    for key in ("publish_dir", "domain", "workbench_ref"):
        assert key in inputs, f"missing input {key}"


def test_builds_from_lockfile_not_at_main_reresolve():
    body = WF.read_text()
    # The whole point: build from vivarium-workbench's own lock, add workspace --no-deps.
    assert "uv sync" in body, "must build from the lockfile (uv sync)"
    assert "--no-deps" in body, "workspace must install --no-deps"
    # The broken pattern must never come back.
    assert "vivarium-workbench.git@" not in body, "must not loose-install vivarium-workbench from git"
    assert 'uv pip install "vivarium-workbench @' not in body, "must not re-resolve the whole graph"


def test_gh_pages_push_modes():
    body = WF.read_text()
    assert "--orphan gh-pages" in body, "must create gh-pages if absent"
    assert "CNAME" in body, "custom-domain mode must (re)write the CNAME"
    assert "url=../" in body, "subdir mode must leave a /dashboard redirect"
    assert "contents: write" in body, "needs write permission to push gh-pages"


def test_hub_mode_input_and_redirect():
    """Hub mode = custom-domain publish (bundle at root + CNAME) PLUS overwriting
    index.html with a redirect into the single shared frontend at vivaworkbench.org,
    so the repo's own subdomain stops serving a frozen baked frontend."""
    doc = yaml.safe_load(WF.read_text())
    inputs = doc.get("on", doc.get(True))["workflow_call"]["inputs"]
    assert "hub" in inputs, "reusable workflow must accept a `hub` input (the ?ws= slug)"
    body = WF.read_text()
    # The redirect overlay funnels the subdomain into the apex shell.
    assert "vivaworkbench.org/?ws=" in body, "hub mode must redirect index.html into /app/ via ?ws="
    # Hub reuses the custom-domain root publish (bundle IS the gh-pages root + CNAME).
    assert 'inputs.hub' in body, "push step must branch on the hub input"
