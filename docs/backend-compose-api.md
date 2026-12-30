# Backend contract: compose-api (what the workbench sends, and to whom)

Goal: `vivarium-workbench serve --backend-base-url https://compose.cam.uchc.edu/` runs a workspace's studies on
[compose-api](https://github.com/biosimulations/compose-api), in the environment compose-api has registered for the
workspace. The UI and VivaChat stay local; only dispatch, status, results, traces and cancel cross the wire.
viva-api is not retired: the Stanford workbenches still run on it, and its removal waits on Jim
([compose-api #345](https://github.com/biosimulations/compose-api/pull/345#issuecomment-6802333949), 2026-11-11). The
viva-api routes ([backend-viva-v1.md](backend-viva-v1.md)) stay in place and are reached only when the named backend
advertises `/viva/v1`.

## Provenance (read, not recalled)

| Claim | Source |
|---|---|
| Routes, parameters, schemas | compose-api 0.7.133's OpenAPI, the `openapi.json` shipped in the locked `compose-api-client` (PyPI `compose-api-client` 0.7.133); snapshot at `tests/_contracts/compose_api_openapi_0.7.133.json`, which a test keeps equal to the shipped one. It equals compose.cam.uchc.edu's live `/openapi.json` (0.7.133 on 2026-12-16) except that file uploads read `format: binary` instead of `contentMediaType`, compose-api's deliberate rewrite for its client generator (`compose_api/api/openapi_spec.py`) |
| Signing in as the CLI's user | compose-api-client 0.7.100, `compose_api_client.auth.signed_in_session` and `profiles.py` (biosimulations/compose-api#561) |
| Environments, registry entries, the pilot's interface manifest | `GET /registry/environments`, `/registry/entries`, `/registry/environments/viva-pde-particle/manifest` on compose.cam.uchc.edu 0.7.33, 2026-10-22 (`tests/_fixtures/compose_api/`; the live registry has since moved, see that README) |
| What a run's archive holds | a real export run by viva-pde-particle's real runner in its own image, and production simulation 4706 (`tests/_fixtures/compose_api/README.md`) |
| What a stopped run keeps | compose-api 0.7.108 (biosimulations/compose-api#581): the results file written every few minutes and on SIGTERM, listed as a `results` dataset; production simulation 12966, cancelled (`tests/_fixtures/compose_api/README.md`) |
| Address rules | compose-api `compose_api/registry/validation.py`: only `local:<module>.<Class>`; `local:!` and other protocols are always refused |
| Cancel | compose-api `DELETE /simulations/{simulation_id}` (`cancel-simulation`, biosimulations/compose-api#346) |
| The source route (Commit and build for an entry with no image of its own) | compose-api's builder versions, first in compose-api 0.7.130 (biosimulations/compose-api#622, `docs/plan-builder-versions.md`): `POST /registry/mash-ups/versions` admits a holder of the builder role and makes a version of an entry's single-entry mash-up at `{branch, commit}` on GitHub's runners, restricted to its maker and never the default; `POST /registry/mash-ups/versions/check` gives the same answers with nothing made. A private entry is built only where compose-api has a private builder repository for the entry's access role. compose-api 0.7.124 (anonymous GETs, 2026-12-04) serves a mash-up's versions and the registry but neither route; those reads are `tests/_fixtures/compose_build/production_*.json`. v2ecoli is a private entry and absent from anonymous reads |
| Building a commit | compose-api 0.7.110 (main 3552a84): `POST /registry/environments/{name}/versions` takes `{resolved_at, image, note}` (`extra="forbid"`), needs an environment administrator (`EnvironmentAdmin`, `api/routers/registry.py`), and never makes the version the default; a run names one with `environment_version=N` while it is `ready` or `building` (`environments/versions.py` RUNNABLE). GitHub's `POST …/actions/workflows/{id}/dispatches` with `return_run_details: true` answers the run it started (github/rest-api-description). viva-biogears' dispatched run 46528356607 pushed `sha-fe771848…`, labelled `org.opencontainers.image.revision` = that commit (`tests/_fixtures/compose_build/README.md`) |

## Detection

compose-api has no capabilities route. `server_capabilities.backend_profile` reads `GET /openapi.json` when the
backend has no `/viva/v1` composites surface. The dispatch is `compose-api` when every operation in
`COMPOSE_OPERATIONS` is there:
- `run-simulation`
- `get-simulation-status`
- `get-simulation-results-file`
- `list-environments`
- `get-environment-manifest`
- `list-registry-entries`

Operation ids are compose-api's stable public contract (pbest's client methods are named for them), so the check
is membership, never version. Startup prints `backend dispatch: compose-api (server v<version>)`. With no backend
named, nothing is probed and runs stay local.

## Signing in

compose-api answers most calls from anyone. Cancelling a run, and the first run of a new combination of registry
entries (compose-api builds its environment), need a signed-in caller, and the registry listings show a private
repository's entries and environments only to the holders of its role. Every call the workbench makes carries the
first credential that applies (`remote_run_compose._session`):

1. **`COMPOSE_API_TOKEN`**, when set and not blank: a bearer token sent to the named backend, as before. It comes
   first, as in compose-api's own CLI: a token given to this process (CI, a service account, a token for another
   deployment) is never overridden by a login stored on the machine, and while it is set the credential store is
   not read.
2. **The compose-api CLI's sign-in**, with the `compose-api-signin` extra
   (`pip install 'vivarium-workbench[compose-api-signin]'`; it adds compose-api-client's `[auth]` dependencies). Each
   person signs in as themselves, once, with `compose-api auth login` (the CLI is compose-api-client's `[cli]` extra,
   installed on its own, e.g. `uv tool install 'compose-api-client[cli]'`), and the workbench calls compose-api as that
   person: the client's `signed_in_session` reads the login from the OS credential store and renews it as the CLI
   does. The profile is the CLI's default (`production`) or the one `COMPOSE_API_CLI_PROFILE` names, and its login
   is sent only when that profile's `api_base_url` is the backend the workbench names (`--backend-base-url`). The
   workbench never picks a profile by URL: for another deployment, set `COMPOSE_API_CLI_PROFILE` to a profile for it
   (`compose-api config show` prints where profiles are configured) and sign in to that profile.
3. **None**: the call is anonymous, as before.

**Signing in from the page** (`lib/compose_signin.py`, `static/compose-signin.js`). With the extra, a person does not
need the CLI to sign in. Where the readiness check reports that runs would go to compose-api unsigned (its
`signed_in` is false; a workspace that names a prebuilt environment gets no such report) and a sign-in here would sign
them in, each composite card shows **Sign in** beside its **Runs: Cloud** badge. The badge itself stays Cloud, since
compose-api allows anonymous runs. The sign-in's instructions show in a panel in the page's corner (a click dismisses
it), and the badges are checked again once it ends. The GitHub panel's Account section also has a **compose-api** row. **Sign in** makes the login
`compose-api auth login` makes, on the same profile and in the same credential store, so the CLI and the workbench share
it and either can sign in or out. The client opens this computer's browser, or shows a code to enter on any device over
SSH or without a display. **Use a code instead** asks for the code directly, for a workbench on another machine. The
page shows the client's own instructions while it waits, up to five minutes. **Signed in · <profile>** signs out after
a confirm, for the CLI too. **Sign in again** makes a new login. The client keeps the current one if that sign-in is
cancelled or fails before Google returns a new login; once it does, the new login replaces the old. While a sign-in
waits, the status does not read the stored login: a renewal during the wait would make the client discard the new
sign-in. A renewal by the CLI or another program during the wait still does, and the page then says so.
- **Routes:** `POST /api/auth/compose-api/start` (`{method: auto | browser | device}`), `GET …/status`, and
  `POST …/logout`.
- **Tokens:** they go from Auth0 to the credential store inside the client and never through these routes.
- **Guards:** the POSTs are CSRF-guarded, not in the read-only allow-list, and excluded from the chat's tools.
- **When the row is hidden:** where a sign-in here would not sign the calls in. That means no backend named,
  `COMPOSE_API_TOKEN` set, or a CLI profile for another API.
- **Linux:** a Linux host needs a running Secret Service (GNOME Keyring or KWallet), as the CLI does. The client keeps
  no file fallback.
- **Known wart:** the client's browser callback page still says to return to the terminal.

Without the extra, only `COMPOSE_API_TOKEN` signs a call in, as before. Install the extra where the workbench runs;
the Composites tab's remote runs run on the workspace's interpreter (`env_resolver.resolve_run_interpreter`), so
install it there too when that is another environment.

**A signed-in run is private.** The workbench sends no `visibility`, so compose-api applies its default, as its CLI
does: an anonymous run is public, and a signed-in caller's run is private to them (and admins). Status, results and
trace of a private run answer only its owner: another person's workbench, or this one once it calls as someone else
or anonymously (a token for another identity, the login gone), gets a 404 for it, which ends the run panel's polling.
**Making a run public.** Its owner (or an admin) can, from the Runs table: a compose-api run's actions have
**🔓 Make public** (Share), which asks first and then calls `PATCH /simulations/{id}` through
`/api/remote-run-visibility`. The other runs of every comparison it is in become public with it, and the toast says
how many. Making it private again is the CLI's: `compose-api simulations visibility <id> private` (the route takes
`private` too). Someone who is not the owner gets a 403, and so does a run submitted without signing in: it has no owner and is
already public (the client keeps no detail on a 403, so the answer names both causes). An anonymous workbench gets a
401 that says how to sign in. A published study's runs are made public together by `vivarium-workbench-publish
--make-runs-public` ([published-study.md](published-study.md#runs-and-who-can-see-them)): the same call, per run, for
your own runs under the study's tag (and, as above, the other runs of their comparisons).

What the answers say:
- A call compose-api refuses for want of a signed-in caller is a **401** that says which credential applied and what
  to do: the token was rejected; sign in, or again, with `compose-api --profile <name> auth login` (no login stored,
  or it expired or was refused); the profile is for another API than the named backend (both are named); or, without
  the extra, install it.
- A sign-in this host cannot set up is a **409** (`sign-in-setup`) with the client's words, and nothing is sent. With
  the extra, any CLI configuration the client refuses does this for every backend, since the profile is loaded before
  it is matched: an unknown profile, an unknown `COMPOSE_API_CLI_*` variable, a config file others can write. For the
  backend of the CLI's profile, so does a credential store that cannot be read (a locked keychain is never taken for
  "signed out"), and a `COMPOSE_API_TOKEN` that is set but blank (the CLI's rule; without the extra, or for another
  API's profile, a blank token is ignored as before).
- Renewing a CLI login that is about to expire asks Auth0 first. When Auth0 cannot be reached, the answer is the
  `502 unreachable` of an unreachable compose-api, but its text is the client's, naming Auth0.
- The preflight's `signed_in` says whether the workbench's calls carry a credential.

## Which environment runs the workspace

The code is not shipped. `GET /registry/entries` and `GET /registry/environments` decide where the run goes:
1. `VIVARIUM_WORKBENCH_BACKEND_ENVIRONMENT=name:<environment>`, when set, names a prebuilt environment outright.
   The core reads this form itself (`remote_run_compose.resolve_environment`); viva-core's reading of the same
   variable (a bare name or `id:<env id>`) is the SMS plugin's since step P2 Builds B2 (docs/backend-viva-v1.md).
2. Otherwise the workspace's git `origin` is matched to a registry entry's `source` (an entry pinned by commit links
   `…/tree/<commit>`, which names the same repository). If that entry has a prebuilt environment
   (`kind: prebuilt`, in the entry's `bundles`), its name becomes the run's `environment=`, so its default version runs,
   unless a version was built from HEAD's commit ([Building a commit](#building-a-commit)): the run then names it too
   (`environment_version=N`), and the document is checked against that version's own classes.
3. If the entry has none, compose-api has a mash-up of exactly that entry, and HEAD is not the commit the registry
   pins, the run names that mash-up and a ready version of it (its classes read back) that records HEAD's commit as the
   entry's (`spec.entries[].install.commit`): the default version when it does, else the newest. The document is then
   checked against that version's classes and the entry's module roots (a root or anything under it, as compose-api
   checks); a document that does not pass (another entry's classes, say) goes as in step 4. A launch from a composite
   card sends the version its launch check found, while that version is still ready, read back and records HEAD's
   commit (otherwise 409 `version-changed`: launch again). The readiness check then answers `reason: environment`, not
   `inferred`. With no such version, the run goes as in step 4.
4. Otherwise the run names **no environment**, and compose-api infers one from the classes the document
   names: a ready environment that covers them, or else a `mash-up` it builds from the registry entries for a
   signed-in caller and caches by its entry set (`docs/plan-environment-composition.md` in compose-api, D7.1 to D7.7).
   `GET /registry/entries` does not say whether an entry can be composed, so compose-api decides and its refusal is
   shown as it gives it: a **409** (`refused`) carrying its message and each violation, whether it answered 400 or 422
   (a document it will not take) or 409 (a lock pixi cannot solve, or an environment already failed for this set of
   entries). A **429** (it builds at most two new environments at a time) reads as `rate limited`. The first run of a new combination needs
   a signed-in caller ([Signing in](#signing-in); an anonymous one is a **401** that says so). If it combines nothing
   (one entry, with the engines that entry requires), the run waits for the build and later runs reuse it. If it
   combines two or more separate entries, compose-api refuses it with a **409** (`refused`, with compose-api's message)
   until an environment administrator approves the new environment by making it the default; the image is built
   meanwhile, and you launch the run again once it is approved. The preflight answers `reason: inferred`, with the entry, its level, and whether the
   workbench's calls are signed in (`signed_in`).
5. No registry entry has the repository: the same as 4, with no entry. compose-api admits a document by its classes,
   each under its own registry entry, not by the repository it came from. So a workspace that composes other entries'
   classes, as viva-multiscale-nfkb composes viva-tellurium's, viva-maboss's, viva-pde-particle's and
   viva-basic-processes', needs no entry of its own. Each class runs its own entry's pinned code, not the checkout.
   compose-api refuses a class no entry provides, in its own words, except when it sends the run to a prebuilt image
   that covers the document's other classes: it does not look up a prebuilt image's own classes, so such a class
   fails there at import instead. The preflight answers `reason: inferred` with `registry_entry: null`. A workspace
   whose own classes should run on compose-api still needs an entry, added by a compose-api pull request (below). A
   workspace with no git `origin` is run the same way.

The run uses the environment, not the checkout: the prebuilt image, or the environment built from the pinned commits
of the registry entries its classes belong to. When the entry pins a `commit` and HEAD is another commit, the submit answers with a `warning`. A landed run records the environment version it ran in (`compose.environment_version`, such
as `viva-pde-particle@2`, read from the run's own record) and that version's image digest as `code_version.image`.
A run from before versions has no version, and its image is resolved from the simulator name.
A study run keeps that record in its params. A Composites-tab run's params are the composite's inputs, which a re-run
sends back, so it keeps the same record in its manifest (`compose.*`, and `code_version.image`).

## The document

`remote_run_compose.export_document`:
- Exports the composite with `address_form="registry"`, so every class is `local:<module>.<qualname>`
  (`pbg_export.ADDRESS_FORMS`).
- Adds one RAM emitter, `user_emitter`, recording what a local run of the study records
  (`study_runs.study_emit_paths`: the study's observables, else the composite's declared emitters).
- With nothing to record, it requires the composite's own single emitter, and is otherwise a 422, except in the case
  below.
- A run that names no environment (compose-api infers it from every class the document names), or the entry's own
  mash-up (the version a commit was built as, or the unnamed run it goes back to when that version cannot run the
  document), is sent without the composite's own top-level emitters that nothing reads: the ones outside
  `process_bigraph`, when the study's `user_emitter` is in the document. Landing takes `user_emitter` by name and leaves
  the others alone, so the record is the same, and a composite's default sink (`viva_emitters.parquet_emitter.
  ParquetEmitter`, or vivarium-tyssue's `DataFrameParquetEmitter`, which write to the author's own directory and are in
  no environment compose-api can make) no longer makes the run refused. A prebuilt environment is checked against its
  manifest as before and keeps the composite's own emitters.
- For such a run whose study declares no observables, `user_emitter` records what the dropped emitters were wired to
  read (`own_sink_paths`: the store paths of their `inputs`, as a study's observables would name them), so what those
  emitters read is still recorded, whoever declared them. A wire that cannot be named so (the whole state, a path above
  the root, a wildcard, a list index, a key holding `/`) keeps the composite's emitters as declared, and compose-api
  answers for them. The document is exported once to read those paths (its addresses are
  the classes' own; the export rewrites the composite's link names only after its hook has run) and again with the
  emitter at them. A composite whose only emitters are the engine's keeps them, with no second record. Only top-level
  emitters are replaced: one nested in a store is sent as declared, and compose-api refuses a class it cannot make.

Numpy values export as the lists bigraph-schema realizes them from. Anything JSON cannot represent is refused
rather than written as its `str`. Only the registry form is this strict. The import form (viva-api, SMS) writes
`str` as it always has.

**Preflight against the live manifest.** Each address, in string or `{protocol, data}` form (read as compose-api's
`registry/validation.py` reads them), is checked before anything is sent: for a prebuilt image, compose-api itself
does not look classes up.
- A class under the environment's module roots must be in `GET /registry/environments/{name}/manifest`.
- An engine class (`process_bigraph.*`) is resolved by every process-bigraph core.
- Anything else is a **409** listing each address.
- An environment with no interface manifest is a **409** (`no-manifest`).
- An inferred environment may not exist yet, so there is no manifest to read: only the address form (`local:` and no
  `!`) is checked here, and compose-api's own check of the classes is shown if it refuses.

**Steps.** How long a run may be is compose-api's to say, per caller: up to its `max_interval_time` (1,000 on the
production deployment) for anyone, and up to `max_long_run_interval_time` (86,400 there) for holders of its
`long_run_role` (`long-runs` there). The workbench refuses only a step count that is not a positive number (a
**400**, `bad-steps`) and sends any other as asked. compose-api's own refusal reaches the person in its words: to
someone without the role it names the limit and the role ("compose-api refused the run: Invalid interval time, it has
to be between 0 and 1000; up to 86400 with the long-runs role"), to someone with it only the longer limit. On a
composite card the refusal comes once the detached run has sent the request, as that run's error. The card waits for
a run for 2 h plus 2 s per step (`remote_run_compose.wait_timeout`), longer than compose-api's own job limit for that
run (30 min per 1,000 steps on production), so a long run is not marked failed while compose-api still runs it. While
it polls a run's status (the client's own wait, in the open, poll by poll), and while it downloads the results, a
credential store that refuses (the client's `StorageError`: a session another process holds past the client's 30 s, or
a locked keychain) is retried with backoff. A poll that succeeds ends a streak of refusals; a streak ends the run once it
has lasted 10 minutes from its first refusal (`remote_run_compose.STORE_RETRY_SECONDS`) or reaches the run's deadline.
The run then fails with the store's reason and names the run on compose-api, which may finish it all the same. Every
`StorageError` is treated so, by class, not by its text: one that can never clear (a damaged stored record, say) fails
the run only after that bound. A card run that failed this way cannot be landed again
from the workbench (`/api/remote-run-land` lands into a study); its results are on compose-api under that run id.

**Run settings.** Some models read settings from environment variables when they are imported (v2ecoli's DnaA
switches: `V2ECOLI_DNAA_*`, `RIDA_*`, ...). A run carries them as the document's top-level `environment` mapping,
beside `state`. compose-api's runner sets them before the model is imported, for the name prefixes the environment's
registry entry declares (`run_environment`), and fails the run before it starts for any other name, or for a non-empty
mapping in an environment that declares none (`compose_api/environments/runner.py`, `apply_environment`, compose-api
0.7.116).
- **Where they come from:** the composite card's run bar, under **settings**, one `NAME=value` per line, as an env
  file reads them: `export ` and `#` comment lines are fine, an unquoted value ends at ` #`, and a quoted value is
  the text between its quotes. Values are taken literally: nothing is expanded (`$HOME`, backticks) or split at `;`.
  Settings are remembered per composite id in this browser, as plain text (in `localStorage`, shared by every
  workspace served from this address): put no secret in them, since they also ride in the run's document and its
  record.
  - Saved settings are always shown and always sent by the run bar, so a run started from it goes with the settings
    or is refused saying why, never quietly without them.
  - An empty field is offered only when the readiness check says the workspace's runs go to compose-api
    (`dispatch: "compose-api"`).
  - A line that does not read stops the run and names the line; the previous run's results stay on screen.
  - Only the run bar sends them. `SetupRunPanel` (the full-window Setup & Run panel) carries the same code: it sends
    the saved settings and has no field of its own. No loom page mounts it today, so nobody reaches it. Every other
    launcher posts to `/api/composite-test-run` without them: study runs (the study page's Configure & Run,
    `static/configure-run.js`), the walkthrough card's Run and Test run (`static/walkthrough.js`, `_runComposite` and
    `_ceTestRun`), and the composite card's Load initial state (`static/composite-card.js`, `_fetchInitialState`,
    one step). A compose-api run started from any of them goes without the saved settings.
- **A study arm's settings:** an arm of a study declares them in `study.yaml` as `run_settings` (not `environment`,
  which a v4 condition already uses for its dual-engine `{repo, ref}` pin): `conditions.baseline.run_settings` and
  `conditions.variants[].run_settings` (v4), or `baseline[].run_settings` and `variants[].run_settings` (v3). A
  variant on a baseline entry inherits that entry's settings under its own, as it inherits its params
  (`lib/study_spec.arm_run_settings`, checked as above: **400** `invalid-environment` naming the arm). One declaration
  serves both targets, so an arm runs the same model wherever its runs go: a study run sent to compose-api (baseline,
  variant, investigation run-all) carries them as its document's `environment`; a local study run (a composite, an
  ensemble, or a canonical script) has them set in its own process. That local case is not the request case above:
  the values come from the workspace's own `study.yaml`, never from a request body, so no request can set a variable
  in this machine's process. A remote backend other than compose-api refuses an arm with settings (**409**
  `environment-unsupported`). A name that decides how a local process starts (`PATH`, `HOME`, `PYTHON*`, `LD_*`,
  `DYLD_*`, ...; `study_spec._PROCESS_NAMES`) is refused (**400**). A local study run's manifest (baseline,
  variant, ensemble) records them. **Reproduce** sends a baseline run's again; a variant run, which replays as a
  composite run, is refused (**409** `environment-unsupported`) rather than reproduced without them. A compose-api
  run's document carries them in compose-api's own record of the run.
