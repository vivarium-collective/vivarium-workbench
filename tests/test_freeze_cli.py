def test_freeze_cli_writes_files(tmp_workspace):
    from vivarium_workbench.cli import main
    assert main(["freeze", "--workspace", str(tmp_workspace)]) == 0
    assert (tmp_workspace / "reports" / "frozen" / "manifest.json").is_file()


def test_freeze_check_detects_stale(tmp_workspace):
    from vivarium_workbench.cli import main
    main(["freeze", "--workspace", str(tmp_workspace)])
    assert main(["freeze", "--workspace", str(tmp_workspace), "--check"]) == 0
    spec = next(tmp_workspace.rglob("increase-demo.composite.yaml"))
    spec.write_text(spec.read_text() + "\n# edit\n")
    assert main(["freeze", "--workspace", str(tmp_workspace), "--check"]) == 1
