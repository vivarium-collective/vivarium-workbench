"""Tests for vivarium_workbench.lib.published_study: ``snapshot.json`` and the ``publish.yaml`` sidecar.

Format and reasoning: docs/published-study.md. The workspace is a real git repository, because the snapshot is keyed by
its commit and a re-run file must be committed as it is. Every negative case gives a document that exists and a reason
text, so a refusal can only come from the rule the case is about (a bare "was refused" would pass for any other error).
"""
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from jsonschema import Draft202012Validator, ValidationError

from vivarium_workbench.lib import _root
from vivarium_workbench.lib.published_study import (
    SIDECAR_NAME,
    SNAPSHOT_FILE,
    SNAPSHOT_JSON_SCHEMA,
    SNAPSHOT_SCHEMA,
    PublishSidecarError,
    load_sidecar,
    plan_snapshot,
    write_snapshot,
)
from vivarium_workbench.lib.workspace_paths import WorkspacePaths

DOCUMENT = b'{"state": {}}'
SHA = "a" * 40


def _git(root, *args):
    """git with every identity and signing setting given here, so the user's own configuration cannot change a test."""
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _commit(root):
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "-m", "x")


def _head(root):
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def ws(tmp_path):
    """A committed workspace with one investigation and two studies: `alpha` (full study.yaml) and `beta` (title only)."""
    saved = _root.get_workspace_root()
    root = tmp_path / "ws"
    root.mkdir()
    (root / "workspace.yaml").write_text(yaml.safe_dump({"name": "test-ws"}))
    inv = root / "investigations" / "main-inv"
    inv.mkdir(parents=True)
    (inv / "investigation.yaml").write_text(yaml.safe_dump({"name": "main-inv", "studies": ["alpha", "beta"]}))
    for slug, extra in (("alpha", {"title": "Alpha study", "claim": "It holds.", "confidence": "Investigating"}),
                        ("beta", {})):
        d = root / "studies" / slug
        d.mkdir(parents=True)
        (d / "study.yaml").write_text(yaml.safe_dump({
            "name": slug, "schema_version": 3, "baseline": [{"name": "core", "composite": f"pkg.{slug}.Core"}],
            **extra,
        }))
    _git(root, "init", "-q")
    _commit(root)
    _root.set_workspace_root(root)
    yield root
    if saved is not None:
        _root.set_workspace_root(saved)


def _unit(**over):
    return {
        "id": "one-point", "label": "One configuration", "document": "rerun/one-point.pbg",
        "environment": {"name": "mash-bb433b1002", "version": 3}, "interval_time": 86400.0,
        "tags": ["nfkb-s3-distance-rerun"], "cost": "about 17 minutes", **over,
    }


def _sidecar(root, slug="alpha", **body):
    d = root / "studies" / slug
    (d / SIDECAR_NAME).write_text(yaml.safe_dump({"schema_version": 1, **body}))
    return d


def _doc(root, slug="alpha", rel="rerun/one-point.pbg", data=DOCUMENT):
    path = root / "studies" / slug / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _plan(root, slugs=("alpha", "beta"), source=None):
    source = {"commit": _head(root)} if source is None else source
    return plan_snapshot(WorkspacePaths.load(root), source, list(slugs))


def _snapshot(root, out, **kw):
    return write_snapshot(_plan(root, **kw), out)


def test_no_sidecar_lists_studies_without_runs(ws):
    """A study that never wrote a publish.yaml is still listed (title, owner, claim) and is given no runs, re-runs or
    staged files; empty provenance values are left out."""
    plan = _plan(ws, source={"commit": SHA, "branch": "", "repo_url": None})
    assert plan.snapshot["schema"] == SNAPSHOT_SCHEMA
    assert plan.snapshot["source"] == {"commit": SHA}
    alpha, beta = plan.snapshot["studies"]
    assert alpha == {"slug": "alpha", "title": "Alpha study", "investigation": "main-inv",
                     "confidence": "Investigating", "claim": "It holds."}
    assert beta == {"slug": "beta", "title": "beta", "investigation": "main-inv"}  # the title falls back to the slug
    assert plan.files == ()


