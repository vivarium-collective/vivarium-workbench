"""What a published bundle says about itself: ``snapshot.json``, built from an optional ``publish.yaml`` per study.

``vivarium-workbench-publish`` writes a frozen copy of one workspace commit. ``snapshot.json`` names that commit and
lists, for each study, the compose-api runs it reports (a collection tag and an environment) and the few runs a reader
may re-run, each with its document staged inside the bundle. The workbench does not serve or authorize any of it: a
host serves the bundle, and a re-run is the reader's own: the page links to the backend's run page, where the reader sends it.

``publish.yaml`` sits beside ``study.yaml`` and is read only here. The study format is untouched.

Two steps, so that a refusal happens before anything is built or written (``publish._do_build``):
:func:`plan_snapshot` reads and checks everything, :func:`write_snapshot` stages the documents. Format and reasoning:
``docs/published-study.md``.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from jsonschema.protocols import Validator

from vivarium_workbench.lib.errors import APIError
from vivarium_workbench.lib.path_safety import resolve_inside
from vivarium_workbench.lib.yaml_io import load_yaml

SNAPSHOT_SCHEMA = "viva-published-study/1"
SNAPSHOT_FILE = "snapshot.json"
SIDECAR_NAME = "publish.yaml"
DOCUMENT_SUFFIXES = (".pbg", ".omex")  # the two forms the workbench's own dispatch uploads (compose-api also takes .sbml)
MAX_RERUN = 5  # "a few runs the author picks": a reader checks the method, the study is not replayed

# compose-api's own limits (compose_api/simulation/labels.py: _TAG, MAX_TAGS, MAX_DESCRIPTION), copied because the service
# is not a dependency. A run option that passes here is not refused for its tags or description there.
_TAG = r"^[A-Za-z0-9][A-Za-z0-9 _.:/+-]{0,63}$"
_MAX_TAGS = 20
_MAX_DESCRIPTION = 2000


def _line(pattern: str) -> dict[str, Any]:
    """A string matching ``pattern`` on a single line. Python's ``$`` also matches before a final newline, which would end
    up in a file name, so a newline is refused outright (``\\Z`` is not JSON Schema regex)."""
    return {"type": "string", "pattern": pattern, "not": {"pattern": "\\n"}}


_ENVIRONMENT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "version"],
    "properties": {"name": {"type": "string", "minLength": 1}, "version": {"type": "integer", "minimum": 1}},
}

_RUNS = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "collection_tag": _line(_TAG),
        "environment": _ENVIRONMENT,
        "count": {"type": "integer", "minimum": 0},
        "note": {"type": "string"},
    },
}

_UNIT = {
    "id": _line(r"^[a-z0-9][a-z0-9_-]*$"),
    "label": {"type": "string", "minLength": 1, "maxLength": _MAX_DESCRIPTION},  # it becomes the re-run's description
    "document": {"type": "string", "minLength": 1},
    "environment": _ENVIRONMENT,
    "interval_time": {"type": "number", "minimum": 0},  # finite is checked in load_sidecar: JSON Schema cannot say it
    "tags": {"type": "array", "maxItems": _MAX_TAGS, "items": _line(_TAG)},
    "cost": {"type": "string"},
}
_UNIT_REQUIRED = ["id", "label", "document", "environment", "interval_time"]

SIDECAR_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["schema_version"],
    "properties": {
        "schema_version": {"const": 1},
        "runs": _RUNS,
        "rerun": {
            "type": "array",
            "maxItems": MAX_RERUN,
            "items": {"type": "object", "additionalProperties": False, "required": _UNIT_REQUIRED, "properties": _UNIT},
        },
    },
}

# The keys of publish._snapshot_provenance. A bundle built outside git has no commit, and so no identity: a host must
# not key it, and publish refuses to give it re-run units.
_SOURCE_KEYS = ("repo_slug", "repo_url", "commit_url", "branch", "lockfile", "generated_at")

SNAPSHOT_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["schema", "source", "studies"],
    "properties": {
        "schema": {"const": SNAPSHOT_SCHEMA},
        "source": {
            "type": "object",
            "additionalProperties": False,
            "properties": {**{k: {"type": "string"} for k in _SOURCE_KEYS}, "commit": {"type": "string", "pattern": r"^[0-9a-f]{40,64}$"}},
        },
        "studies": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["slug", "title"],
                "properties": {
                    "slug": {"type": "string", "minLength": 1},
                    "investigation": {"type": "string"},
                    "title": {"type": "string"},
                    "confidence": {"type": "string"},
                    "claim": {"type": "string"},
                    "runs": _RUNS,
                    "rerun": {
                        "type": "array",
                        "maxItems": MAX_RERUN,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": [*_UNIT_REQUIRED, "sha256"],
                            "properties": {
                                **_UNIT,
                                # where the document is in the bundle, not where the author kept it
                                "document": {"type": "string", "pattern": r"^studies/[^/]+/rerun/[a-z0-9][a-z0-9_-]*\.(pbg|omex)$"},
                                "sha256": {"type": "string", "pattern": r"^[0-9a-f]{64}$"},
                            },
                        },
                    },
                },
            },
        },
    },
}


class PublishSidecarError(ValueError):
    """A ``publish.yaml`` that cannot be published: refused rather than shipped half-described."""


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that refuses a repeated key. PyYAML keeps the last one, so a second ``rerun:`` would drop the first."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)  # type: ignore[no-untyped-call]
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _messages(validator: Validator, data: Any) -> list[str]:
    return [
        f"{'/'.join(str(p) for p in e.absolute_path) or '<top>'}: {e.message}"
        for e in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    ]


def _sidecar_path(study_dir: Path) -> Path | None:
    """The study's ``publish.yaml``, or None. A file spelled any other way (``Publish.yaml``, ``publish.yml``) is refused,
    not ignored: macOS would read the first and Linux CI neither."""
    for entry in study_dir.iterdir():
        if entry.name != SIDECAR_NAME and entry.name.lower() in {SIDECAR_NAME, "publish.yml"}:
            raise PublishSidecarError(f"{entry}: the file must be named exactly {SIDECAR_NAME}")
    path = study_dir / SIDECAR_NAME
    return path if path.is_file() else None


def _whole_numbers(data: dict[str, Any]) -> None:
    """YAML's ``3.0`` is a valid JSON Schema integer but would be written as ``3.0``, which compose-api's integer
    ``environment_version`` refuses: make it ``3``."""
    runs = data.get("runs") or {}
    for env in [runs.get("environment"), *(u["environment"] for u in data.get("rerun") or [])]:
        if env:
            env["version"] = int(env["version"])
    if "count" in runs:
        runs["count"] = int(runs["count"])


def load_sidecar(study_dir: Path) -> dict[str, Any] | None:
    """The study's ``publish.yaml``, validated; None when the study has none. Every refusal names the file."""
    path = _sidecar_path(study_dir)
    if path is None:
        return None
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)  # noqa: S506 - a SafeLoader
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise PublishSidecarError(f"{path}: cannot be read as YAML: {e}") from e
    problems = _messages(Draft202012Validator(SIDECAR_JSON_SCHEMA), data)
    if not problems:
        units = data.get("rerun") or []
        ids = [u["id"] for u in units]
        if len(ids) != len(set(ids)):
            problems.append("rerun: ids must be unique")
        problems += [
            f"rerun/{i}/interval_time: {u['interval_time']} is not a finite number"
            for i, u in enumerate(units)
            if not math.isfinite(u["interval_time"])
        ]
    if problems:
        raise PublishSidecarError(f"{path}: " + "; ".join(problems))
    _whole_numbers(data)
    return data  # type: ignore[no-any-return]  # validated to be a mapping above


