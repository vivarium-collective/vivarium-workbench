# Published study: what a published bundle says about itself

`vivarium-workbench-publish` writes a read-only static bundle of one workspace commit (README, "Public read-only";
`publish.py`). That bundle is the unit a host serves. This page defines the one file that says **which commit it is** and
**which few runs a reader may re-run**: `snapshot.json`, built from an optional `publish.yaml` beside each `study.yaml`.
It is the `snapshot.json` that the [read-only dashboard design](superpowers/specs/2026-06-10-read-only-online-dashboard-design.md)
names ("snapshot identity = `(repo, ref)`"), now defined.

**Status.** Implemented: `snapshot.json` and `publish.yaml` (`vivarium_workbench/lib/published_study.py`, called from
`publish.py`, tests in `tests/test_published_study.py`), and `--make-runs-public`
(`lib/published_runs.py`, tests in `tests/test_published_runs.py`; below), and the Re-run link on a published study page
(`static/rerun-link.js`, tests in `tests/js/test_rerun_link.js`; below). Not built: the host that serves bundles, the upload
of a bundle to one, and a standalone JSON Schema file (the schemas are
`SIDECAR_JSON_SCHEMA` and `SNAPSHOT_JSON_SCHEMA` in `published_study.py`; a non-Python host can read them there). The
format is written first so those can be built against it.

## What a published study is

- **A snapshot.** The bundle for one workspace commit. Its identity is that commit (`source.commit`); a host keeps one
  snapshot per commit and may point a "latest" link at the newest. "Latest" is the host's, not the bundle's: the bundle
  never changes after it is built. **A bundle built outside git has no commit and so no identity**: a host must not key
  it, and publish refuses to give it re-run units.
- **Described by `snapshot.json`**, written next to `config.json` at the bundle root.
- **Not an object in compose-api.** The workbench owns the study and its grouping of runs. compose-api runs documents and
  knows nothing of studies; a study's runs are found there by tag (below). The compose-api plan's own "studies" step
  (`docs/plan-favorites-and-studies.md`, step 3) was not built and is not needed for this.

## `snapshot.json`

| Field | Meaning | Where it comes from |
|---|---|---|
| `schema` | `viva-published-study/1` | constant |
| `source` | `repo_slug`, `repo_url`, `commit`, `commit_url`, `branch`, `lockfile`, `generated_at`; empty values left out; no other key is accepted | `publish._snapshot_provenance`, the same facts the Source panel shows |
| `studies[].slug`, `title` | the study's name; title falls back to the slug | `study.yaml` |
| `studies[].investigation`, `confidence`, `claim` | present when the study has them | `WorkspacePaths.study_owner`, `study.yaml` |
| `studies[].runs` | the runs the study reports, in the backend | `publish.yaml` `runs` |
| `studies[].rerun[]` | the few runs a reader may re-run | `publish.yaml` `rerun`, with `document` rewritten to its path in the bundle and `sha256` added |

`document` is a bundle-relative path (`studies/<slug>/rerun/<id>.pbg|omex`), not a URL; slugs are plain names. A study with
no `publish.yaml` is still listed, with no `runs` or `rerun`. `plan_snapshot` validates what it builds against
`SNAPSHOT_JSON_SCHEMA` before anything is written, so a `snapshot.json` that is written is one that validates.

## `publish.yaml`

Optional, one per study, next to `study.yaml`. It is read only by publish; nothing else in the workbench opens it, and the
study format is not changed. (If a sidecar ever proves wrong, the same fields could move into a block inside
`study.yaml`; that was kept as the fallback.) Schema: `SIDECAR_JSON_SCHEMA`.

Shape, with the NF-kB distance study's real values (its 378 runs were sent by the study's own `dispatch.py`); the document
file is one the author commits:

