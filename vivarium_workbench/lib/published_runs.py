"""Making a published study's runs public (docs/published-study.md, "Runs and who can see them").

A published study names its runs by one tag, ``publish.yaml`` ``runs.collection_tag``; the runs themselves are
compose-api's, and each is private to the account that sent it. This module finds the signed-in caller's runs under that
tag and makes the private ones public through compose-api's own ``PATCH /simulations/{id}``. It adds no rule: who may
change a run, and that a comparison's runs change together, are compose-api's.

Only the caller's own runs are listed (``mine``): a tag is not unique across accounts. The PATCH is not limited the same
way: it changes every run of a comparison the run is in, and for an admin caller those may be other people's.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from compose_api_client.models import Visibility

if TYPE_CHECKING:
    from compose_api_client.ext import ComposeSession

#: compose-api's largest page (``GET /simulations``, ``limit`` 1 to 1000).
PAGE = 1000
#: A line of progress after this many runs asked about, so a long loop is not silent.
PROGRESS_EVERY = 50


@dataclass
class Made:
    """What :func:`make_public` did. ``changed``: every run compose-api reported public after a request, in order; it
    includes the other runs of a comparison, whether or not they already were. ``refused``: a run compose-api will not
    change (not the caller's, not found, or compared with runs the caller may not change) and its words."""

    changed: list[int] = field(default_factory=list)
    refused: dict[int, str] = field(default_factory=dict)


class MakePublicError(Exception):
    """:func:`make_public` stopped at ``run_id``: ``cause`` is the error (or the interrupt), ``made`` what was done."""

    def __init__(self, run_id: int, cause: BaseException, made: Made) -> None:
        super().__init__(f"run {run_id}: {cause}")
        self.run_id = run_id
        self.cause = cause
        self.made = made


@dataclass(frozen=True)
class StudyRuns:
    """The caller's runs under one study's collection tag. ``declared`` is the count the study's ``publish.yaml`` says
    it reports, or None when it gives none."""

    slug: str
    tag: str
    declared: int | None
    total: int
    private: tuple[int, ...]

    @property
    def public(self) -> int:
        return self.total - len(self.private)


def find_runs(session: ComposeSession, slug: str, runs: Mapping[str, object]) -> StudyRuns:
    """The caller's runs under ``runs["collection_tag"]``, every page of them. ``session`` must carry a credential:
    compose-api answers ``mine`` without one with a 401. A run whose visibility the listing leaves out is an error, not
    a public run (nothing is done on a guess)."""
    tag = runs.get("collection_tag")
    if not isinstance(tag, str) or not tag:
        raise ValueError(f"study {slug!r} gives no runs.collection_tag")
    declared = runs.get("count")
    private: list[int] = []
    total = 0
    offset = 0
    while True:
        page = session.simulations(tags=[tag], mine=True, limit=PAGE, offset=offset)
        total += len(page.simulations)
        for s in page.simulations:
            if not isinstance(s.visibility, Visibility):
                raise RuntimeError(f"compose-api's listing gives no visibility for run {s.simulation_id}")
            if s.visibility is Visibility.PRIVATE:
                private.append(s.simulation_id)
        following = page.next_offset
        if not isinstance(following, int):
            break
        if following <= offset:  # a service that does not advance would loop for ever
            raise RuntimeError(f"compose-api's listing of tag {tag!r} did not advance past offset {offset}")
        offset = following
    return StudyRuns(slug, tag, declared if isinstance(declared, int) else None, total, tuple(private))


def _is_refusal(e: Exception) -> bool:
    """compose-api answered about this run alone: not the caller's (403), not found (404), or compared with runs the
    caller may not change (409). The next run may still work; any other failure (not signed in, unreachable, a server
    error) would fail every one of them."""
    from compose_api_client.ext import ApiError, ForbiddenError, NotFoundError

    return isinstance(e, (ForbiddenError, NotFoundError)) or (isinstance(e, ApiError) and e.status_code == 409)


def make_public(
    session: ComposeSession, run_ids: Sequence[int], progress: Callable[[int, int], None] | None = None
) -> Made:
    """Ask compose-api to make each run public. A run an earlier request already changed (it shares a comparison) is not
    sent again; a run compose-api refuses for itself (:func:`_is_refusal`) is recorded and the next one is tried. Any
    other failure, or an interrupt, stops with :class:`MakePublicError`: what changed stays changed, and sending the
    same runs again continues (runs already public are not in the list)."""
    made = Made()
    done: set[int] = set()
    for n, run_id in enumerate(run_ids, 1):
        if run_id not in done:
            try:
                out = session.change_simulation_visibility(run_id, "public")
            except Exception as e:
                if not _is_refusal(e):
                    raise MakePublicError(run_id, e, made) from e
                made.refused[run_id] = str(getattr(e, "detail", None) or e)
            except KeyboardInterrupt as e:
                raise MakePublicError(run_id, e, made) from e
            else:
                made.changed += [i for i in out.simulation_ids if i not in done]
                done.update(out.simulation_ids)
        if progress and n % PROGRESS_EVERY == 0 and n < len(run_ids):
            progress(n, len(run_ids))
    return made


def _explain(e: BaseException) -> str:
    """The workbench's own words for a failure: which credential applies and how to sign in (``remote_run_compose``,
    the words the Runs table's **Make public** uses), or which setting names the backend."""
    from compose_api_client.ext import CliError

    from vivarium_workbench.lib.backend_config import BACKEND_BASE_ENV
    from vivarium_workbench.lib.remote_run_compose import ComposeDispatchError, _backend_error

    if isinstance(e, KeyboardInterrupt):
        return "interrupted"
    if isinstance(e, ComposeDispatchError):
        if e.body.get("reason") == "no-backend":
            return f"no compose-api backend is named: set {BACKEND_BASE_ENV} to its URL"
        return str(e.body.get("error", e))
    if isinstance(e, CliError):
        return str(_backend_error(e)[0]["error"])
    return str(e)


def terminal_confirm() -> Callable[[str], bool] | None:
    """The question asked on this terminal (on stderr, so a redirected build log does not swallow it), or None when
    stdin is not a terminal and nothing could answer. Only ``y`` or ``yes`` agrees; anything else, an empty line and
    the end of input are no."""
    if not sys.stdin.isatty():
        return None

    def ask(question: str) -> bool:
        print(question, end="", file=sys.stderr, flush=True)
        return sys.stdin.readline().strip().lower() in ("y", "yes")

    return ask


def _stderr(text: str) -> None:
    print(text, file=sys.stderr)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def publish_runs(
    bundle: Path,
    *,
    yes: bool,
    confirm: Callable[[str], bool] | None,
    say: Callable[[str], None] = _stderr,
    session_factory: Callable[[], ComposeSession] | None = None,
) -> int:
    """``vivarium-workbench-publish --make-runs-public``: after a bundle is built, make public the signed-in caller's
    private runs under each study's ``runs.collection_tag`` (read from the bundle's own ``snapshot.json``, so it is what
    a reader is shown). Asks first (``confirm``); ``yes`` skips the question, and without either nothing is changed.
    ``yes`` also goes no further when a tag finds a different number of runs than its study declares.

    Returns the exit status: 0 done, declined, or nothing to do; 1 stopped or refused (nothing found, an unreadable
    bundle, a failed call, a run compose-api refuses, ``yes`` over a count that differs); 2 not asked (no terminal, no
    ``yes``), checked before anything is listed."""
    from compose_api_client.ext import CliError
    from jsonschema import Draft202012Validator, SchemaError, ValidationError

    from vivarium_workbench.lib.published_study import SNAPSHOT_FILE, SNAPSHOT_JSON_SCHEMA
    from vivarium_workbench.lib.remote_run_compose import ComposeDispatchError, _session

    try:
        snapshot = json.loads((bundle / SNAPSHOT_FILE).read_text(encoding="utf-8"))
        Draft202012Validator(SNAPSHOT_JSON_SCHEMA).validate(snapshot)
    except (OSError, ValueError, ValidationError, SchemaError) as e:
        say(f"cannot read {SNAPSHOT_FILE} in {bundle}: {getattr(e, 'message', e)}")
        return 1
    declared = [(s["slug"], s["runs"]) for s in snapshot["studies"] if (s.get("runs") or {}).get("collection_tag")]
    for s in snapshot["studies"]:
        if s.get("runs") and not (s["runs"].get("collection_tag")):
            say(f"{s['slug']}: skipped, its runs give no collection_tag to find them by")
    if not declared:
        say("no study in this bundle declares runs.collection_tag (publish.yaml): nothing to make public")
        return 0
    if not yes and confirm is None:
        say("--make-runs-public asks first and there is no terminal to ask in: nothing was changed. "
            "Pass --yes to make the runs public without asking.")
        return 2
    made = Made()
    todo: list[int] = []
    try:
        with (session_factory or _session)() as session:
            found = [find_runs(session, slug, runs) for slug, runs in declared]
            for f in found:
                said = f"{f.slug}: {f.total} of your runs carry the tag {f.tag}"
                said += f" (publish.yaml says {f.declared})" if f.declared is not None else ""
                say(f"{said}; {len(f.private)} private, {f.public} public")
                if f.declared is not None and f.declared != f.total:
                    say(f"  the tag finds {f.total} runs, not the {f.declared} the study says: "
                        "check it before agreeing")
            if not any(f.total for f in found):
                say("no run of yours carries these tags: signed in as the account that sent them? Nothing was changed.")
                return 1
            if yes and any(f.declared is not None and f.declared != f.total for f in found):
                say("--yes does not go on when a tag finds a different number of runs than its study says: "
                    "look at them (run without --yes) first. Nothing was changed.")
                return 1
            todo = list(dict.fromkeys(i for f in found for i in f.private))
            if not todo:
                say("every one of them is already public: nothing to change")
                return 0
            question = (f"Make {_plural(len(todo), 'run', 'runs')} public? The other runs of any comparison they "
                        "are in become public too. Anyone can then read them without signing in (a run in a private "
                        "repository's environment: anyone allowed that environment), and what they have read stays "
                        "read. [y/N] ")
            if not yes and not (confirm and confirm(question)):
                say("not changed")
                return 0
            made = make_public(session, todo, lambda n, total: say(f"  {n} of {total} asked"))
    except MakePublicError as e:
        say(f"stopped at run {e.run_id}: {_explain(e.cause)}")
        say(f"  {_plural(len(e.made.changed), 'run is', 'runs are')} public now, "
            f"{_plural(len(e.made.refused), 'run was', 'runs were')} refused; run this again to continue "
            "(runs already public are left alone)")
        return 1
    except (CliError, ComposeDispatchError, RuntimeError, ValueError) as e:
        say(_explain(e))
        return 1
    wanted = set(todo)
    now_public = set(made.changed)
    others = [i for i in made.changed if i not in wanted]
    say(f"{len(wanted & now_public)} of the {_plural(len(todo), 'run', 'runs')} asked about are public now"
        + (f"; {_plural(len(others), 'other run', 'other runs')} of their comparisons "
           f"{'is' if len(others) == 1 else 'are'} public too" if others else ""))
    for run_id, why in made.refused.items():
        say(f"  run {run_id} was refused: {why}")
    return 1 if made.refused else 0