def _read_document(study_dir: Path, unit: dict[str, Any]) -> tuple[Path, bytes]:
    """A re-run unit's document: its real path and bytes, after refusing what would put the wrong file in a public bundle
    (outside the study directory, by name or by a link) or what compose-api would refuse (empty, not a document)."""
    where = f"{study_dir / SIDECAR_NAME}: rerun {unit['id']!r}"
    try:
        named = resolve_inside(study_dir, unit["document"], what="document", suffixes=DOCUMENT_SUFFIXES)
    except APIError as e:
        raise PublishSidecarError(f"{where}: {e.message}") from e
    real = named.resolve()
    if not real.is_relative_to(study_dir.resolve()):
        raise PublishSidecarError(f"{where}: {unit['document']!r} is a link to outside the study directory")
    if not real.is_file():
        raise PublishSidecarError(f"{where}: {unit['document']!r} is not a file (missing, or a directory)")
    data = real.read_bytes()
    if not data:
        raise PublishSidecarError(f"{where}: {unit['document']!r} is empty")
    if named.suffix.lower() == ".pbg":
        try:
            ok = isinstance(json.loads(data), dict)
        except ValueError:
            ok = False
        if not ok:
            raise PublishSidecarError(f"{where}: {unit['document']!r} is not a JSON object, which a .pbg document is")
    elif not zipfile.is_zipfile(io.BytesIO(data)):
        raise PublishSidecarError(f"{where}: {unit['document']!r} is not a zip archive, which an .omex is")
    return real, data


