"""`vivarium-workbench add-dashboard` scaffolds a robust dashboard publish."""
import yaml

from vivarium_workbench.cli import main


def _mk_ws(tmp_path):
    (tmp_path / "workspace.yaml").write_text("name: demo\n")
    return tmp_path


def test_add_dashboard_writes_valid_files(tmp_path):
    ws = _mk_ws(tmp_path)
    rc = main(["add-dashboard", "--workspace", str(ws),
               "--org", "vivarium-collective", "--repo", "viva-demo"])
    assert rc == 0
    wf = ws / ".github" / "workflows" / "publish-dashboard.yml"
    sh = ws / "scripts" / "publish_dashboard.sh"
    assert wf.is_file() and sh.is_file()

    # Workflow is valid YAML and is a THIN CALLER of the reusable workflow;
    # the build/push logic (and the fragile install it used to embed) now live
    # in vivarium-workbench's reusable publish-workbench.yml.
    doc = yaml.safe_load(wf.read_text())
    assert "jobs" in doc and "publish" in doc["jobs"]
    uses = doc["jobs"]["publish"]["uses"]
    assert uses.startswith(
        "vivarium-collective/vivarium-workbench/.github/workflows/publish-workbench.yml@"
    ), f"must call the reusable workflow, got {uses!r}"
    assert doc["jobs"]["publish"]["with"]["publish_dir"] == "workbench"
    body = wf.read_text()
    # The old embedded install/push must be gone (it moved to the reusable workflow).
    assert "vivarium-workbench.git@main" not in body, "no embedded @main install in the caller"
    assert "--orphan gh-pages" not in body, "gh-pages push moved to the reusable workflow"

    # Script (kept for local preview) carries the per-repo base-path + interactive-url.
    script = sh.read_text()
    assert 'BASE_PATH="/viva-demo/workbench"' in script
    assert 'INTERACTIVE_URL="https://github.com/vivarium-collective/viva-demo"' in script


def test_add_dashboard_custom_domain_publishes_at_root(tmp_path):
    """--domain publishes the bundle at the gh-pages ROOT (base-path "") served
    via a CNAME — the per-workspace subdomain model."""
    ws = _mk_ws(tmp_path)
    rc = main(["add-dashboard", "--workspace", str(ws),
               "--org", "vivarium-collective", "--repo", "v2ecoli",
               "--domain", "v2ecoli.vivaworkbench.org"])
    assert rc == 0
    wf = ws / ".github" / "workflows" / "publish-dashboard.yml"
    sh = ws / "scripts" / "publish_dashboard.sh"

    doc = yaml.safe_load(wf.read_text())
    assert "jobs" in doc and "publish" in doc["jobs"]
    # The caller passes the domain to the reusable workflow, which writes the CNAME
    # and publishes at the gh-pages root.
    with_inputs = doc["jobs"]["publish"]["with"]
    assert with_inputs["domain"] == "v2ecoli.vivaworkbench.org", "caller must pass the domain"
    assert doc["jobs"]["publish"]["uses"].endswith("publish-workbench.yml@main") or \
        "publish-workbench.yml@" in doc["jobs"]["publish"]["uses"]

    # Script builds at base-path "" (root) for the custom-domain shape.
    script = sh.read_text()
    assert 'BASE_PATH=""' in script, "custom-domain build must use root base-path"


def test_add_dashboard_hub_mode(tmp_path):
    """--hub scaffolds a caller that publishes at the repo's subdomain root and
    funnels it into the shared frontend: domain=<repo>.vivaworkbench.org, root
    base-path, and hub=<repo> passed through to the reusable workflow."""
    ws = _mk_ws(tmp_path)
    rc = main(["add-dashboard", "--workspace", str(ws),
               "--org", "vivarium-collective", "--repo", "mosaic-compose", "--hub"])
    assert rc == 0
    wf = ws / ".github" / "workflows" / "publish-dashboard.yml"
    doc = yaml.safe_load(wf.read_text())
    with_inputs = doc["jobs"]["publish"]["with"]
    assert with_inputs["hub"] == "mosaic-compose", "caller must pass the ?ws= slug as hub"
    assert with_inputs["domain"] == "mosaic-compose.vivaworkbench.org", \
        "hub mode auto-derives the per-repo subdomain"
    # Hub publishes at the gh-pages root, so the local preview build is root base-path.
    assert 'BASE_PATH=""' in (ws / "scripts" / "publish_dashboard.sh").read_text()


def test_add_dashboard_requires_workspace(tmp_path):
    # No workspace.yaml → refuses with a nonzero exit.
    rc = main(["add-dashboard", "--workspace", str(tmp_path), "--repo", "x"])
    assert rc != 0


def test_add_dashboard_no_clobber(tmp_path):
    ws = _mk_ws(tmp_path)
    assert main(["add-dashboard", "--workspace", str(ws), "--repo", "viva-demo",
                 "--org", "vivarium-collective"]) == 0
    # Second run without --force refuses rather than overwrite.
    assert main(["add-dashboard", "--workspace", str(ws), "--repo", "viva-demo",
                 "--org", "vivarium-collective"]) != 0
    # With --force it succeeds.
    assert main(["add-dashboard", "--workspace", str(ws), "--repo", "viva-demo",
                 "--org", "vivarium-collective", "--force"]) == 0
