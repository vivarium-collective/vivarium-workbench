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

    # Workflow is valid YAML and carries the robust install + gh-pages auto-create.
    doc = yaml.safe_load(wf.read_text())
    assert "jobs" in doc and "publish" in doc["jobs"]
    body = wf.read_text()
    assert "--no-deps" in body, "install must not abort on unresolved workspace sim-deps"
    assert "vivarium-workbench.git@main" in body, "must install workbench from main"
    assert "--orphan gh-pages" in body, "must create gh-pages if absent"
    # New workbenches publish under /workbench with a /dashboard → /workbench
    # redirect so legacy links keep working.
    assert "mkdir -p workbench" in body, "deploys to the workbench/ subdir"
    assert "url=../workbench/" in body, "leaves a /dashboard redirect to /workbench"

    # Script carries the per-repo base-path + interactive-url.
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
    body = wf.read_text()
    # Root publish: writes the CNAME and does NOT deploy into a /workbench subdir
    # or leave a /dashboard redirect (those are the subpath mode).
    assert "> CNAME" in body and "v2ecoli.vivaworkbench.org" in body, "must write the CNAME"
    assert "https://v2ecoli.vivaworkbench.org/" in body
    assert "mkdir -p workbench" not in body, "custom-domain mode must not use a subdir"
    assert "url=../workbench/" not in body, "custom-domain mode has no /dashboard redirect"
    # Robust install + gh-pages auto-create still present.
    assert "--no-deps" in body and "--orphan gh-pages" in body

    # Script builds at base-path "" (root).
    script = sh.read_text()
    assert 'BASE_PATH=""' in script, "custom-domain build must use root base-path"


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
