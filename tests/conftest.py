"""Test config for vivarium-dashboard.

The dashboard package itself is import-able from the venv (``pip install -e .``)
so we don't need to munge sys.path for ``vivarium_workbench.*``. We do need
the fixture workspaces (``_fixtures/<name>/<pbg_pkg>``) on sys.path for
end-to-end tests that import the workspace's own package.
"""
from __future__ import annotations
import ast
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

_FIXTURES = Path(__file__).parent / "_fixtures"
for fixture_ws in _FIXTURES.iterdir() if _FIXTURES.is_dir() else []:
    if fixture_ws.is_dir() and (fixture_ws / "workspace.yaml").exists():
        p = str(fixture_ws)
        if p not in sys.path:
            sys.path.insert(0, p)

# ---------------------------------------------------------------------------
# Core-only mode: the suite without the SMS plugin (docs/backend-adapters.md step P3, K1)
# ---------------------------------------------------------------------------
#
# CORE_MODE is
#   "absent"  the plugin is not installed as a real package: the core installed without it (`--no-group plugins`:
#             the `core-only` CI job and scripts/pytest_core_only.sh, step P4b). A namespace left by a stray root
#             `vivarium_workbench_sms/__pycache__` counts as absent, as it does for the provider registry;
#   "off"     the plugin is installed but VIVARIUM_WORKBENCH_BACKEND_PROVIDERS=none turns providers off;
#   None      the normal suite.
#
# Absent: a test module whose top-level runtime statements import the plugin cannot be collected and is ignored, as
# is a module marked `plugin` whole (module_needs_plugin_to_collect); any other test marked `plugin` becomes
# xfail(strict=True) -- a setup error or failure counts as xfailed, a pass is a strict XPASS (a failure: the mark is
# stale). Off: a `plugin` test is skipped.

PLUGIN_PACKAGE = "vivarium_workbench_sms"
_PROVIDERS_ENV = "VIVARIUM_WORKBENCH_BACKEND_PROVIDERS"   # lib.backends.provider.PROVIDERS_ENV


def _is_plugin_module(name: str) -> bool:
    return name == PLUGIN_PACKAGE or name.startswith(PLUGIN_PACKAGE + ".")


def _plugin_is_real_package() -> bool:
    """The registry's rule (lib/backends/provider._real_package): a spec with a real origin, not a namespace."""
    import importlib.util

    try:
        spec = importlib.util.find_spec(PLUGIN_PACKAGE)
    except (ImportError, ValueError):
        return False
    return spec is not None and spec.origin not in (None, "namespace") and spec.submodule_search_locations is not None


def _core_mode() -> str | None:
    if not _plugin_is_real_package():
        return "absent"
    if (os.environ.get(_PROVIDERS_ENV) or "").strip().lower() == "none":
        return "off"
    return None


CORE_MODE = _core_mode()

_GUARDING_EXCEPTIONS = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}