```yaml
schema_version: 1
runs:                                   # the runs the study reports, in the backend
  collection_tag: nfkb-s3-distance      # tag every one of those runs carries; the link between study and runs
  environment: {name: mash-bb433b1002, version: 3}
  count: 378
  note: one run per point and batch, tagged s3:<point>-batch<k>
rerun:                                  # at most 5: the few runs a reader may re-run
  - id: one-configuration               # lowercase letters, digits, - and _; unique in the study
    label: One configuration, NF-kB intact
    document: rerun/one-configuration.pbg   # .pbg or .omex, inside the study directory
    environment: {name: mash-bb433b1002, version: 3}
    interval_time: 86400.0
    tags: [nfkb-s3-distance-rerun]      # its own tag: a reader's re-run is not one of the study's reported runs
    cost: about 17 minutes; sending it needs the long-runs role
```

- **Why a few.** Re-running a whole study is not a check a reader can make: the NF-kB study is 378 runs of about 17
  minutes each, about 107 cluster-hours. The author picks the few that show the method; `rerun` holds at most 5.
- **Why a document, not a composite.** What a study ran is often built by its own script, not by `conditions.baseline`;
  the author commits the document that was sent. Publish copies it to `studies/<slug>/rerun/<id>.<suffix>` and records its
  `sha256`, so the page that sends it can check it is the bytes the snapshot names, and re-running needs neither the workbench nor
  the workspace.
- **Why the environment version.** The default version of an environment moves. A re-run names the version the run used
  so it is the same code. A version written as `3.0` is read as `3`.
- **`interval_time`** is compose-api's own name for the run length (the client library calls it `interval`). It must be a
  finite number, 0 or more. compose-api bounds it in its deployment settings, and a longer cap needs the long-run role;
  that is checked there, not here.
- **Tags and limits** mirror compose-api's (`compose_api/simulation/labels.py`: a tag starts with a letter or digit, at
  most 64 characters from `A-Za-z0-9 _.:/+-`, at most 20 per run; a `label`, which becomes the run's description, at most
  2000 characters) and, as every name here, may not contain a newline. They
  are copied, because the service is not a dependency here; change them together.
- **Suffixes** are `.pbg` and `.omex`, the two forms the workbench's own dispatch uploads (compose-api also takes `.sbml`).

### What publish refuses

An invalid sidecar **refuses the publish before the bundle is built**, naming the file. A refusal writes nothing: a
directory that holds an earlier bundle keeps it exactly as it was. Refused:

- a file that is not UTF-8 or not YAML, a key given twice (PyYAML would keep the last and silently drop, say, every
  `rerun` unit), a top level that is not a mapping, or a `schema_version` other than 1;
- a file named any other way (`Publish.yaml`, `publish.yml`): macOS reads the first as `publish.yaml` and Linux CI does
  neither, so a near-miss is refused instead of ignored;
- anything the schema does not allow: an unknown key, a bad tag, a label over 2000 characters, a unit without `interval_time`, `environment` or an
  environment `version`, a negative number, an id that is not lowercase letters, digits, `-` and `_`, duplicate ids, more
  than 5 units, or an `interval_time` that is not finite;