- **Where study runs go:** the study page shows the composite card's run-target chip (the same control), and every
  study launch (`/api/study-run-baseline`, `-variant`, `-canonical`, `/api/investigation-run-unblocked`) states the
  target it showed as `run_target` (`"local"` | `"deployment"`). The server resolves the target itself
  (`backends.resolve_run_target`), as for every run, and refuses a launch whose target is not the one stated (**409**
  `run-target-changed`), never running it elsewhere. A study whose default run is a canonical script (a local
  program) has its baseline composite sent to compose-api instead when its runs go there (`canonical_skipped` in the
  answer), or is refused when it has none (**409** `canonical-runs-local`); `/api/study-run-canonical` itself is
  refused there. A study run sent to compose-api (from the study page, `vwb run study`, or an investigation run-all)
  names the version built from HEAD's commit, resolved as the card's
  launch resolves it; where Commit and build makes versions of the workspace and HEAD has none ready (none yet, or
  one still building), it is refused (**409** `no-build-for-head`, naming the commit and Commit and build), never run
  as the registry's pinned commit or the environment's default (`remote_run_compose.unbuilt_head`). A checkout at the
  registry's pin, or a workspace Commit and build does not apply to, runs as before. `/api/remote-run-submit` itself
  is unchanged.
- **The request:** `POST /api/composite-test-run` takes `environment` (`{NAME: string | number | boolean}`).
  `lib/run_environment.checked` applies what the runner applies to each name and value, and refuses what it could not
  set: a name that is not an upper-case variable name, a value that is not a string, number or boolean (`null`, a
  list, a non-finite number), and a value an environment cannot hold (a NUL character, a lone surrogate). Each is a
  **400** (`invalid-environment`), whatever the value's type. An `environment` that is not a mapping at all is the
  request model's **422**, as any request field of the wrong shape is. Each value is given as the runner applies it
  (`true` is `"1"`, `false` is `"0"`). The API does not list an environment's prefixes, so those are compose-api's
  to enforce, and its refusal is the run's error.