def _is_type_checking(test) -> bool:
    return ((isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
            or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"))


def _guards_import_error(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any((isinstance(n, ast.Name) and n.id in _GUARDING_EXCEPTIONS)
               or (isinstance(n, ast.Attribute) and n.attr in _GUARDING_EXCEPTIONS) for n in names)


def plugin_imports_at_module_level(source: str, local_needs_plugin=None) -> list[int]:
    """The line numbers of the plugin imports a module runs when it is imported (so: when pytest collects it).

    Counted, in the module body and in the bodies of top-level ``if`` / ``with`` / ``try`` / ``for`` / ``while`` /
    ``match`` / ``class`` statements, and in every expression those run at import time -- simple statements (assign,
    expression, ``assert``, ``raise``, ...), compound-statement headers (``if`` / ``while`` tests, ``for`` iterables,
    ``with`` items, ``match`` subjects), function and class decorators (``@pytest.mark.parametrize(..., _ids())``),
    default arguments, and class bases / keywords:
    - ``import`` / ``from ... import`` of the plugin, and ``importlib.import_module("<plugin>...")``;
    - an import of a sibling test-tree module (``from test_backends_existing import ws``) for which
      ``local_needs_plugin(name)`` is true -- the plugin arrives transitively;
    - a call to a function of this module whose body imports the plugin, directly or through another such function
      (``MODULES = CORE + _plugin_modules()``).
    Not counted: an import inside a function that is not called at import time, an ``if TYPE_CHECKING:`` body (its
    ``else`` is counted), and the body of a ``try`` whose handlers catch ``ImportError`` (or a parent of it) --
    collection survives those.
    """
    tree = ast.parse(source)
    lines: list[int] = []

    def _is_plugin_call(node) -> bool:
        return (isinstance(node, ast.Call) and isinstance(node.func, (ast.Attribute, ast.Name))
                and (getattr(node.func, "attr", None) or getattr(node.func, "id", None)) == "import_module"
                and bool(node.args) and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str) and _is_plugin_module(node.args[0].value))

    def _needs(module: str | None) -> bool:
        if not module:
            return False
        if _is_plugin_module(module):
            return True
        return local_needs_plugin is not None and bool(local_needs_plugin(module.split(".")[0]))

    def _imports_anywhere(node) -> bool:
        for n in ast.walk(node):
            if isinstance(n, ast.Import) and any(_needs(a.name) for a in n.names):
                return True
            if isinstance(n, ast.ImportFrom) and n.level == 0 and _needs(n.module):
                return True
            if _is_plugin_call(n):
                return True
        return False

    # The module's functions that import the plugin when called (a fixpoint over calls between them).
    functions = {f.name: f for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    importing = {name for name, f in functions.items() if _imports_anywhere(f)}
    changed = True
    while changed:
        changed = False
        for name, f in functions.items():
            if name not in importing and any(
                    isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in importing
                    for n in ast.walk(f)):
                importing.add(name)
                changed = True

    def _runs_plugin_import(node) -> bool:
        # Like ast.walk, but a lambda's body does not run at import time.
        todo = [node]
        while todo:
            n = todo.pop()
            if isinstance(n, ast.Lambda):
                continue
            if _is_plugin_call(n) or (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                                      and n.func.id in importing):
                return True
            todo.extend(ast.iter_child_nodes(n))
        return False

    def check(*exprs) -> None:
        """The expressions a statement evaluates at import time (its body aside): count the first that imports."""
        for e in exprs:
            if e is not None and _runs_plugin_import(e):
                lines.append(e.lineno)
                return

    def visit(body) -> None:
        for stmt in body:
            if isinstance(stmt, ast.Import):
                if any(_needs(a.name) for a in stmt.names):
                    lines.append(stmt.lineno)
            elif isinstance(stmt, ast.ImportFrom):
                if stmt.level == 0 and _needs(stmt.module):
                    lines.append(stmt.lineno)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # The body runs when called; the decorators and defaults run now. (Annotations are skipped: the
                # test tree uses `from __future__ import annotations`.)
                check(*stmt.decorator_list, *stmt.args.defaults, *stmt.args.kw_defaults)
            elif isinstance(stmt, ast.ClassDef):
                check(*stmt.decorator_list, *stmt.bases, *(k.value for k in stmt.keywords))
                visit(stmt.body)
            elif isinstance(stmt, ast.If):
                check(stmt.test)
                if not _is_type_checking(stmt.test):
                    visit(stmt.body)
                visit(stmt.orelse)
            elif isinstance(stmt, ast.Try) or type(stmt).__name__ == "TryStar":
                if not any(_guards_import_error(h) for h in stmt.handlers):
                    visit(stmt.body)
                for h in stmt.handlers:
                    visit(h.body)
                visit(stmt.orelse)
                visit(stmt.finalbody)
            elif isinstance(stmt, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While)):
                if isinstance(stmt, (ast.With, ast.AsyncWith)):
                    check(*(item.context_expr for item in stmt.items))
                elif isinstance(stmt, ast.While):
                    check(stmt.test)
                else:
                    check(stmt.iter)
                visit(stmt.body)
                visit(getattr(stmt, "orelse", []))
            elif isinstance(stmt, ast.Match):
                check(stmt.subject, *(c.guard for c in stmt.cases))
                for case in stmt.cases:
                    visit(case.body)
            elif _runs_plugin_import(stmt):
                # Any other simple statement (assign, expression, assert, raise, del, ...) runs whole at import.
                lines.append(stmt.lineno)

    visit(tree.body)
    return sorted(lines)


def declares_plugin_mark(source: str) -> bool:
    """A top-level ``pytestmark = ...`` whose value names the ``plugin`` mark (alone or in a list)."""
    for stmt in ast.parse(source).body:
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target] if isinstance(
            stmt, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets) and stmt.value is not None:
            for node in ast.walk(stmt.value):
                if isinstance(node, ast.Attribute) and node.attr == "plugin" and isinstance(
                        node.value, ast.Attribute) and node.value.attr == "mark":
                    return True
    return False


_PLUGIN_IMPORT_CACHE: dict[tuple[str, int, bool], bool] = {}


def module_imports_plugin(path: Path, _visiting: frozenset[str] = frozenset(), *, count_marked: bool = False) -> bool:
    """Whether importing this test-tree module imports the plugin, directly or through a sibling module it imports
    (``from test_backends_existing import ws``). AST only; cached by path and mtime; an import cycle counts as no.

    ``count_marked=True`` (what collection uses: ``module_needs_plugin_to_collect``) also counts a module that declares
    a whole-module ``pytestmark`` naming ``plugin``, and a module importing such a sibling."""
    try:
        key = (str(path), path.stat().st_mtime_ns, count_marked)
    except OSError:
        return False
    if key in _PLUGIN_IMPORT_CACHE:
        return _PLUGIN_IMPORT_CACHE[key]
    if str(path) in _visiting:
        return False
    visiting = _visiting | {str(path)}

    def _sibling_needs_plugin(name: str) -> bool:
        sibling = path.parent / f"{name}.py"
        return sibling != path and sibling.is_file() and module_imports_plugin(
            sibling, visiting, count_marked=count_marked)

    try:
        source = path.read_text(encoding="utf-8")
        result = (count_marked and declares_plugin_mark(source)) or bool(
            plugin_imports_at_module_level(source, _sibling_needs_plugin))
    except (SyntaxError, UnicodeDecodeError, OSError):
        result = False      # let pytest report it
    if result or not _visiting:     # inside a cycle a "no" may be provisional; a "yes" is always final
        _PLUGIN_IMPORT_CACHE[key] = result
    return result


def module_needs_plugin_to_collect(path: Path) -> bool:
    """Whether the core-only run ignores this module: it imports the plugin at module level (as far as the AST
    detector sees), OR it declares a whole-module ``pytestmark = pytest.mark.plugin`` (or imports such a sibling).

    The second clause makes marking a pure-plugin module whole ALWAYS a valid fix, even for an import-time plugin use
    the detector misses. Trade-off: such a module's tests are not collected in the core-only run at all, so they are
    never strict-xfailed there -- a stale whole-module mark (a module that no longer needs the plugin) is not caught
    by an XPASS. tests/test_plugin_test_marking.py's hollow-mark check (the module must reference the plugin) is the
    guard for that instead."""
    return module_imports_plugin(path, count_marked=True)


def _test_modules() -> list[Path]:
    root = Path(__file__).parent
    return sorted(p for p in root.rglob("test_*.py") if "_fixtures" not in p.relative_to(root).parts)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "plugin: needs the SMS plugin (vivarium_workbench_sms) installed with providers on; strict-xfail when the "
        "plugin is absent, skipped with VIVARIUM_WORKBENCH_BACKEND_PROVIDERS=none (step P3 core-only job)")