def _not_committed(root: Path, paths: list[Path]) -> list[str]:
    """Those of ``paths`` that git does not hold committed and unchanged: untracked, modified, staged but not committed,
    or ignored."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--ignored", "--", *map(str, paths)],
            capture_output=True, text=True, timeout=30, check=True,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise PublishSidecarError(f"cannot ask git whether the re-run files are committed: {e}") from e
    return [line[3:] for line in out.stdout.splitlines()]


@dataclass(frozen=True)
class SnapshotPlan:
    """A checked snapshot: its content, and the documents :func:`write_snapshot` stages as (bundle path, bytes)."""

    snapshot: dict[str, Any]
    files: tuple[tuple[str, bytes], ...]
    slugs: tuple[str, ...]


def plan_snapshot(wp: Any, source: dict[str, str], slugs: list[str]) -> SnapshotPlan:
    """Read and check everything ``snapshot.json`` needs, writing nothing.

    ``wp`` is the workspace's ``WorkspacePaths``; ``source`` is ``publish._snapshot_provenance``'s dict. Raises
    :class:`PublishSidecarError` for a ``publish.yaml`` that is invalid, names a document that is not usable, or (when it
    has re-run units) is not committed as it is: the snapshot is keyed by its commit, and a reader must send the file
    that commit holds. ``jsonschema.ValidationError`` means the snapshot built is itself invalid, a bug here.
    """
    studies: list[dict[str, Any]] = []
    files: list[tuple[str, bytes]] = []
    checked: list[Path] = []
    for slug in slugs:
        study_dir = wp.study_dir(slug, must_exist=True)
        spec_path = study_dir / "study.yaml"
        try:
            spec = load_yaml(spec_path) if spec_path.is_file() else None
        except (OSError, yaml.YAMLError):
            spec = None  # the study's own page reports a broken study.yaml; the snapshot lists the study by its slug
        spec = spec if isinstance(spec, dict) else {}
        try:
            owner = wp.study_owner(slug)
        except (AttributeError, OSError, yaml.YAMLError):  # reads the same broken study.yaml
            owner = None
        entry: dict[str, Any] = {"slug": slug, "title": str(spec.get("title") or slug)}
        for key, value in (("investigation", owner), ("confidence", spec.get("confidence")),
                           ("claim", spec.get("claim"))):
            if value:
                entry[key] = str(value).strip()
        sidecar = load_sidecar(study_dir)
        if sidecar and sidecar.get("runs"):
            entry["runs"] = sidecar["runs"]
        units = []
        for unit in (sidecar or {}).get("rerun") or []:
            real, data = _read_document(study_dir, unit)
            rel = f"studies/{slug}/rerun/{unit['id']}{Path(unit['document']).suffix.lower()}"  # a suffix already vetted
            files.append((rel, data))
            checked.append(real)
            units.append({**unit, "document": rel, "sha256": hashlib.sha256(data).hexdigest()})
        if units:
            entry["rerun"] = units
            checked.append(study_dir / SIDECAR_NAME)
        studies.append(entry)
    if files:
        if not source.get("commit"):
            raise PublishSidecarError(
                "re-run units need the workspace to be a git repository with a commit: a snapshot is keyed by its commit")
        if dirty := _not_committed(wp.root, checked):
            raise PublishSidecarError(
                "the re-run files must be committed as they are, so the snapshot's commit holds what a reader will send "
                "(untracked, modified or ignored: " + ", ".join(dirty) + ")")
    snapshot = {"schema": SNAPSHOT_SCHEMA, "source": {k: v for k, v in source.items() if v}, "studies": studies}
    Draft202012Validator(SNAPSHOT_JSON_SCHEMA).validate(snapshot)
    return SnapshotPlan(snapshot, tuple(files), tuple(slugs))


def write_snapshot(plan: SnapshotPlan, out_dir: Path) -> dict[str, Any]:
    """Stage the plan's documents in the bundle and return the snapshot to write as ``snapshot.json``.

    What an earlier publish left in ``out_dir`` under ``studies/<slug>/rerun/`` is removed first, so a document the author
    withdrew is not still served beside a snapshot that no longer lists it."""
    for slug in plan.slugs:
        shutil.rmtree(out_dir / "studies" / slug / "rerun", ignore_errors=True)
    for rel, data in plan.files:
        dest = out_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return plan.snapshot