def test_sidecar_stages_the_document_and_hashes_it(ws, tmp_path):
    """The re-run document ends up in the bundle under a path built from the study and unit id, and its sha256 is the hash
    of the bytes in the bundle (a reader can check the file it is about to send)."""
    _sidecar(ws, runs={"collection_tag": "nfkb-s3-distance", "environment": {"name": "mash-bb433b1002", "version": 3},
                       "count": 378}, rerun=[_unit()])
    _doc(ws)
    _commit(ws)
    out = tmp_path / "out"
    snap = _snapshot(ws, out)
    alpha = snap["studies"][0]
    assert alpha["runs"]["count"] == 378
    (unit,) = alpha["rerun"]
    assert unit["document"] == "studies/alpha/rerun/one-point.pbg"
    assert (out / unit["document"]).read_bytes() == DOCUMENT
    assert unit["sha256"] == hashlib.sha256(DOCUMENT).hexdigest()
    assert unit["environment"] == {"name": "mash-bb433b1002", "version": 3}  # the version, so a re-run pins it
    assert "rerun" not in snap["studies"][1]
    Draft202012Validator(SNAPSHOT_JSON_SCHEMA).validate(snap)


def test_five_units_are_accepted(ws, tmp_path):
    """The other side of the limit: five re-run units, each with its own document, are published (the owner's 'a few')."""
    ids = [f"u{i}" for i in range(5)]
    _sidecar(ws, rerun=[_unit(id=i, document=f"rerun/{i}.pbg") for i in ids])
    for i in ids:
        _doc(ws, rel=f"rerun/{i}.pbg")
    _commit(ws)
    out = tmp_path / "out"
    snap = _snapshot(ws, out)
    assert [u["id"] for u in snap["studies"][0]["rerun"]] == ids
    assert all((out / "studies" / "alpha" / "rerun" / f"{i}.pbg").is_file() for i in ids)


def test_a_refusal_writes_nothing(ws, tmp_path):
    """Everything is checked before anything is staged: a valid unit followed by a missing one, or a valid study followed by
    a refused one, leaves the output directory untouched (no half-staged bundle)."""
    _sidecar(ws, rerun=[_unit(id="a1", document="rerun/a1.pbg"), _unit(id="a2", document="rerun/a2.pbg")])
    _doc(ws, rel="rerun/a1.pbg")
    _commit(ws)
    out = tmp_path / "out"
    with pytest.raises(PublishSidecarError, match="a2"):
        _snapshot(ws, out)
    assert not out.exists()
    _sidecar(ws, rerun=[_unit(id="a1", document="rerun/a1.pbg")])
    _sidecar(ws, "beta", rerun=[_unit(id="b1", document="rerun/missing.pbg")])
    _commit(ws)
    with pytest.raises(PublishSidecarError, match="b1"):
        _snapshot(ws, out)
    assert not out.exists()


@pytest.mark.parametrize("document, reason", [
    ("../beta/study.yaml", "must be inside"),
    ("/etc/passwd", "must be inside"),
    ("rerun/../../beta/x.pbg", "must be inside"),
    ("rerun/a.txt", "unsupported file type"),
    ("rerun/missing.pbg", "is not a file"),
    ("rerun/dir.pbg", "is not a file"),
    ("rerun/empty.pbg", "is empty"),
    ("rerun/notjson.pbg", "not a JSON object"),
    ("rerun/list.pbg", "not a JSON object"),
    ("rerun/notzip.omex", "not a zip archive"),
])
def test_an_unusable_document_is_refused(ws, document, reason):
    """A document stays inside its study directory, has a .pbg or .omex name, exists as a file and is what its suffix says
    (compose-api refuses an empty upload; a garbage file would only fail for the reader later). Every other target exists,
    so only the rule named can refuse."""
    d = ws / "studies" / "alpha"
    (d / "rerun").mkdir()
    (d / "rerun" / "dir.pbg").mkdir()
    for name, data in (("a.txt", b"not a document"), ("empty.pbg", b""), ("notjson.pbg", b"{not json"),
                       ("list.pbg", b"[1]"), ("notzip.omex", b"not a zip")):
        (d / "rerun" / name).write_bytes(data)
    (ws / "studies" / "beta" / "x.pbg").write_bytes(DOCUMENT)  # a real document, in another study's directory
    _sidecar(ws, rerun=[_unit(document=document)])
    _commit(ws)
    with pytest.raises(PublishSidecarError, match=re.escape(reason)):
        _plan(ws)