def pytest_ignore_collect(collection_path, config):
    if CORE_MODE != "absent":
        return None
    if collection_path.suffix == ".py" and collection_path.name.startswith("test_") \
            and module_needs_plugin_to_collect(collection_path):
        return True
    return None


def pytest_collection_modifyitems(config, items):
    if CORE_MODE is None:
        return
    if CORE_MODE == "absent":
        mark = pytest.mark.xfail(strict=True, reason="core-only: needs the SMS plugin (absent)")
    else:
        mark = pytest.mark.skip(reason=f"core-only: needs the SMS plugin with providers on ({_PROVIDERS_ENV}=none)")
    for item in items:
        if item.get_closest_marker("plugin") is not None:
            item.add_marker(mark)


#: Core-only counts for the job summary. pytest_runtest_logreport also runs on the xdist controller (the reports
#: carry their keywords), so on the controller these cover every worker.
_CORE_ONLY_COUNTS: dict[str, set[str]] = {"plugin_items": set(), "xfailed": set(), "xpassed": set()}


def pytest_runtest_logreport(report):
    if CORE_MODE is None or "plugin" not in report.keywords:
        return
    state = _CORE_ONLY_COUNTS
    state["plugin_items"].add(report.nodeid)
    if getattr(report, "wasxfail", None) is not None and report.skipped:
        state["xfailed"].add(report.nodeid)
    elif report.when == "call" and report.failed and "XPASS" in str(report.longrepr or ""):
        state["xpassed"].add(report.nodeid)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if CORE_MODE is None or hasattr(config, "workerinput"):
        return
    state = _CORE_ONLY_COUNTS
    ignored = [p.name for p in _test_modules() if module_needs_plugin_to_collect(p)] if CORE_MODE == "absent" else []
    collect_errors = sorted({r.nodeid or str(getattr(r, "fspath", "?")) for r in terminalreporter.stats.get("error", [])
                             if getattr(r, "when", None) == "collect"})
    lines = [f"### Core-only mode: plugin {CORE_MODE}", ""]
    if collect_errors or exitstatus == pytest.ExitCode.INTERRUPTED:
        lines += [
            f"> [!CAUTION]\n> **{len(collect_errors)} test module(s) failed to COLLECT** (exit status "
            f"{int(exitstatus)}): their tests did not run at all. A module that imports the plugin at import time "
            "without the detector seeing it (tests/conftest.py `plugin_imports_at_module_level`) lands here.",
            "",
            *[f"- collection error: `{e}`" for e in collect_errors],
            "",
        ]
    lines += [
        f"- test modules ignored (import the plugin at module level, or marked `plugin` whole): **{len(ignored)}**",
        f"- `plugin`-marked tests run in this job: **{len(state['plugin_items'])}**",
        f"- of those xfailed: **{len(state['xfailed'])}**; strict XPASS (stale mark): **{len(state['xpassed'])}**",
    ]
    terminalreporter.write_line("")
    for line in lines:
        terminalreporter.write_line(line)
    out = os.environ.get("GITHUB_STEP_SUMMARY")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
            if ignored:
                fh.write("\n<details><summary>ignored modules</summary>\n\n"
                         + "\n".join(f"- `{n}`" for n in ignored) + "\n\n</details>\n")
    if out:   # GitHub annotations, so the run page shows them without opening the log
        for e in collect_errors:
            terminalreporter.write_line(
                f"::error title=core-only collection error::{e} failed to collect; its tests did not run")