- **Only compose-api runs take them.** Any other run with settings is a **409** (`environment-unsupported`) before
  anything is written: a local run would set them in this machine's own process, where nothing restricts which
  variables a request may set, and another backend would drop them. A named compose-api that cannot be reached gets
  its own refusal (502, wb#1630) first, as a run without settings does.
- **On the way:** the launch's `Detached.build_ref["compose"]["settings"]` carries them to the detached runner (named `settings`, not
  `environment`, so it is not read as the compose-api environment's name).
  `_dispatch` puts them beside `state`, wrapping a generator's bare state tree as `{"state": ...}` first, as
  compose-api's `load_document` would, or the mapping would be read as part of the model and none applied. They are
  added after `workspace_files`, so the workbench uploads no file for a value and changes none. compose-api does
  change one: when the upload is an archive, its runner replaces every whole name of a file the archive carries by
  that file's path on the cluster, anywhere in the document, settings included. A run with no settings sends no
  `environment`.
- **The record:** the run's manifest keeps them as `manifest["environment"]`, not in its params, which are the
  composite's inputs. **Reproduce** sends them again. A run made with other settings, or with none, is never served as
  its reproduction (`run_index.find_matching_run`).
- **An environment version built before 0.7.116** has a runner that does not apply `environment` at all: it hands the
  whole document to process-bigraph. What happens then depends on that version's process-bigraph. Observed on
  `mash-f3ae3f0e91@1` (simulation 14327, 2026-12-02): the run failed with a `TypeError` from process-bigraph, and
  nothing in the log names the settings; the same document on `@11` (simulation 14326) was refused with the runner's
  own "not allowed in this environment" message. A version whose process-bigraph ignores an unknown top-level key
  would instead run without the settings, and the run's manifest would still record them. A settings run's manifest
  carries the version it landed on (`compose.environment_version`): check it is built on 0.7.116 or later.

## Routes

| Workbench | compose-api |
|---|---|
| submit (study baseline and variant, `/api/remote-run-submit`) | `POST /simulation/run` with the `.pbg` as `uploaded_file`. Query: `environment=<env>` (omitted when compose-api infers it), `interval_time=<n_steps>` (a local run calls `composite.run(1)` per step), `tags=workbench,study:<study>,workbench:dispatch:<uuid>`, `description` |
| Composites-tab remote run (`/api/composite-test-run`, the detached `run_remote` -> `runs.run_composite`) | before launching, the card asks the preflight's environment lookup (`check_environment`, with a 15 s timeout) and refuses the launch with the preflight's reason (409 `unknown-environment` for a named environment compose-api does not list; 502, 401 or 403 when compose-api cannot be asked), with no run row and nothing spawned. Otherwise the same submit (tag `composite:<id>`), then the runner waits on the status, downloads the results and lands them as the card's run. A run that stopped (cancelled, timed out, out of memory, failed) and kept results ([Stopped runs](#stopped-runs)) lands them the same way and is recorded `cancelled` (a cancel) or `failed` (any other stop) with the steps landed. It records the card's emit selection, else the composite's declared emitters; declared analyses are not run, and the run log says so |
| preflight (`/api/remote-dispatch-preflight`) | the environment lookup alone: ready when one runs the workspace, otherwise its reason (the card's run-target badge then reads `Runs: Cloud · not ready ⚠`, with the reason in its tooltip) |
| poll (`/api/remote-run-poll`) | `GET /results/simulation/status` (`submitting` until SLURM has the job) |
| progress (`/api/remote-run-chain-progress`) | the same status, as a single job with no seeds, plus `detail` read from the run's own events (`GET /results/simulation/events`, filtered by event name, from a per-run cursor): see [How far a run has got](#how-far-a-run-has-got) |
| land (`/api/remote-run-land`) | `GET /results/simulation/results/file`; its `results_*.pber` is read, landing `user_emitter` (`remote_run_landing.land_composite_results`). A stopped run: its `results` dataset ([Stopped runs](#stopped-runs)), answered with `partial: true` and the status; a 409 while the run has not finished, or when it stopped and kept nothing. A run that lists a parquet store is copied file by file instead ([Runs that write a parquet store](#runs-that-write-a-parquet-store)) |
| cancel (`/api/remote-run-cancel`) | `DELETE /simulations/{id}`, which needs a signed-in caller ([Signing in](#signing-in)). A 401 says so |
| visibility (`/api/remote-run-visibility`, `{simulation_id, visibility}`) | `PATCH /simulations/{id}` (`ComposeApiRuns.change_visibility`, the optional `runs` method; the run feature `visibility`), which only the run's owner or an admin may call: 401 not signed in, 403 not the owner, 404 not readable, 409 compared with runs this caller may not change (compose-api's words), 400 a value other than `public` / `private` (nothing sent). Not in the read-only allow-list, and excluded from the chat's tools (`lib/ai_tools.EXCLUDED_PATHS`) |
| trace (`/api/remote-run-trace?simulation_id=compose-<id>`, or `composite_run_id=`) | `GET /results/simulation/trace/chrome` (`ComposeApiRuns.trace`; the core routes a compose run there by its record or id form, under either key, with or without providers) |
| build (`/api/compose-build/start`, `/changes`, `/status`, `/register`; [Building a commit](#building-a-commit)) | `GET /registry/environments/{name}/versions`, `GET …/versions/{n}` (a version's read-back, `interfaces`), `POST …/versions` (administrators), `GET /auth/me`; and GitHub Actions and the image registry, not compose-api. The source route reads a mash-up's versions and compliance, posts `POST /registry/mash-ups/versions/check` and then `POST /registry/mash-ups/versions` (an environment builder, or an administrator), reads `GET /auth/me` only to explain a 403, and uses neither GitHub Actions nor the image registry itself. Start and register are CSRF-guarded, not in the read-only allow-list, and excluded from the chat's tools |
| trace support (`/api/remote-run-trace-support`) | no request: when compose-api is the named backend the core answers `supported: true, capability: "get-simulation-trace-chrome"` itself (compose-api has no capabilities route); otherwise the `unrouted` backend answers, or `no-backend` with providers off (P2 Runs b2) |

### How far a run has got

A Cloud study run used to show a placeholder Runs-table row that said "running" until its results were landed. Now the page polls `/api/remote-run-chain-progress` (every 8 s, for every pending Cloud run it can see, so a reload or another tab's run is followed too) and the body carries `detail`:

| field | meaning |
|---|---|
| `stage` | `queued`, `starting` (accepted, no `job.start` yet), `running`, `done`, `failed` |
| `elapsed_s` | `job.start` to now, or to `job.end` once over |
| `generation`, `generations_done` | from the run's `generation` spans (`span.start` / `span.end`): the one in progress (1-based) and how many have ended |
| `generations_total` | what the dispatch declared, `n_seeds` x `n_generations` (kept on the placeholder row's params); `null` when none was declared |
| `updates` | how many `run.end` events the run has sent (one per ~30 s slice of work): the page shows it as "N updates received", the one number that moves in generation 1 |
| `current_fill` | an estimate: time in the open generation / the mean length of the finished ones, capped at 0.95; `null` in the first generation, where there is nothing to measure against |

The page draws these as labelled steps (Generation 1 > Generation 2 > Saving results > Finished; one pill per generation up to 8, then a count), not a bar: compose-api reports no total to measure a first generation against, and a bar with nothing in it said nothing. The elapsed time ticks every second in the browser between polls. The simulated clock is deliberately not used: a run that divides reports two (one restarting each generation, one counting on). Counts and elapsed are facts, the fill is worded "about" (it no longer draws a bar; the steps carry the state). A run with no generation spans gets a single "Run" step with the elapsed time. The events are read through `session.events` with the `event` filter, so a poll asks for a handful of events; a per-run cursor cache (`remote_run_compose._SEEN`, bounded) is only an optimisation and a miss re-reads from the first event. If the events cannot be read the answer is the phase alone.

When a run is over the page says so ("Finished in 18:28 … the results are still on the cluster") with a Land results button, sets the row's chip to "finished — land results", and the landing's files and bytes are drawn as a bar while it copies.

### Runs that write a parquet store

A batch run records itself as a parquet hive, `output/…/{history,configuration,success}/experiment_id=…`, about 0.5 GB
per generation per seed for a whole-cell model. Its `results.zip` cannot carry that here (the client returns an archive
as bytes in memory), so land (`remote_run_compose._land_store`, `lib/remote_run_store_landing.py`) reads the run's
datasets (`GET /datasets?simulation_id=<id>`, paged) and, when they list a history `.pq`, copies the files one at a
time (`GET /datasets/{id}/content`):

- **What.** Every file under `output/`: the hive as `<study>/parquet-runs/<landed run>/{history,configuration,success}/`,
  everything else under `outputs/` there. `results.zip` (the same files again), the input and the log are not copied.
  A directory store (`*.zarr`, `*.fenics`) is one dataset with no single file to fetch: it is named in the answer's and
  the record's `not_copied`.
- **Complete listings only.** compose-api lists a run's files as its manifest arrives, the job's log (`job.out`) last,
  after the run has ended. A completed run whose listing lacks `job.out` is not listed yet: answered 409, to ask
  again, and its `results.zip` is never read to find out. A stopped run is held the same way when it has listed
  files but no log, and in any case until its listing has been quiet for 300 s (the job script writes its manifest
  at the trap and again after the simulator exits).
- **Checked.** Each file must match the listed size and sha256 before it gets its name; a path that could leave the run's
  folder refuses the run. The disk must have 110% of the bytes still to copy free, or the answer is 409 with both
  numbers, before anything is fetched.
- **In slices.** Files are staged under `.pbg/landing/<study>/<run id>/`, which ignores itself in git from its first
  file (`.gitignore` of `*`). One request fetches for 20 s and answers 202
  `{landing, files, files_done, bytes, bytes_done}`; the same request again carries on (the **Land results** button does
  this and shows the bytes copied). A file already staged is not fetched again, so a copy that stopped resumes.
- **All or nothing in the study.** The folder moves into the study only when it is whole, with its `runs.db` row
  (emitter `parquet`; steps = history rows; `compose.seed`, `n_seeds`, `n_generations` from the batch's
  `workflow_config.json`; the label names the seed). The folder names its run and the name it was given in
  `.landing.json` before it moves, so a copy that stopped at any point (a kill included) is picked up by the next
  request: one folder and one row for a run. A folder found that way is checked against the run's files, and what is missing is fetched. Deleting the run from the Runs table deletes its folder, when the run's recorded store is exactly its own `parquet-runs/<run id>/` in its study and no other run records it.
- **One lineage per store.** The charts read a store as one lineage, so a run whose store holds several
  `lineage_seed=` or `variant=` partitions, or several `agent_id=` cells in one generation, is refused (422) before
  anything is copied; run each seed as its own job, and each lands as its own run.
- **Stopped runs** land the same way, marked `partial`; a parquet file the stop left unreadable is removed and named.
- **Generation numbers** are the run's own (a batch counts from 0).
- **Reading.** A parquet file that cannot be parsed is refused (completed run) or removed and named (stopped run); a
  read error of the disk itself deletes nothing and is answered 503.

The Composites-tab route does not do this: it downloads the archive.

### Stopped runs

compose-api keeps `results.zip` only for a completed run. From 0.7.108 a run's runner also writes its results file
every few minutes and on SIGTERM, and announces it as a dataset of kind `results`. A run that stopped is read from
there: `GET /datasets?simulation_id=<id>&kind=results`, then `GET /datasets/{id}/content`
(`remote_run_compose._partial_results`), zipped in the archive's shape and landed as a completed run's is. Nothing on
the dataset marks it as partial, so the run's status does: the card's run is recorded `cancelled` or `failed`, and its
log says `stopped (<status>) at t=<last time landed> of <requested>; the results up to the last snapshot are landed: Runs, ⬇ Raw data`.
compose-api reports a run stopped when SLURM does, but lists the dataset later, by an amount that varies: 55.3 s, 55.3 s
and 0.04 s after the stop in three production cancels (simulations 12970, 12971 and 12973) and 40 s in a BioGears one
(12972); the cause is not measured. For a run that was cancelled or timed out, the runner therefore asks again every 5
s, for up to 150 s
(`STOPPED_RESULTS_WAIT_SECONDS`, and never past the run's own deadline), while no `results` dataset is listed; a run
cancelled while still queued wrote nothing and waits that out. A run that failed or ran out of memory is asked once.
A run in an older environment version, or one whose node was lost, lists no such dataset, and a results directory
(`*.zarr`, `*.fenics`) is not read here: those fail as before, naming the status (after the wait, for a cancel or a
time limit). A run that has already written periodic snapshots lists one at once, so the runner may land the last
snapshot it can read rather than the final write: the log line names the time reached.

While the runner waits for the listing the card shows Running…; once the rows are landed it shows "■ stopped — partial
results kept" with the Results table and a download (observed on simulations 12971 and 12973). It draws no chart, as
for a finished cloud run (vivarium-workbench#1817). The landed rows are also reached through ⬇ Raw data in the Runs
table, and `/api/composite-run/<id>/download` serves the run's directory (the landed archive and its log) for a
`cancelled` run as for a `failed` one.

**Stop.** The card's ■ Stop on a run sent to compose-api cancels it there (`DELETE /simulations/{id}`, as the Runs
tab's cancel does; `composite_stop_views._compose_hand_off`) and leaves the runner alive: it sees the run stop, waits
for what was kept as above, lands it, and ends the run itself, so the card keeps showing Stopping… until then. The
runner names the run it sent in its run directory (`compose-run-id`, `remote_run_compose.record_submitted`) once
compose-api accepts it. Stop ends the runner and marks the run `cancelled`, as for a local run, in these cases: no run
was sent yet; the run had not started (waiting in SLURM's queue, or withdrawn from compose-api's own), so it kept nothing
to wait for; its runner is already gone; or asking compose-api failed for any reason (not signed in, no backend named,
a refusal such as "being submitted to SLURM; cancel again in a moment", unreachable, an unexpected error). In the last
case the answer's `note` says the run may still be going on compose-api; the loom does not show that note. A Stop that
reaches a run which had started but kept nothing (cancelled before its first write) waits out the 150 s above and then
ends `failed`, as a cancel from the CLI does. Deleting a card run mid-flight (`composite_delete_views`) still ends only
the runner and does not cancel the run on compose-api (not changed here).

Run ids are `compose-<simulation id>`. compose-api's ids are integers, which the other routes read as legacy
simulation ids, so the compose check runs before them.

**Failures.**
- `502 unreachable` means only that compose-api could not be reached. Any other failed answer is
  `502 backend_error`, `401` (not signed in, [Signing in](#signing-in)) or `403`. A sign-in this host cannot set up is
  a `409` (`sign-in-setup`).
- compose-api refusing the run (a `400` or `422` whose `detail` lists each address and why, or a `409` conflict) is a
  **409** (`refused`) whose text carries compose-api's message and every violation. The client's own message names only
  the operation and the status, so the text is read from `detail`.
- A compose id with no backend named is a **409** (`no-backend`).
- A submission is never retried, because a retry could run twice. When its answer is lost (`UncertainOutcomeError`),
  the run is looked up by its `workbench:dispatch:<uuid>` tag (5 tries, 3 s apart). If none is found, the answer is
  a **502** with `may_exist` and that tag.
- A run id compose-api does not have is a **404** (`not_found`), which stops the progress poll. The status route's
  404 alone cannot say this, because it also means "SLURM has no job yet".

**Not on compose-api:** the SMS-only flows (pinned and switched builds, `/api/v1/analyses`, chain campaigns). A
workbench talks to one remote backend: naming compose-api beside an `SMS_API_BASE` / `VIVA_API_BASE` alias that points
elsewhere is refused at startup (`backends.config.check_config`, which asks each active provider's `check_config`;
docs/backend-adapters.md steps 1c and P3 C1). With providers off the alias is ignored with a startup warning.

## Building a commit

**Commit and build** makes the checkout's own commit runnable, for a workspace whose registry entry bundles a
prebuilt environment and that has `.github/workflows/compose-image.yml` (`lib/compose_build.py`,
`static/compose-build.js`). It goes through the route compose-api already has for new code: an image built by the
workspace's CI, registered by digest as a new version that is **not** the default, so every other run is unchanged.
Where compose-api allows user versions (biosimulations/compose-api#611, not released yet), someone who is not an
administrator registers it too, as a version only they can run (step 4).
Moving a registry entry's commit by API (compose-api's `docs/plan-entry-updates.md`, PR #481) is not released, so a
workspace whose classes run in a composed environment cannot build a commit this way, unless its registry entry is
built from source ([The source route](#the-source-route)). The preflight says so otherwise
(`build.available: false`), and `start` refuses it (409 `no-image-environment`) before anything is committed.

The card shows two buttons, always both (Alex's decision, 2026-12-02): **⬆ Commit and build** and **▶ Run remotely**,
with where the build is between them. Run remotely is disabled and greyed out, its reason as its tooltip (uncommitted
changes, the build's step, waiting for an administrator, the failure), until step 5. Commit and build is disabled while
the commit is building or built.

1. **Commit and push.** The row is on each composite card, below its header (hidden in read-only mode).
   - **The confirmation.** It shows the files a commit would take (`GET /api/compose-build/changes`, git only): every
     changed, deleted, renamed or untracked file, except submodule pointers and generated output: the workbench's own
     output wherever the workspace's `layout:` puts it (`remote_run._not_workspace_code`, the rule a remote run's
     cleanliness check uses: a template workspace's re-rendered `workspace/reports/index.html` is not a change to
     build), plus the dirty banner's root-level `reports/`, `out/` and `.pbg/`. `start` gets the confirmed list back and commits nothing if the
     changes differ by then (409 `changes-moved`; the page asks again).
   - **The commit.** Only those paths, read literally (a file named `*` is that file), with `git commit --only`, so
     anything else staged stays staged. It uses the person's own git identity.
   - **Refused (409).** Main, the other protected branches and a detached HEAD (`protected-branch`, `detached`); an
     untracked git repository inside the workspace, which a commit would record as a broken submodule
     (`nested-repository`); a merge, cherry-pick, revert or rebase in progress (`operation-in-progress`).
   - **The push.** It uses the workbench's GitHub session (`git_status.remote_push_and_sha`).
2. **Build.** It dispatches `compose-image.yml` on the branch, asking GitHub to name the run it starts. A second click
   while a build of that commit is queued, running or done well dispatches nothing. A failed build is built again.
3. **Progress.** `GET /api/compose-build/status` (HEAD, or `?commit=`) reads, on every call:
   - the commit's workflow runs (the newest image build's steps while it runs, its failed step and job page);
   - the registry (`<repository>:sha-<commit>`, answering its bearer challenge, and the image's
     `org.opencontainers.image.revision` label, which must be the commit);
   - compose-api's versions, matched on `<repository>@<digest>`.

   The repository is the one the environment already runs: its current image without the digest.
   - **The image decides.** The image is always looked up, and an image labelled with the commit decides over
     whatever the newest run of the workflow is doing (a re-run, a push of the same commit to main).
   - **What is kept between calls:** images whose label was checked, a commit with no image yet for 30 s (for the
     readiness check only), and the last build's duration. So a reload or a restart resumes where the commit is.
   - **The card** draws the stages the status lists: Pushed, CI + image build, Image published, Registered, Ready.
     The stage the status names `timed` (here the build) fills in time with the workflow's last successful run,
     never to the end by itself.
   - **Polling.** The page asks again 10 s after each answer while something is in progress, and for up to 3 min
     after it started a build GitHub does not list yet. It retries answers that failed (5xx, none) with growing waits,
     up to 5 min, keeping the build's last status on the card meanwhile. The compose-api sign-in's credential store busy
     for a moment (another process holding the stored login) is one of those: a 503 `credential-store-busy`, never
     the permanent 409 `sign-in-setup`. It stops at a refusal: GitHub's or the registry's 401/403 (no access, a rate
     limit) is answered as itself, never as a 5xx.
   - **Other workflow runs** on the commit are listed on the card but never hold up the run (Alex's decision,
     2026-11-30): the image build carries the checks that matter here.
4. **Register.** When the image of a build **this page started** is published and the workbench's compose-api caller
   may make versions (`GET /auth/me` capability `environments:admin`, or `environments:register-own` while compose-api
   allows user versions), the page registers it once, without a second click (Alex's decision, 2026-11-30). A commit built elsewhere (main's push, a colleague's branch) is offered
   with a **Register** button, never registered by merely opening the page. The request is
   `POST /registry/environments/{name}/versions {image: <repository>@<digest>, note: "vivarium-workbench:
   <owner/repo>@<commit>"}`. compose-api answers the existing version for the same image, and builds a failed one
   again. A registration that fails is shown, and tried again only on **Try again**. Anyone else is shown the image and
   a 403 that names `compose-api environments create <env> --image <ref> --note …` for an administrator.
   - **A user version** (compose-api's "User versions") is checked by compose-api, not the workbench: the image's
     signed build provenance must be the environment's declared repository and workflow at that commit, and its
     revision label the commit. compose-api's refusals reach the person as compose-api gave them: 422 (the provenance
     is not proven, and why), 409 (the image is another user's version already), 429 (too many of their versions
     building). A 403 to a caller allowed user versions means the environment takes none, so it reads as for anyone
     else: who can register it, with the image. The client keeps no text of a 403 or a 429; each has one meaning for
     this route.
   - A version compose-api could not make offers **Try again**, which registers the image again.
   - A retired version is reported as retired and never registered again.
5. **Run.** Once compose-api reports the version `ready` with its classes read back, **▶ Run remotely** is enabled,
   naming `<env>@N` in its tooltip. It asks the card's loom to run, as its ▶ Run does: a `postMessage` of `{type:
   'explore:run'}` to the card's same-origin loom iframe, which takes it only from its embedding page
   (`loom/src/api.ts` `onExploreRun`).
   - A start in flight ignores a second request, so one double-click is one run (`useCompositeRun`'s `startingRef`,
     which also closes the same gap on the bar's own ▶ Run).
   - A bar that cannot run answers `explore:run-refused`, and the card says why.
   - **Pinned at launch.** The card's run is sent by the detached runner. The launch's readiness check (in the
     server) pins the version it found, and HEAD, in the run request (`Detached.build_ref`, `compose`). The runner
     sends exactly that version, never working it out again. It refuses a checkout that moved since the launch (409
     `checkout-moved`), and fails, naming why, rather than send another version.
   - **Which runs name the version.** While HEAD is that commit, every remote run names it
     (`remote_run_compose.resolve_environment`'s `version`, sent by `_dispatch`, which a card's run and a study's both
     take; the study run is the one tested).
   - **One rule** (`compose_build.commit_version`) decides both this and the status: the version whose image is the
     commit's (tag and label), whoever made it, used only when `ready` with its classes read back, otherwise the
     default. A version still building is not named, so runs are never refused for the length of a build. (The
     readiness check asks only for a workspace with the image workflow; the card shows nothing for any other.)
   - **The class check.** The document is checked against that version's own read-back (`GET …/versions/{n}`), since
     the commit may add classes the default lacks.
   - **Readiness check.** It asks nothing of the registry or compose-api's versions for a workspace without the image
     workflow. With the workflow and no version for HEAD, it adds a non-blocking note (`warnings`) naming HEAD's short
     commit.
   - **Provenance.** A landed run of such a version records the commit as `code_version.git_sha`, with its repository
     as `remote_url`, from the version's note (written only after the label was checked), as the SMS path records an
     image's installed commit. The Runs table's Source column shows it. It is kept out of the params a study run's id
     is derived from.

**Credentials.** The workbench's GitHub session reads a private image only from ghcr.io
(`compose_build.CREDENTIAL_REGISTRIES`), through a token endpoint there over https, and never across a redirect.
Every other registry is asked anonymously. The registry is named by compose-api's environment image, so a hostile or
mistyped one cannot collect the GitHub token. The detached runner that sends a Composites-tab run reads no registry:
its version is pinned at launch, in the server.

**The workspace's side**, with viva-biogears' `compose-image.yml` as the reference (viva-biogears#27):
- the workflow can be dispatched;
- a dispatched run pushes `<repository>:sha-<full commit>`;
- the image carries the revision label (its own CI step checks it).

**Not here:** which environments take user versions (each declares `user_builds` in compose-api's registry, reviewed),
and a cleanup policy for the versions builds leave behind. Both are compose-api's to decide.

### The source route

For a workspace whose registry entry has no prebuilt environment (v2ecoli, and most of the registry), compose-api builds
the commit itself, from the entry's own repository: no image workflow and no registration (`compose_build._start_source`;
`remote_run_compose.resolve_environment` marks such an entry `source`). One route serves every such entry; an entry with
a prebuilt environment keeps the image route above, and a workspace no registry entry has has neither. compose-api
builds a holder of its **environment builder role**'s commits on its builder repository's GitHub runners, for an entry
flagged `updates: branches` only (compose-api's `docs/plan-builder-versions.md`). The role is granted once, by an
environment administrator, to a person; after that a student's loop is the one the feature exists for: edit the model
locally, **Commit and build**, **Run remotely**, with no administrator in it. That is a property the tests check: no
phase of this route is `needs-admin` or `register`, and no status text of a version's progress asks for an
administrator (`tests/test_compose_build_source.py` takes every state of the version through the real status and the
page's real code). The one refusal that names an administrator is a 403 for an account that is not a builder yet: it
says who grants the role.

1. **Ask first.** Before anything is committed, the status of a HEAD with no version carries compose-api's answer to
   whether it would build it for this caller (`check`: `POST /registry/mash-ups/versions/check` for HEAD on its branch,
   which makes nothing). A lasting refusal (403, 422) is shown in compose-api's words and greys Commit and build out: no
   builder role, a private entry (not open to builders yet). Too many versions building, a failed call, or a compose-api
   without the check leave the button on; the click is then answered by compose-api. It is not asked on main, at the registry's own
   pin of the entry, or for a commit that already has a version.
2. **Commit, check, push.** Refused before anything is committed: a caller compose-api sees as signed out (401
   `unauthenticated`, saying how to sign in), and main or a detached HEAD (409). The commit is made, then compose-api is
   asked whether it would build that commit (the same check), and the commit is pushed only if so: a refusal leaves it
   committed here and unpushed (`pushed: false`), and says so. A compose-api without the check (an older release) is
   asked for the version after the push, as before. The route needs the compose-api sign-in and a push that works from
   this checkout (the workbench's GitHub sign-in when there is one, else git's own credentials), and no image
   workflow.
3. **Build.** `POST /registry/mash-ups/versions {entries: {<entry id>: {branch, commit}}, note: "vivarium-workbench:
   <owner/repo>@<commit>"}` makes a version of the entry's single-entry mash-up (`mash-<hash>`), restricted to its maker
   and never the default. A version the caller may run that already records the commit and is resolving, building or
   ready is reused, so one click builds once; a failed or retired version of the caller's own is asked for again.
   compose-api's own words are shown for a 404, 409 or 422 (a commit that is not on a branch of the entry's own
   repository, one another person built, a private entry). The client keeps no text for a 403, a 429, or a 5xx, so
   those say what each means here: a 403 is told apart by `GET /auth/me`'s capabilities (without
   `environments:build-own` the account is not a builder, and an environment administrator grants the role; with it,
   the service builds no builder's commits yet), `too-many-building`, and `uncertain` (502; the version may exist, and
   clicking again finds it). A refusal after the push (compose-api's state moved since the check) names the pushed
   commit.
4. **Progress.** `GET /api/compose-build/status` finds the commit's version among the mash-up's versions by the commit
   each records (`spec.entries[].install.commit`) and draws its stages. A builder version (its spec records `builder`)
   is Pushed, Built on GitHub (`resolving`: GitHub's runners lock and build it), Pulled (`building`: compose-api pulls
   the image), Compliance and Ready; compose-api fails its GitHub run itself, once GitHub says the run ended or at its
   deadline (a day by default), and pulls the image again after a restart, so the workbench never calls it stuck. A version whose spec records no `builder` is Pushed, Locking, Building, Compliance and Ready, and is
   shown as failed after 30 minutes still resolving or building (`SOURCE_BUILD_TIMEOUT`), since compose-api may have
   lost its build; one that is built but whose classes were never read back in that time is shown as failed at Ready,
   with no retry (asking again finds the same version). The compliance cases are shown beside the version and never stop it.
5. **Run.** Unchanged: a run is sent as step 3 of [the run's environment](#which-environment-runs-the-workspace) says. Once the
   version of HEAD is ready with its classes read back (`compose_build.source_version`, then `mash_up_version`), a
   checkout away from the registry's pin names the mash-up and that version (`environment=` and
   `environment_version=`), so the run uses the commit Commit and build made. Before then, a run still goes, as it
   always did: compose-api chooses its environment (the one for the registry's pin, not this checkout), and the result
   carries a `warning` saying so. Nothing is refused for lack of a version. The status, Start and a second click follow
   the commit's version in any state (`compose_build.source_route_version`: of the versions that record HEAD, the newest
   ready one, else the newest), which is how a click while it builds finds it instead of building twice.
6. **No register step.** `POST /api/compose-build/register` answers 409 `source-route`.

**Git LFS.** compose-api installs a commit from git with no LFS, so a Git LFS pointer in the commit is all a build has
(v2ecoli's `models/parca/parca_state.pkl.gz` is one on both student heads, and a run of it fails reading it). The
confirmation (`GET /api/compose-build/changes`, `lfs`) warns, before the commit, of the files HEAD tracks as pointers
and of the paths about to be committed that `.gitattributes` sends through LFS (`git check-attr`), and it gives both
halves of the fix: commit the real file, and remove that path's `filter=lfs` rule, since with the rule in place
committing the real file stores a pointer again (`test_with_git_lfs_committing_the_file_does_store_a_pointer…` shows
both against real git-lfs). The warning is shown for this route only.

**What this needs.** `compose-api-client` 0.7.133 or later, the floor in `pyproject.toml`: the first release on PyPI with
`ComposeSession.create_mash_up_version` and `check_mash_up_version` (PyPI went 0.7.126 to 0.7.133), and a compose-api with
builder versions (0.7.130 or later) to answer them. With an older client the new tests skip, and
`test_the_client_carries_what_the_source_route_reads` fails and says so. The tests run the real client and the workbench's
code against a stand-in at the HTTP edge: the registry
reads are the recorded production answers, and the routes' requests, answers and refusals are checked against the
client's own OpenAPI document and compose-api's routes.
Whether a real compose-api locks, builds and runs a student's commit is shown only by a live probe.

### Studies and investigations need no build

compose-api installs an entry's package from git at one commit and reads nothing else of the repository; a study or an
investigation is exported on the person's own machine and travels in the run's upload
(`remote_run_compose.export_document`, `workspace_files`). So on the source route a commit that changes only the
workspace's **content** is run by the version already built before it, and "Commit and build" is not needed for it
(`lib/build_inputs.py`):

- **Content** is a path under the workspace's studies, investigations or reports directory (resolved from
  `workspace.yaml`'s `layout:`), except one inside a Python package (any ancestor directory with an `__init__.py`:
  package data is installed), a symlink or a submodule. Every other path, and every path the code cannot judge, is a
  build input: package code, `pyproject.toml`, `uv.lock`, composites, scripts.
- **One function decides, for every caller** (`build_inputs.content_only_commits`): HEAD, then its last
  `CONTENT_WALK_LIMIT` (50) ancestors whose tree differs from HEAD in content only, nearest first (only the ancestors
  a version was built from are compared). The readiness check, the status, a study launch's refusal (`unbuilt_head`),
  a launch's pin (`_pinned_mash_up`) and `head_matches_entry` all take the ready version that runs HEAD
  (`compose_build.running_source_version`: built from HEAD, else the nearest such ancestor's). Trees are compared,
  never the commit list, so a merge counts for what it changes and a reverted change counts for nothing. A version
  that is building or failed is never named by a run, and the status shows one of HEAD's own only when no ready
  version runs it. A git answer the code cannot read counts as "a build installs it".
- **The control** (`static/compose-build.js`): with uncommitted changes that are all content, and a version that runs
  the code, the button reads **Commit** and posts `{build: false}`: commit and push, no compose-api call. The server
  decides again (409 `build-needed`, nothing committed) when a changed file is a build input or no ready version runs
  HEAD's code. Any other change keeps **Commit and build**. The readiness check's `build.needs_build` and
  `/api/compose-build/changes`' `build_inputs` carry the answer. The same component is mounted on the study page
  beside its run-target chip (without a Run remotely button: the page has its own run bar).
- **The record**: every run is sent with a `workspace-commit:<HEAD>` tag (`+dirty` after the commit when the checkout has
  uncommitted changes, which a run also uses), which compose-api keeps on its own record of the run; tags are public, so
  a public run shows the commit id. A landed run's manifest keeps the commit the version was built from
  (`code_version.git_sha`) and, when the code that ran is another's, that tag's commit (`code_version.workspace_git_sha`,
  plus `workspace_git_dirty`): at the registry's pin no build commit is known, so only the workspace commit is recorded.
  A run launched before the tag records only the first.
- **At the registry's own pin** (the checkout's code is the entry's pinned commit, `build.at_pin`) a study edit is
  offered "Commit" too, with no version: a run there goes to the entry's own code. The card then says it runs the
  registry's pinned code and offers no build.
- **Assumption, stated**: "a build installs only the package" is read from the layout, not from the entry's packaging
  config. A `.py` file under `studies/` with no `__init__.py` anywhere above it counts as content; a packaging setup that
  installs such files (namespace packages) would need that directory kept out of the content set.
- Not covered: the image route (an entry with its own prebuilt environment) builds every commit as before.

## Onboarding a workspace

As compose-api's maintainer described it on 2026-10-29 (biosimulations/compose-api#353; the design is its
`docs/plan-environment-composition.md`):
1. **A `manifest.yaml` entry in compose-api, reviewed by PR:** `source`, `install` (git, commit and extras, or a PyPI
   pin), `conda`, `requires`, `module_roots` and compliance cases. The manifest is the allow-list: what is trusted
   is a commit, not a repository. `PREBUILT_SIMULATORS` no longer exists.
2. **A prebuilt environment, which this workbench uses when the entry has one.** A workspace that publishes its own image
   (a `compose.Dockerfile`, a workflow that publishes it, and a runner that honours `run <doc> -o <output> -n
   <interval>` and writes `results_<date>.pber`; viva-pde-particle's `docker/compose.Dockerfile`,
   `.github/workflows/compose-image.yml` and `viva_pde_particle/compose_runner.py` are the reference) needs:
   - **Once, by compose-api PR:** the environment declared in `environments.yaml` (`kind: prebuilt`). The version
     route resolves its `name` only through a declared environment or an existing mash-up, and answers 404
     `no environment` otherwise (`compose_api/api/routers/registry.py`, `create_environment_version`).
   - **Per image, by an administrator, through the API:** `POST /registry/environments/{name}/versions` with
     `{"image": "<ref>@sha256:…"}`. The new version is not the default. Runs that name the environment, as this
     workbench does (`environment=<name>`), get it only after `PUT /registry/environments/{name}/default`.
   Later images of an already declared environment need no PR, config change or redeploy (compose-api's maintainer
   registered viva-pde-particle's version 2 that way on 2026-10-27).
3. **Or no image at all.** When no ready environment covers the classes a document names, compose-api composes a
   `mash-up` from the registry entries (cached by its entry set) for a signed-in caller, and writes its own runner
   into the image. This workbench uses it: a workspace whose entry has no prebuilt environment is submitted with no
   `environment=` (see "Which environment runs the workspace"). So a workspace whose own classes should run needs
   one reviewed `manifest.yaml` entry for them and nothing else, and compose-api runs them only when that entry is at
   level `tested` or higher (the header of compose-api's `registry/manifest.yaml`). A workspace that only composes
   registered classes needs no entry. A composite that combines two or more separate entries, with no ready
   environment covering them, also waits for an administrator's approval (step 4 of
   [Which environment runs the workspace](#which-environment-runs-the-workspace)).

## A published study's re-run (a link; the page sends nothing)

A published bundle can name the few runs a reader may re-run ([published-study.md](published-study.md)): each carries a
staged document, an environment **and its version**, `interval_time` and tags. The study page shows a **Re-run on
compose-api** link for each, which opens compose-api's own run page (`<compose-api>/ui/simulations/new?…`) with those
settings filled in. The reader signs in there and presses Submit, so the run is theirs and private. The workbench sends
nothing. compose-api's own checks apply as to any run: registry admission, and the long-run role for a long run. The link
appears only when the publish names a backend (`VIVARIUM_WORKBENCH_BACKEND_BASE_URL`); the query's names and what the
bundle's host must allow are in [published-study.md](published-study.md), "Re-run links".

## Tests

`tests/test_backend_dispatch_compose.py`:
- **Real artifacts:** address form, the manifest check and landing run against `tests/_fixtures/compose_api/`.
- **Transport:** a real workbench server against `VivaV1Stub` generated from the snapshot, including multipart
  validation of the upload.
- **Inferred environments** (an entry no prebuilt environment bundles) run against production's registry as captured
  from 0.7.76 on 2026-10-30 (`entries_0.7.76.json`, `environments_0.7.76.json`); the prebuilt path is pinned against
  the same capture. `VIVARIUM_WORKBENCH_LIVE_COMPOSE=<base URL>` adds one read-only test (two GETs) against a live registry.
- **Signing in** runs in-process against the same stub: a real CLI profile in the CLI's own config file under the
  test's HOME, and a real login committed through the client's `AuthSession`, with its on-disk session state there
  too; only the OS keychain is replaced (by a dict of records). The stub records the Authorization header each call
  carried. Without the extra is tested by blocking the import of `compose_api_client.auth`, as an install without the
  client's `[auth]` dependencies does. A login renewed through Auth0 is the client's own tested behaviour, not
  repeated here.
- **Stopped runs** run against production simulation 12966's real listing and results file (cancelled): the card's run
  and a study land. A timed-out run is tested with the same file, an assumed shape: no real timed-out run's file has
  been captured. That `_partial_results` reads 12966 itself from production was checked by hand when this landed
  (the same bytes as the fixture, 1,721 rows, t = 0 to 1720).
- **Run settings:**
  - **compose-api's runner:** the document the workbench uploads goes through compose-api's own `load_document` and
    `apply_environment`, from `runner.py` at 0.7.116 (`tests/_fixtures/compose_runner/`, provenance in its README).
    It is checked with and without the prefixes its settings need, and for a generator's bare state tree, exported
    for real (`test_backend_dispatch_compose.py`, "a run's settings").
  - **The launch:** checks and refusals, in the view and through the HTTP route, in
    `test_composite_card_dispatch_table.py`.
  - **Reproduce:** `test_rerun_run.py` and `test_run_index.py`.
  - **The run bar:** its field and its parsing, in `ExploreRunBar.test.tsx` and `runEnvironment.test.ts`.
- **Building a commit** (`tests/test_compose_build.py`, and the "building a commit" section of
  `test_backend_dispatch_compose.py`):
  - **git:** real repositories under tmp with a bare origin.
  - **GitHub:** viva-biogears' real Actions answers (`tests/_fixtures/compose_build/`, provenance in its README),
    served by path.
  - **Registry:** a local one (`tests/_oci_registry.py`) serving ghcr.io's real manifest and config bytes behind its
    bearer challenge.
  - **compose-api:** the contract stub.
  - `VIVARIUM_WORKBENCH_LIVE_COMPOSE` adds read-only live checks: ghcr.io and compose-api's real listing; and, with
    `LIVE_BUILD_CHECKOUT` (viva-biogears at PR #27's head) and `LIVE_GITHUB_TOKEN`, the whole status of that built
    commit read from GitHub, ghcr.io and compose-api (`needs-admin` for an anonymous caller).
  - **The loom:** `ExploreRunBar.test.tsx` checks that `explore:run` starts one run, from the embedding page only.
- **The source route** (`tests/test_compose_build_source.py`, `tests/js/test_compose_build_source.js`): real git, including real git-lfs, and the real `compose_api_client` and workbench code against a stand-in at the HTTP edge (recorded production answers, `tests/_fixtures/compose_build/README.md`); the page's code reads the real status and readiness answers through `tests/js/_compose_build_bridge.js`.
- What neither proves: that a deployment runs the document, or builds the environment. Only a live run against
  compose-api does.