def test_a_link_cannot_carry_an_outside_file_into_the_bundle(ws, tmp_path):
    """A symbolic link named like a document, or a linked directory, is refused when it leads outside the study directory:
    the bundle is for public hosting, and the suffix check only sees the link's name."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.pbg").write_text('{"secret": 1}')
    d = ws / "studies" / "alpha"
    (d / "rerun").mkdir()
    (d / "rerun" / "link.pbg").symlink_to(outside / "secret.pbg")
    (d / "linked").symlink_to(outside)
    for document in ("rerun/link.pbg", "linked/secret.pbg"):
        _sidecar(ws, rerun=[_unit(document=document)])
        _commit(ws)
        with pytest.raises(PublishSidecarError, match="link to outside the study directory"):
            _plan(ws)


def test_a_link_within_the_study_directory_is_followed(ws, tmp_path):
    """The containment is on where a link leads, not on links: one that stays inside the study directory still works."""
    d = ws / "studies" / "alpha"
    (d / "rerun").mkdir()
    (d / "real.pbg").write_bytes(DOCUMENT)
    (d / "rerun" / "one-point.pbg").symlink_to("../real.pbg")
    _sidecar(ws, rerun=[_unit()])
    _commit(ws)
    out = tmp_path / "out"
    snap = _snapshot(ws, out)
    assert (out / snap["studies"][0]["rerun"][0]["document"]).read_bytes() == DOCUMENT


@pytest.mark.parametrize("body, reason", [
    ({"unknown": 1}, "Additional properties"),
    ({"runs": {"collection_tag": "-bad tag"}}, "does not match"),  # compose-api refuses a tag not starting with a letter or digit
    ({"runs": {"collection_tag": "tag\n"}}, "should not be valid"),
    ({"runs": {"environment": {"name": "env", "version": 0}}}, "minimum"),
    ({"runs": {"count": -1}}, "minimum"),
    ({"runs": {"surprise": 1}}, "Additional properties"),
    ({"rerun": [_unit(tags=["x"] * 21)]}, "too long"),  # compose-api allows 20 tags
    ({"rerun": [_unit(id=f"u{i}") for i in range(6)]}, "too long"),  # "a few": five are allowed (below), six are not
    ({"rerun": [_unit(), _unit()]}, "ids must be unique"),
    ({"rerun": [_unit(id="U1")]}, "does not match"),
    ({"rerun": [_unit(id="u1\n")]}, "should not be valid"),  # a final newline would end up in a file name
    ({"rerun": [{k: v for k, v in _unit().items() if k != "interval_time"}]}, "'interval_time' is a required property"),
    ({"rerun": [{k: v for k, v in _unit().items() if k != "environment"}]}, "'environment' is a required property"),
    ({"rerun": [_unit(environment={"name": "e"})]}, "'version' is a required property"),  # a re-run pins the version
    ({"rerun": [_unit(interval_time=-1.0)]}, "minimum"),
    ({"rerun": [_unit(interval_time=float("nan"))]}, "not a finite number"),  # .nan passes `minimum`, then fails at write
    ({"rerun": [_unit(interval_time=float("inf"))]}, "not a finite number"),
])
def test_an_invalid_sidecar_is_refused_for_its_reason(ws, body, reason):
    """Each rule of the sidecar schema, and the finite check JSON Schema cannot express, refuses with the file named and
    the rule's own message. The unit's document exists, so only the rule under test can refuse."""
    _doc(ws)
    _sidecar(ws, **body)
    _commit(ws)
    with pytest.raises(PublishSidecarError, match=re.escape(reason)) as e:
        _plan(ws)
    assert str(ws / "studies" / "alpha" / SIDECAR_NAME) in str(e.value)


@pytest.mark.parametrize("raw, reason", [
    (b"schema_version: 1\nrerun: [unclosed\n", "cannot be read as YAML"),
    (b"schema_version: 1\n# \xff\xfe\n", "cannot be read as YAML"),
    (b"schema_version: 1\nrerun: []\nrerun: []\n", "duplicate key"),  # PyYAML would keep the last and drop every unit
    (b"", "is not of type 'object'"),
    (b"- a\n- b\n", "is not of type 'object'"),
    (b"schema_version: 2\n", "was expected"),  # a later format is never half-read
])
def test_an_unreadable_sidecar_is_refused_naming_the_file(ws, raw, reason):
    """YAML that does not parse, bytes that are not UTF-8, a repeated key and a document that is not a mapping all end
    as a PublishSidecarError that names the file, never as a bare parser error."""
    path = ws / "studies" / "alpha" / SIDECAR_NAME
    path.write_bytes(raw)
    with pytest.raises(PublishSidecarError, match=re.escape(reason)) as e:
        load_sidecar(path.parent)
    assert str(path) in str(e.value)


@pytest.mark.parametrize("name", ["Publish.yaml", "publish.yml", "PUBLISH.YAML"])
def test_a_misspelled_sidecar_is_refused_not_ignored(ws, name):
    """macOS reads Publish.yaml as publish.yaml and Linux CI does not; either way a near-miss must not publish with no
    re-run units and no word about it."""
    (ws / "studies" / "alpha" / name).write_text("schema_version: 1\n")
    with pytest.raises(PublishSidecarError, match="exactly publish.yaml"):
        load_sidecar(ws / "studies" / "alpha")


def test_whole_numbers_written_as_floats_become_integers(ws):
    """YAML's 3.0 passes the integer rule but would be written as 3.0, which compose-api's integer environment_version
    refuses; the snapshot carries 3."""
    _sidecar(ws, runs={"environment": {"name": "e", "version": 3.0}, "count": 378.0},
             rerun=[_unit(environment={"name": "e", "version": 3.0})])
    _doc(ws)
    _commit(ws)
    alpha = _plan(ws).snapshot["studies"][0]
    assert type(alpha["runs"]["environment"]["version"]) is int
    assert type(alpha["runs"]["count"]) is int
    assert type(alpha["rerun"][0]["environment"]["version"]) is int


def test_rerun_files_must_be_committed_as_they_are(ws):
    """The snapshot is keyed by its commit, so the sidecar and every document a reader may send must be that commit's:
    untracked, staged-only and modified files are each refused, and the same files committed are accepted."""
    d = _sidecar(ws, rerun=[_unit()])
    doc = _doc(ws)
    with pytest.raises(PublishSidecarError, match="committed as they are"):  # untracked
        _plan(ws)
    _commit(ws)
    assert _plan(ws).snapshot["studies"][0]["rerun"]  # committed: accepted
    doc.write_bytes(b'{"state": {"changed": 1}}')
    with pytest.raises(PublishSidecarError, match="one-point.pbg"):  # modified after the commit
        _plan(ws)
    _git(ws, "add", "-A")
    with pytest.raises(PublishSidecarError, match="one-point.pbg"):  # staged, not committed
        _plan(ws)
    _commit(ws)
    (d / SIDECAR_NAME).write_text(yaml.safe_dump({"schema_version": 1, "rerun": [_unit(label="Edited")]}))
    with pytest.raises(PublishSidecarError, match="publish.yaml"):  # the sidecar itself, modified
        _plan(ws)


def test_rerun_units_need_a_commit(ws):
    """Without a commit a snapshot has no identity; re-run units are refused rather than published under none."""
    _sidecar(ws, rerun=[_unit()])
    _doc(ws)
    _commit(ws)
    with pytest.raises(PublishSidecarError, match="git repository with a commit"):
        _plan(ws, source={})


def test_a_withdrawn_document_is_not_left_in_the_bundle(ws, tmp_path):
    """Publishing again into the same directory after the author removed the sidecar leaves no document a reader could
    still fetch."""
    d = _sidecar(ws, rerun=[_unit()])
    _doc(ws)
    _commit(ws)
    out = tmp_path / "out"
    _snapshot(ws, out)
    assert (out / "studies" / "alpha" / "rerun" / "one-point.pbg").is_file()
    (d / SIDECAR_NAME).unlink()
    _commit(ws)
    snap = _snapshot(ws, out)
    assert "rerun" not in snap["studies"][0]
    assert not (out / "studies" / "alpha" / "rerun").exists()


@pytest.mark.parametrize("source", [{"commit": SHA, "unexpected": "x"}, {"commit": "abc"}, {"commit": 5}])
def test_the_snapshot_built_is_itself_validated(ws, source):
    """A provenance the schema does not describe fails loudly (a bug in publish, not the author's), instead of writing a
    snapshot.json that does not match the format a host reads."""
    with pytest.raises(ValidationError):
        _plan(ws, source=source)


@pytest.mark.parametrize("text", ["- just\n- a list\n", "foo: [unclosed\n", ""])
def test_a_study_yaml_that_is_not_usable_does_not_stop_the_plan(ws, text):
    """The study's own page reports a broken study.yaml; the snapshot lists the study by its slug and goes on."""
    (ws / "studies" / "beta" / "study.yaml").write_text(text)
    assert _plan(ws).snapshot["studies"][1]["title"] == "beta"


def test_build_bundle_writes_snapshot_json(ws, tmp_path):
    """The real publish writes snapshot.json next to config.json, listing every study, staging the re-run document and
    naming the commit config.json names, which is the repository's HEAD."""
    from vivarium_workbench import publish

    _sidecar(ws, rerun=[_unit()])
    _doc(ws)
    _commit(ws)
    out = tmp_path / "bundle"
    summary = publish.build_bundle(ws, out)

    snap = json.loads((out / SNAPSHOT_FILE).read_text())
    Draft202012Validator(SNAPSHOT_JSON_SCHEMA).validate(snap)
    assert [s["slug"] for s in snap["studies"]] == summary["studies"]
    assert (out / "studies" / "alpha" / "rerun" / "one-point.pbg").read_bytes() == DOCUMENT
    assert snap["source"]["commit"] == _head(ws) == json.loads((out / "config.json").read_text())["commit"]


def test_a_study_page_carries_the_compose_api_its_rerun_links_open(ws, tmp_path):
    """A bundle published with a named backend puts it in each study shell's config, beside the script that reads it, and
    ships that script; one published without says so while building, and its shells carry no address."""
    from vivarium_workbench import publish

    _sidecar(ws, rerun=[_unit()])
    _doc(ws)
    _commit(ws)
    out = tmp_path / "bundle"
    publish.build_bundle(ws, out, compose_api_url="https://compose.example")
    for slug in ("alpha", "beta"):
        html = (out / "studies" / slug / "index.html").read_text(encoding="utf-8")
        assert 'composeApiUrl: "https://compose.example"' in html
        assert "/assets/rerun-link.js" in html
        assert 'id="study-published-rerun"' in html  # where the links go, and the snapshot branch that fills it
        assert 'RerunLink.mount(document.getElementById("study-published-rerun"), window._studyName)' in html
    assert (out / "assets" / "rerun-link.js").is_file()
    assert "composeApiUrl" not in (out / "index.html").read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_a_bundle_ships_links_each_unit_of_its_own_snapshot(ws, tmp_path):
    """The two halves meet in a real bundle: the study shell's config, the scripts it loads (under the base path), its
    snapshot.json and its staged document. The link the page builds names the document at its address in the
    bundle, and that file hashes to the digest in the link; the other settings are the author's, as written in publish.yaml.
    A key renamed on one side only, or a script not shipped or loaded too late, fails here."""
    _sidecar(ws, rerun=[_unit(label="One configuration")])
    _doc(ws)
    _commit(ws)
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(ws, out, base_path="/repo", compose_api_url="https://compose.example")
    ran = subprocess.run(
        ["node", str(Path(__file__).parent / "js" / "check_rerun_link_on_built_bundle.js"), str(out), "alpha",
         "https://org.github.io"],
        check=True, capture_output=True, text=True,
    )
    page = json.loads(ran.stdout.strip().splitlines()[-1])
    assert page["shown"] and len(page["links"]) == 1
    assert {"/repo/assets/data-source.js", "/repo/assets/rerun-link.js"} <= set(page["scripts"])
    link = urlsplit(page["links"][0])
    assert f"{link.scheme}://{link.netloc}" == "https://compose.example" and link.path == "/ui/simulations/new"
    query = parse_qs(link.query)
    document = urlsplit(query["document"][0])
    assert f"{document.scheme}://{document.netloc}" == "https://org.github.io"
    assert document.path == "/repo/studies/alpha/rerun/one-point.pbg"
    staged = out / document.path.removeprefix("/repo/")
    assert hashlib.sha256(staged.read_bytes()).hexdigest() == query["sha256"][0] == hashlib.sha256(DOCUMENT).hexdigest()
    assert query["environment"] == ["mash-bb433b1002"] and query["environment_version"] == ["3"]
    assert query["interval_time"] == ["86400"] and query["tags"] == ["nfkb-s3-distance-rerun"]
    assert query["description"] == ["One configuration"]


def test_a_label_longer_than_a_run_description_may_be_is_refused(ws):
    """The label becomes the re-run's description, which compose-api caps at 2000 characters: past it the page it links
    to refuses the whole link."""
    _sidecar(ws, rerun=[_unit(label="x" * 2000)])
    _doc(ws)
    _commit(ws)
    assert _plan(ws).files  # the limit itself is taken
    _sidecar(ws, rerun=[_unit(label="x" * 2001)])
    with pytest.raises(PublishSidecarError, match="label"):
        _plan(ws)


def test_a_value_that_would_end_the_config_script_cannot(ws, tmp_path):
    """The config is inlined in a <script>: a `</script>` in the named backend's address must not end it."""
    from vivarium_workbench import publish

    out = tmp_path / "bundle"
    publish.build_bundle(ws, out, compose_api_url="https://h.example/</script><script>x()</script>")
    html = (out / "studies" / "alpha" / "index.html").read_text(encoding="utf-8")
    assert "x()</script>" not in html and "h.example/</script>" not in html
    assert "https://h.example/\\u003c/script>" in html  # still the address, written so a parser does not end the script


def test_a_build_with_rerun_units_and_no_backend_says_the_links_will_be_missing(ws, tmp_path, capsys):
    from vivarium_workbench import publish

    _sidecar(ws, rerun=[_unit()])
    _doc(ws)
    _commit(ws)
    publish.build_bundle(ws, tmp_path / "bundle")
    assert "will not offer a Re-run link" in capsys.readouterr().out
    assert "composeApiUrl" not in (tmp_path / "bundle" / "studies" / "alpha" / "index.html").read_text(encoding="utf-8")

    publish.build_bundle(ws, tmp_path / "named", compose_api_url="https://compose.example")
    assert "will not offer a Re-run link" not in capsys.readouterr().out


def test_a_build_without_rerun_units_does_not_warn(ws, tmp_path, capsys):
    from vivarium_workbench import publish

    publish.build_bundle(ws, tmp_path / "bundle")
    assert "Re-run link" not in capsys.readouterr().out


def test_a_refused_publish_changes_nothing(ws, tmp_path):
    """An invalid publish.yaml refuses the publish before the bundle is built: a directory that holds an earlier, complete
    bundle keeps it exactly as it was (its snapshot.json still goes with its own index.html), and an empty one gets
    neither an index nor api/."""
    from vivarium_workbench import publish

    d = _sidecar(ws, rerun=[_unit()])
    _doc(ws)
    _commit(ws)
    out = tmp_path / "bundle"
    publish.build_bundle(ws, out)
    before = {name: (out / name).read_bytes() for name in (SNAPSHOT_FILE, "index.html", "config.json")}

    (d / SIDECAR_NAME).write_text("schema_version: 2\n")
    _commit(ws)
    with pytest.raises(PublishSidecarError):
        publish.build_bundle(ws, out)
    assert {name: (out / name).read_bytes() for name in before} == before
    fresh = tmp_path / "fresh"
    with pytest.raises(PublishSidecarError):
        publish.build_bundle(ws, fresh)
    assert not (fresh / "index.html").exists() and not (fresh / "api").exists()


def test_a_build_that_fails_leaves_no_old_snapshot_beside_it(ws, tmp_path, monkeypatch):
    """Once a build starts it rewrites the bundle, so the snapshot.json of the earlier publish is removed first: if the
    build then fails, no snapshot.json is left claiming a commit and re-run files the half-rewritten bundle may not match."""
    from vivarium_workbench import publish

    _sidecar(ws, rerun=[_unit()])
    _doc(ws)
    _commit(ws)
    out = tmp_path / "bundle"
    publish.build_bundle(ws, out)
    assert (out / SNAPSHOT_FILE).is_file()

    def boom(*args, **kwargs):
        raise RuntimeError("the build fails after it has started")

    monkeypatch.setattr(publish, "_render_home_html", boom)
    with pytest.raises(RuntimeError, match="after it has started"):
        publish.build_bundle(ws, out)
    assert not (out / SNAPSHOT_FILE).exists()