# ---------------------------------------------------------------------------
# Global catalog isolation
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session", autouse=True)
def _isolate_viva_home(tmp_path_factory):
    """Point the GLOBAL workspace catalog at a temp dir for the whole run.

    ``cli serve`` calls ``workspace_catalog.add(workspace)`` on every boot so the
    workspace shows up in other dashboards' switchers. That add is idempotent by
    PATH — and every test workspace is a fresh ``tmp_path``, so each spawned
    server appended a new entry to the developer's REAL ``~/.pbg/workspaces.json``.
    ``dashboard_client`` spawns one per test across 34 files, and nothing ever
    removed them: an observed catalog had **9,116 entries, 9,113 of them dead
    pytest temp dirs**, dating back months. The switcher dropdown reads this file,
    so the leak eventually made the real UI unusable.

    ``discovery_engine.integration.workspace_catalog`` resolves its home as
    ``$VIVA_HOME or $PBG_HOME or ~/.pbg``, so setting an env var is the supported
    way to redirect it. Set in ``os.environ`` (not via monkeypatch, which is
    function-scoped) because ``dashboard_client`` passes ``os.environ.copy()`` to
    the server subprocess — the actual writer.

    Uses ``VIVA_HOME``, the canonical name, and every test that redirects the
    catalog for itself uses the same key — so an override is a plain replacement
    and precedence never enters into it. (``PBG_HOME`` is the deprecated alias and
    is intentionally unused in tests: a session default on one variable and
    per-test overrides on the *other* would mean the higher-precedence one wins
    regardless of who set it last.)

    Session-scoped rather than per-test to preserve today's behaviour exactly: one
    catalog accumulating across the run, just not in the user's home.
    """
    home = tmp_path_factory.mktemp("viva_home")
    previous = os.environ.get("VIVA_HOME")
    os.environ["VIVA_HOME"] = str(home)
    try:
        yield home
    finally:
        if previous is None:
            os.environ.pop("VIVA_HOME", None)
        else:
            os.environ["VIVA_HOME"] = previous


# ---------------------------------------------------------------------------
# Live-deployment isolation
# ---------------------------------------------------------------------------

#: Where an unconfigured viva-api client is pointed for the whole test run.
#: Port 1 is not bindable by an ordinary process, so a connection there is
#: refused immediately and deterministically — the same failure CI already
#: gets, just no longer contingent on what happens to be listening.
UNREACHABLE_VIVA_API_BASE = "http://127.0.0.1:1"


@pytest.fixture(scope="session", autouse=True)
def _isolate_viva_api_base():
    """Point the viva-api client at a closed port for the whole run.

    ``sms_api_client.sms_api_base()`` falls back to
    ``http://localhost:8080`` when neither ``VIVA_API_BASE`` nor
    ``SMS_API_BASE`` is set — and **8080 is exactly where a developer's SSM
    tunnel to the live dev deployment listens** (``sms-proxy.sh -s smsvpctest``,
    the documented way to reach it). So on a laptop with the tunnel up, any
    test that resolves a build talked to the real ``sms-api-stanford-test``.

    That is how ``test_study_run_baseline_pinned_deployment_409_over_real_http``
    came to fail locally while CI stayed green: its spawned server resolved a
    **real** simulator from the live deployment instead of degrading to "no
    remote build resolved", so the response was ``400 num_generations is
    required`` from a stage the test never meant to reach. The test's docstring
    had recorded "this test's spawned subprocess has no real sms-api to reach"
    as a property of the test; it was really a property of the machine.

    Read the near-miss, because it is the actual reason this fixture exists
    rather than a one-line fix in that test: the only thing that stopped the
    run from being **dispatched to real AWS Batch** was that this study
    declares no ``n_generations``/``n_seeds``, so ``remote_run_submit``
    refused at its own guard. A fixture study carrying those two knobs would
    have submitted a real, billable campaign from a unit test.

    Set in ``os.environ`` rather than via monkeypatch for the same reason as
    :func:`_isolate_viva_home`: ``dashboard_client`` hands
    ``os.environ.copy()`` to the server subprocess, which is the process that
    actually makes these calls. Both names are set because ``_sms_api_base``
    reads ``VIVA_API_BASE`` first and ``SMS_API_BASE`` as the legacy alias —
    setting only one leaves the other free to point somewhere real.

    Tests that want a specific base still ``monkeypatch.setenv`` it (function
    scope wins over this); tests that want the *unconfigured* default must
    delete **both** names, which is what "unconfigured" has always meant.

    With the plugin physically absent (``CORE_MODE == "absent"``, the core-only job) the aliases and both
    ``REMOTE_PINNED`` spellings are instead **removed** for the session (step P4b2): the client they isolate is not
    installed, and with no provider installed a set alias makes server start-up refuse. A developer's exported alias
    must not turn every core-only server test into a refusal, and spawned servers (``os.environ.copy()``) inherit the
    clean environment -- they can never fall back to the tunnel, because nothing installed reads the aliases.
    """
    aliases = ("VIVA_API_BASE", "SMS_API_BASE")
    if CORE_MODE == "absent":
        aliases += ("VIVARIUM_WORKBENCH_REMOTE_PINNED", "VIVARIUM_DASHBOARD_REMOTE_PINNED")
    previous = {k: os.environ.get(k) for k in aliases}
    for k in previous:
        if CORE_MODE == "absent":
            os.environ.pop(k, None)
        else:
            os.environ[k] = UNREACHABLE_VIVA_API_BASE
    # The explicit name (``serve --backend-base-url``) outranks both aliases and opts a
    # process into running on that backend: a developer's exported value must never leak
    # into a test run, and tests that want it set it themselves (monkeypatch).
    previous["VIVARIUM_WORKBENCH_BACKEND_BASE_URL"] = os.environ.pop(
        "VIVARIUM_WORKBENCH_BACKEND_BASE_URL", None)
    try:
        yield UNREACHABLE_VIVA_API_BASE
    finally:
        for k, v in previous.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---------------------------------------------------------------------------
