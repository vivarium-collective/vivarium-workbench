"""Generate the "Known plugins" table in ``docs/plugins-registry.md``.

The curated list of known workbench plugins is **not** hand-maintained here: it
ships in the plugin catalog (``viva_superpowers/catalog/plugins.json``, read via
:func:`viva_superpowers.catalog.load_plugins`). This module renders that catalog
into the Markdown table between the

    <!-- BEGIN:known-plugins --> … <!-- END:known-plugins -->

markers in ``docs/plugins-registry.md``, so adding or removing a plugin is one
edit in the catalog repo rather than a PR to this file.

Usage::

    python -m vivarium_workbench.gen_plugins_registry            # rewrite the doc
    python -m vivarium_workbench.gen_plugins_registry --check     # CI: exit 1 if stale

``tests/test_gen_plugins_registry.py::test_committed_doc_is_fresh`` runs the
``--check`` as part of the normal pytest CI (mirrors ``test_generate_ts_is_current``).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

#: The doc whose "Known plugins" table is generated. Lives at the repo root,
#: a sibling of the ``vivarium_workbench`` package (works under an editable install).
DOC_PATH = Path(__file__).resolve().parents[1] / "docs" / "plugins-registry.md"

_BEGIN = "<!-- BEGIN:known-plugins -->"
_END = "<!-- END:known-plugins -->"

GEN_NOTE = (
    "<!-- generated from the plugin catalog "
    "(viva_superpowers.catalog.load_plugins) by "
    "`python -m vivarium_workbench.gen_plugins_registry` — edit the catalog, not this table -->"
)


def _cell(text: object) -> str:
    """Flatten a value into one Markdown table cell (collapse whitespace, escape pipes)."""
    return " ".join(str(text).split()).replace("|", "\\|")


def _repo_cell(repo: str) -> str:
    """A ``[owner/repo](url)`` link, or the bare slug/url when it is not a GitHub URL."""
    repo = str(repo or "").strip()
    if not repo:
        return ""
    label = repo
    for prefix in ("https://github.com/", "http://github.com/"):
        if repo.startswith(prefix):
            label = repo[len(prefix):].rstrip("/")
            break
    return f"[{_cell(label)}]({repo})" if repo.startswith("http") else _cell(repo)


def _list_cell(values: object, *, code: bool = False) -> str:
    """Join a list into one cell; empty renders an em dash. ``code`` wraps each item in backticks."""
    items = [str(v).strip() for v in (values or []) if str(v).strip()]
    if not items:
        return "—"
    if code:
        return ", ".join(f"`{_cell(v)}`" for v in items)
    return _cell("; ".join(items))


def render_known_plugins_table(plugins: list[dict]) -> str:
    """Render the catalog into the "Known plugins" Markdown table (with the gen note)."""
    lines = [
        GEN_NOTE,
        "",
        "| Plugin | Repo | Adds | Requires | Status |",
        "|---|---|---|---|---|",
    ]
    for p in sorted(plugins, key=lambda d: str(d.get("name") or "")):
        name = _cell(p.get("name") or "")
        repo = _repo_cell(p.get("repo") or "")
        adds = _list_cell(p.get("adds"))
        requires = _list_cell(p.get("requires"), code=True)
        status = _cell(p.get("status") or "")
        lines.append(f"| `{name}` | {repo} | {adds} | {requires} | {status} |")
    return "\n".join(lines)


def build_doc(text: str, plugins: list[dict]) -> str:
    """Return ``text`` with the marked "Known plugins" block replaced by a fresh table."""
    if _BEGIN not in text or _END not in text:
        raise ValueError(
            f"{DOC_PATH.name} is missing the {_BEGIN} … {_END} markers around the Known plugins table"
        )
    body = render_known_plugins_table(plugins)
    pattern = re.compile(re.escape(_BEGIN) + r".*?" + re.escape(_END), re.DOTALL)
    return pattern.sub(lambda _m: f"{_BEGIN}\n{body}\n{_END}", text)


def _load_catalog() -> list[dict]:
    from viva_superpowers.catalog import load_plugins

    return load_plugins()


def generate(*, check: bool = False, doc: Path | None = None) -> int:
    """Regenerate (or ``--check``) the doc's "Known plugins" table from the catalog.

    Returns a process exit code: 0 on success / up-to-date, 1 if ``check`` and the
    table is stale.
    """
    doc_path = Path(doc) if doc else DOC_PATH
    current = doc_path.read_text(encoding="utf-8")
    updated = build_doc(current, _load_catalog())

    if check:
        if current != updated:
            print(
                f"{doc_path} Known-plugins table is stale — run: "
                "python -m vivarium_workbench.gen_plugins_registry",
                flush=True,
            )
            return 1
        print(f"{doc_path.name} Known-plugins table is up to date.", flush=True)
        return 0

    if current != updated:
        doc_path.write_text(updated, encoding="utf-8")
        print(f"✓ regenerated {doc_path}", flush=True)
    else:
        print(f"{doc_path.name} already up to date.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="exit 1 if the table is stale (CI)")
    args = ap.parse_args(argv)
    return generate(check=args.check)


if __name__ == "__main__":
    sys.exit(main())