- a document that leaves the study directory, by its path or through a symbolic link (the bundle is for public
  hosting, and the suffix check sees only a link's name), that is not a file, that is empty, that is a `.pbg` which is not a
  JSON object, or an `.omex` which is not a zip archive (compose-api refuses an empty upload; the others would only fail
  for the reader);
- **re-run files that are not committed as they are.** The snapshot is keyed by its commit, so the sidecar and every
  document a reader may send must be that commit's: untracked, modified, staged-only and ignored files are refused, and so
  is a workspace with no commit.

Once the build starts, the earlier `snapshot.json` and the `studies/<slug>/rerun/` of the directory it writes into are
removed first, so a build that fails does not leave a snapshot beside a half-rewritten bundle, and a document the author
withdrew is not still served beside a snapshot that no longer lists it.

## Re-run links

A published study page lists each `rerun[]` unit of its study, under the Runs tab: the label, the cost, and a link, **Re-run
on compose-api**. The page sends nothing. The link opens compose-api's own run page (compose-api `docs/webapp.md`, "Re-run
links"), which fetches the staged document from this bundle, loads it only if its bytes hash to the unit's `sha256`, fills
in the settings, and leaves the reader to look at them and press Submit, as themselves:

```
<composeApiUrl>/ui/simulations/new?document=<the document's address in this bundle>&sha256=<its sha256>
    &environment=<name>&environment_version=<version>&interval_time=<seconds>&tags=<tag>&tags=<tag>&description=<label>
```

The names are those `POST /simulation/run` takes. The unit's `label` becomes the run's description; its `tags` are the run's,
so a reader's re-run is found under the unit's own tag, not the study's `runs.collection_tag`.

- **Which compose-api.** `composeApiUrl` is set when the bundle is published, from the named backend
  (`VIVARIUM_WORKBENCH_BACKEND_BASE_URL`, validated and trailing slash dropped), which publish takes to be a compose-api, as
  `--make-runs-public` does. A named backend that is not a URL stops the publish with an error. Only the form of the URL is checked, not its scheme or
  host: publish with the production address (https), never a local one, since it is written into the public pages. No publish
  workflow sets the variable for you. A study shell carries the
  address in `__DASH_CONFIG__`; the home page does not need it. A bundle published with re-run units and no named backend says
  so while building, and its pages show no link. The link needs a compose-api with Re-run links (release 0.7.122 or later).
- **Who owns the run.** A reader who is signed in to compose-api sends a private run they own (`visibility` is left out). A
  reader who is not signed in would make a **public run that nobody owns** (compose-api's rule for anonymous submissions);
  the link's note and compose-api's page both say to sign in first. compose-api's own checks apply as to any run: the
  registry must admit the document's classes, and a long run needs the long-run role.
- **What the bundle's host must allow.** The document is read by compose-api's page, in the reader's browser, from the
  bundle's host. The host must serve it over https at its final address (compose-api refuses a redirect), answer with
  `Access-Control-Allow-Origin` for other sites (GitHub Pages does), and be one compose-api lists in its
  `WEBAPP_DOCUMENT_ORIGINS` (production lists `https://vivarium-collective.github.io`). Otherwise compose-api's page says the
  document could not be fetched and offers its ordinary upload; the settings stay filled in.
- **A bundle served over http** (a local preview) shows the unit and the reason there is no link, since compose-api takes only
  an https document address.

## Runs and who can see them

The runs a study reports are compose-api runs, found by `runs.collection_tag`. A run belongs to the account that sent it
and is private unless that account made it public (`PATCH /simulations/{id}`; the Runs table's **Make public**). Publishing a
snapshot does **not** change that on its own: a reader can open the study's findings and figures, and can open its runs only
if they were made public.

**`vivarium-workbench-publish --make-runs-public`** offers to. After the bundle is built, it reads the bundle's own
`snapshot.json`, and for each study that gives a `runs.collection_tag` lists **your** runs under that tag (compose-api's
`GET /simulations?mine=true&tag=...`: a tag is not unique across accounts, so another account's runs under the same tag are
not listed) and shows, per study, how many it found, how many are private, and how many the study says it has. It then
asks once; **yes** makes the private ones public through `PATCH /simulations/{id}`. That call also makes public the other
runs of any comparison the run is in, so more runs than the question named can change: for you they are your own runs, for
an admin caller they may be other people's. The summary counts those apart.

What "public" means is compose-api's: anyone, signed in or not, can read the run, **except** a run in a private
repository's environment, which only callers allowed that environment can read, however it is marked. Reading cannot be
taken back; making a run private again is the compose-api CLI's (`compose-api simulations visibility <id> private`).

- It needs a named backend (`VIVARIUM_WORKBENCH_BACKEND_BASE_URL`) and a signed-in caller, the same as the Runs table (see
  [backend-compose-api.md](backend-compose-api.md#signing-in)); it says which when one is missing. A CI job with
  `COMPOSE_API_TOKEN` set counts as signed in.
- **`--yes`** skips the question and is the only way to use the flag without a terminal. `--yes` alone is a usage error.
  Without a terminal and without `--yes`, nothing is listed or changed (exit 2, once a study gives a tag). **`--yes` also
  stops, changing nothing, when a tag finds a different number of runs than its study says** (exit 1): that is a reason
  to look first. Asked on a terminal, the same difference is only a warning above the question.
- The question, the counts and the progress go to stderr, so a redirected build log (stdout) does not hide them.
- It runs only after a successful build: a refused publish (an invalid `publish.yaml`, a failed `--strict`) changes no run.
- **Nothing found is a failure** (exit 1): "no run of yours carries these tags", usually the wrong account or a typo in
  the tag. A study whose `runs` give no tag is skipped with a note.
- A run compose-api refuses for itself (not yours, not found, or compared with runs you may not change) is reported with
  its words and the rest still change; the exit is 1. A failure that would fail every run (not signed in, unreachable, a
  server error) or Ctrl-C stops there and says how many are public now; run it again to continue, because runs already public
  are left alone.
- **Exit status:** 0 done, declined, or nothing to do; 1 stopped or refused; 2 not asked.

## Live recent-runs panel (`--with-runner-db`)

A published bundle can show a live **"Recent runs"** panel on the workspace-home
(Investigations) view, fed by the **runner's** artifact database — the same `db` a
`vwb publish-runner` page writes to. As visitors queue runs on the runner page and a
connected Claude session drains the queue, the panel updates in place. It reuses the
runner's `requests/` schema verbatim (`templates/runner/db-schema.md`) and is
**read-only** — the dashboard never writes a request.

The feature is **additive and fail-soft**. It is off by default; with no database the
panel never appears and an ordinary `local-server` or plain `snapshot` bundle behaves
exactly as before.

Enable it at publish time:

```bash
vivarium-workbench-publish --workspace . --out /tmp/bundle --with-runner-db
```

This does two things:

1. Injects `recentRuns: { collection: "requests" }` into the home page's
   `window.__DASH_CONFIG__`, which turns on `static/recent-runs.js` (via
   `DataSource.onRecentRuns`).
2. Ships a bundle-root `capabilities.json` declaring the runner's `db` (the same
   rules the runner page ships, so the dashboard and the runner can share one `db`).

The panel reads the database through `claude.use("db")` — exactly how the runner page
gets its handle — and no-ops when that returns `null` (signed out, not granted, or not
an artifact).

### The one manual step

A static bundle **cannot turn its own database on**. The `db` capability is declared
*on the hosted artifact* at publish time — it is not something the HTML files can do by
themselves. So after you host the bundle as a claude.ai artifact, the artifact must
have the `db` capability declared (its rules are the shipped `capabilities.json`:
`requests` read=`view`/write=`interact`, `catalog` read=`view`/write=`owner`). In
Claude this is the `declare_capabilities` step; the bundle's `capabilities.json`
documents exactly what to declare. Until the artifact has the `db`, the panel simply
stays hidden — nothing breaks.

## What the workbench does not do

It does not serve a bundle, authenticate readers, store snapshots or keep a "latest" pointer. Those belong to a host. A
static bundle has no visibility of its own: public hosting (for example GitHub Pages) shows it to everyone; a private host
has to check each reader.

## See also

[README, Public read-only](../README.md#public-read-only--published-snapshot) · [studies-and-investigations.md](studies-and-investigations.md)
· [backend-compose-api.md](backend-compose-api.md) · `publish.py` · `lib/published_study.py`
· `lib/publish_runner.py` + `templates/runner/db-schema.md` (the runner page + its `requests/` schema)