# Shared dashboard_client fixture
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).parent.parent


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class _Response:
    def __init__(self, status_code: int, body: bytes, headers=None):
        self.status_code = status_code
        self._body = body
        # Case-insensitive header map (keys lowercased) so tests can assert
        # Content-Type / Content-Disposition regardless of the server's casing.
        self.headers = {str(k).lower(): v for k, v in (headers or {}).items()}

    def json(self):
        return json.loads(self._body.decode())

    @property
    def text(self):
        return self._body.decode()


class _Client:
    def __init__(self, base_url: str):
        self.base_url = base_url

    def _request(self, method: str, path: str, *, json_body=None):
        import urllib.request
        import urllib.error
        url = self.base_url + path
        data = json.dumps(json_body).encode() if json_body is not None else None
        headers = {"Content-Type": "application/json"} if data else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return _Response(r.status, r.read(), headers=r.headers)
        except urllib.error.HTTPError as e:
            return _Response(e.code, e.read(), headers=e.headers)

    def get(self, path: str):
        return self._request("GET", path)

    def post(self, path: str, json=None):
        return self._request("POST", path, json_body=json)

    def delete(self, path: str, json=None):
        return self._request("DELETE", path, json_body=json)


def spawn_dashboard_server(workspace: Path, *, extra_env=None) -> tuple[str, subprocess.Popen]:
    """Spawn the live FastAPI app against ``workspace`` and block until it answers
    ``/health``; return ``(base_url, proc)``.

    This is the shared boot path used by :func:`dashboard_client` (function scope)
    and by the module-scoped server fixtures in the API test files that boot once
    per file instead of once per test. It spawns the production server via the
    ``serve`` CLI (``startup.serve_fastapi``, which writes the
    ``.pbg/server/server-info`` readiness file) — not the retired stdlib server.py.

    Stop the returned process with :func:`stop_dashboard_server`.
    """
    workspace = Path(workspace)
    port = _free_port()
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(_REPO_ROOT), str(workspace), env.get("PYTHONPATH", "")])
    if extra_env:
        env.update({k: str(v) for k, v in extra_env.items()})
    proc = subprocess.Popen(
        [sys.executable, "-m", "vivarium_workbench.cli", "serve",
         "--workspace", str(workspace), "--port", str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    client = _Client(base_url)
    # serve_fastapi writes server-info before uvicorn binds the port, so wait
    # for the app to actually answer /health — not just for the file to exist.
    # 240 * 0.25s = 60s: CI cold-start + generator discovery can exceed the
    # old 15s budget, which caused flaky server-fixture TimeoutErrors.
    for _ in range(240):
        if proc.poll() is not None:  # process died during startup
            out, err = proc.communicate(timeout=2)
            pytest.fail(
                f"server exited during startup (code {proc.returncode}):\n"
                f"stdout:\n{out.decode()}\nstderr:\n{err.decode()}"
            )
        try:
            if client.get("/health").status_code == 200:
                break
        except Exception:
            pass
        time.sleep(0.25)
    else:
        proc.terminate()
        out, err = proc.communicate(timeout=2)
        pytest.fail(
            f"server did not answer /health within 60s:\n"
            f"stdout:\n{out.decode()}\nstderr:\n{err.decode()}"
        )
    return base_url, proc


def stop_dashboard_server(proc: subprocess.Popen) -> None:
    """Terminate a server started by :func:`spawn_dashboard_server`."""
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


@pytest.fixture
def dashboard_client():
    """Factory: dashboard_client(workspace=path) -> _Client.

    Spawns a subprocess server against the given workspace and tears it
    down at the end of the test.  Future endpoint tests (Tasks 8-11) reuse
    this fixture via conftest.py.
    """
    procs = []

    def _make(workspace: Path) -> _Client:
        base_url, proc = spawn_dashboard_server(workspace)
        procs.append(proc)
        return _Client(base_url)

    yield _make

    for p in procs:
        stop_dashboard_server(p)


class _InProcClient:
    """A ``_Client``-shaped client that drives the FastAPI app IN-PROCESS.

    Same surface as :class:`_Client` (``get`` / ``post`` / ``delete`` returning
    a :class:`_Response`), so a test converts from ``dashboard_client`` to
    ``inproc_client`` by name alone.

    Why it exists: ``dashboard_client`` spawns a fresh ``uvicorn`` subprocess per
    call — a ~6.75s boot (app import + workspace ``build_core`` + bind) re-paid
    on every one of ~150 call sites across the suite, which dominated CI
    wall-clock and billed minutes. This drives the same app object via Starlette's
    in-process transport: the app imports once per worker (~1.4s) and each request
    is sub-100ms, ~65x cheaper per call. It exercises the real routes, middleware,
    and DI — not a mock.

    Isolation: uses ``create_app()`` (a fresh app per client) with
    ``get_workspace`` dependency-overridden to this test's workspace, AND sets the
    process-global workspace root (lib functions that read the global, not the DI,
    resolve correctly). No ws package is imported in-process, so fixture
    workspaces that share a package name (e.g. ``pbg_demo``) don't collide in
    ``sys.modules`` the way they would if the app ran them inline.

    Not a universal replacement. Endpoints that need a real bound socket (SSE
    streaming, concurrent-request timing) or that assert on real Host/Origin
    handling must stay on ``dashboard_client``. Endpoints that delegate to the
    per-session env-worker subprocess (registry/composite walks) still subprocess
    out — correct, but not faster in-process; convert those only when the file's
    cost is the server boot, not the worker call.
    """

    def __init__(self, test_client):
        self._tc = test_client

    def _wrap(self, r) -> _Response:
        return _Response(r.status_code, r.content, headers=r.headers)

    def get(self, path: str):
        return self._wrap(self._tc.get(path))

    def post(self, path: str, json=None):
        return self._wrap(self._tc.post(path, json=json))

    def delete(self, path: str, json=None):
        # httpx's .delete() takes no json= kwarg; a DELETE with a body must go
        # through .request() (the subprocess _Client.delete DOES accept a body).
        return self._wrap(self._tc.request("DELETE", path, json=json))


@pytest.fixture
def inproc_client():
    """Factory: inproc_client(workspace=path) -> _InProcClient (in-process).

    Drop-in for ``dashboard_client`` for tests whose endpoints are safe to run
    in-process (see :class:`_InProcClient`). Restores the global workspace root
    on teardown so it doesn't leak into later tests in the same worker.
    """
    from fastapi.testclient import TestClient

    from vivarium_workbench.api.app import create_app, get_workspace
    from vivarium_workbench.lib import _root

    saved_root = _root.get_workspace_root()
    clients: list = []

    def _make(workspace: Path) -> _InProcClient:
        workspace = Path(workspace)
        # Both resolution paths: DI (get_workspace) AND the process-global root
        # that non-DI lib functions read.
        _root.set_workspace_root(workspace)
        app = create_app()
        app.dependency_overrides[get_workspace] = lambda: workspace
        # base_url on loopback so the DNS-rebinding guard admits the Host and no
        # Origin header is sent (matches the subprocess client; CSRF allows it).
        tc = TestClient(app, base_url="http://127.0.0.1")
        clients.append(tc)
        return _InProcClient(tc)

    yield _make

    for tc in clients:
        try:
            tc.close()
        except Exception:
            pass
    if saved_root is not None:
        _root.set_workspace_root(saved_root)


@pytest.fixture
def tmp_workspace(tmp_path):
    """A writable copy of the small ``ws_increase_demo`` fixture (file-based
    composite + workspace viz classes), so freeze can write ``reports/`` into it."""
    import shutil
    dest = tmp_path / "ws"
    shutil.copytree(_FIXTURES / "ws_increase_demo", dest,
                    ignore=shutil.ignore_patterns("__pycache__", ".pbg", "reports"))
    return dest


# ---------------------------------------------------------------------------
# Minimal workspace fixture for study-run tests (dry-run guard, CLI, etc.)
# ---------------------------------------------------------------------------

@pytest.fixture
def fixture_study_ws(tmp_path):
    """Return (ws_path, study_slug) for a minimal workspace with one baseline study.

    The workspace has:
      - workspace.yaml  (name + package_path)
      - studies/<slug>/study.yaml  (v4 schema, conditions.baseline.composite,
                                    params: {n_steps: 5}, one variant)
    The composite id is intentionally un-registered (tests that use dry_run
    never reach composite resolution; tests that need resolution must mock it).
    """
    import yaml as _yaml

    ws = tmp_path / "test_ws"
    slug = "demo-study"
    pkg = "pbg_demo"
    composite_id = f"{pkg}.composites.demo"

    # workspace.yaml
    (ws).mkdir(parents=True)
    (ws / "workspace.yaml").write_text(
        _yaml.safe_dump({"name": "demo", "package_path": pkg}),
        encoding="utf-8",
    )

    # studies/<slug>/study.yaml  (v4 shape with conditions block)
    study_dir = ws / "studies" / slug
    study_dir.mkdir(parents=True)
    (study_dir / "study.yaml").write_text(
        _yaml.safe_dump({
            "schema_version": 4,
            "name": slug,
            "question": "Does the demo composite run correctly?",
            "conditions": {
                "baseline": {
                    "composite": composite_id,
                    "params": {"n_steps": 5},
                },
                "variants": [
                    {
                        "name": "var-one",
                        "composite": composite_id,
                        "parameter_overrides": {"n_steps": 10},
                    }
                ],
            },
        }),
        encoding="utf-8",
    )

    return ws, slug


@pytest.fixture
def fixture_study_with_recorded_run(fixture_study_ws):
    """Return (ws_path, study_slug, run_id) with a recorded run in runs.db.

    Builds on fixture_study_ws and seeds the study's runs.db with one
    completed run via composite_runs helpers so find_run / list_study_runs
    can locate it without spinning up a real simulation.
    """
    import time
    from vivarium_workbench.lib import composite_runs as cr

    ws, slug = fixture_study_ws
    study_dir = ws / "studies" / slug
    db_file = str(study_dir / "runs.db")

    spec_id = "pbg_demo.composites.demo"
    run_id = cr.generate_run_id(spec_id, {"seed": 42})
    conn = cr.connect(db_file)
    try:
        cr.save_metadata(
            conn,
            spec_id=spec_id,
            run_id=run_id,
            params={"seed": 42},
            label="baseline",
            started_at=time.time(),
            n_steps=5,
        )
        cr.complete_metadata(conn, run_id=run_id, n_steps=5, status="complete")
    finally:
        conn.close()

    return ws, slug, run_id


# ---------------------------------------------------------------------------
# pbg-superpowers generator registry
# ---------------------------------------------------------------------------
# `process_bigraph.composite_generator._REGISTRY` used to be a plain dict. As of
# pbg-superpowers #168 ("shim composite front-ends onto process-bigraph
# CompositeSpec") it is a *view* over process-bigraph's global registry:
#
#   * assignment CONVERTS the value into a CompositeSpec, reading .name,
#     .description, .parameters, … — so a bare `object()` or a partial
#     SimpleNamespace no longer works as a dummy entry; and
#   * there is no `__delitem__`, so `monkeypatch.setitem(cg._REGISTRY, ...)`
#     raises AttributeError during teardown.
#
# Registration is also process-global now, so a test that registers a fake
# generator leaks it into every later test unless the backing registry is
# restored. `register_generator` handles the conversion; the autouse fixture
# below handles the restore.

def register_generator(spec_id, entry=None, **fields):
    """Register a generator under ``spec_id``, filling in required fields.

    Accepts a partial stand-in (anything with some of the GeneratorEntry
    attributes, including a bare ``object()``) so existing tests can keep
    expressing "just put *something* in the registry" without knowing the
    current CompositeSpec shape.
    """
    from process_bigraph.composite_generator import GeneratorEntry, _REGISTRY

    # CompositeSpec requires exactly one of `state` or `builder`, so `func`
    # must be callable even for a pure placeholder entry. Tests that care about
    # what building produces stub `build_generator` anyway.
    base = dict(id=spec_id, name=spec_id, description="", parameters={},
                func=lambda **kwargs: {}, module="", default_n_steps=None,
                visualizations=[], emitters=[], core_extensions=[])
    if entry is not None:
        for key in list(base):
            value = getattr(entry, key, None)
            if value is not None:
                base[key] = value
    base.update(fields)
    base["id"] = spec_id
    if not base.get("name"):
        base["name"] = spec_id          # CompositeSpec rejects an empty name
    _REGISTRY[spec_id] = GeneratorEntry(**base)
    return spec_id


@pytest.fixture(autouse=True)
def _restore_composite_spec_registry():
    """Snapshot/restore process-bigraph's global composite-spec registry.

    Autouse because registration is process-global: without this a single test
    that registers a fake generator changes what every subsequent test sees,
    and the resulting failures are order-dependent and miserable to trace.

    Restores only when the registry actually changed, so the common case costs
    one dict copy and a comparison.
    """
    try:
        from process_bigraph import composite_spec as cs
    except ImportError:
        yield
        return
    before = dict(cs.all_specs())
    yield
    after = cs.all_specs()
    if (after.keys() != before.keys()
            or any(after.get(k) is not v for k, v in before.items())):
        cs.clear_registry()
        for spec in before.values():
            cs.register(spec)


#: Every process-level cache keyed by a backend URL, as ``(module, attribute)``. The backend tests start stub servers
#: on ephemeral ports and several name the same fixed dead URL, so anything one test learns about a URL (its circuit
#: breaker, its profile, its identity, a failure remembered for a few seconds) is otherwise still there for the next
#: test that names it. A module not yet imported has nothing to forget; an attribute the module does not have (code
#: that predates or postdates it) is skipped.
BACKEND_CACHES = (
    # The circuit breakers live in backend_config (step P1a); remote_link re-exports the same registry.
    ("vivarium_workbench.lib.backend_config", "_links"),
    ("vivarium_workbench_sms.remote_link", "_links"),
    ("vivarium_workbench.lib.server_capabilities", "_PROFILE_CACHE"),
    ("vivarium_workbench.lib.backends.records", "_IDENTITY"),
    ("vivarium_workbench.lib.backends.records", "_FAILED"),
    ("vivarium_workbench.lib.backends.records", "_REFRESHED"),
    ("vivarium_workbench_sms.sms_api_client", "_ENV_IDS"),
    ("vivarium_workbench_sms.sms_api_client", "COMPOSE_API_BASES"),  # absent since compose-api identities moved
    ("vivarium_workbench.lib.remote_run_views", "_FACET_MEMO"),
    ("vivarium_workbench_sms.remote_analysis_figures", "_caps_cache"),
    ("vivarium_workbench_sms.remote_simulations", "_REMOTE_CACHE"),
    ("vivarium_workbench_sms.remote_simulations", "_REMOTE_META"),
)


def forget_backend_caches() -> None:
    import sys

    for name, attr in BACKEND_CACHES:
        module = sys.modules.get(name)
        cache = getattr(module, attr, None)
        if cache is None:
            continue
        lock = getattr(module, "_links_lock", None) if attr == "_links" else None
        if lock is not None:
            with lock:
                cache.clear()
        else:
            cache.clear()
    # The provider registry itself is process-global state that BACKEND_CACHES does
    # not cover: _registry() caches resolved backends in _BY_KIND, and
    # backends.__getattr__ caches each kind's backend in the module globals,
    # falling back to the inert _SENTINELS when a kind is not registered. So a test
    # that runs with providers off (or a config lacking a kind) leaves an _Inert
    # backend cached; a later test then resolves it instead of the real one
    # (AttributeError: _Inert has no attribute 'status_many' — the run_jobs/SMS
    # tests). This leak is order/shard dependent: it only bites when the leaker and
    # a run_jobs/SMS test land in the same xdist shard. reset_registry() forgets
    # _BY_KIND and those attr-globals; it keeps provider-built backends (module
    # singletons), so it only forces re-resolution.
    backends_mod = sys.modules.get("vivarium_workbench.lib.backends")
    if backends_mod is not None:
        backends_mod.reset_registry()


def forget_the_github_session() -> None:
    """``github_auth.current_session()`` caches the first session it finds for the life of the process -- and on a
    developer's machine that is their real ``gh auth`` login, found by any test that merely sends a request
    (``caller_identity()`` reads it for the identity header). A later test that hides ``gh`` and the keyring to
    assert "not authenticated" would still see the cached login. CI has no ``gh`` login, so this only failed
    locally."""
    import sys

    auth = sys.modules.get("vivarium_workbench.lib.github_auth")
    if auth is None:
        return
    auth._set_cached_session(None)
    with auth._STATE_LOCK:
        auth._PENDING_FLOWS.clear()


@pytest.fixture(autouse=True)
def _forget_what_the_process_learned_about_backends():
    """What the process learns about a backend URL, or about who is signed in, must not outlive the test that
    learned it: see :data:`BACKEND_CACHES` and :func:`forget_the_github_session`."""
    forget_backend_caches()
    forget_the_github_session()
    yield
    forget_backend_caches()
    forget_the_github_session()


@pytest.fixture(autouse=True)
def _chat_is_on_by_default_in_tests():
    """The chat is off until ``serve`` declares the server private (fail closed); most chat tests drive the app
    directly, as a private server, so they start with it on. tests/test_ai_h2_killswitch.py covers the defaults."""
    try:
        from vivarium_workbench.lib import ai_auth
    except Exception:          # the [chat] extra / package is optional for unrelated tests
        yield
        return
    ai_auth.configure_default(True)
    yield
    ai_auth.configure_default(False)
