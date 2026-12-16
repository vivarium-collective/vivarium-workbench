# Fixtures for "Commit and build" (`lib/compose_build.py`)

All of these are real answers from the services the feature reads, captured on 2026-11-30. None is written by hand,
except where noted below. `tests/test_compose_build.py` checks the workbench against them.

## GitHub Actions (vivarium-collective/viva-biogears)

These were captured with `gh api`. Each run keeps only the fields `compose_build` reads, with their values verbatim:
`id`, `name`, `path`, `event`, `status`, `conclusion`, `head_sha`, `head_branch`, `html_url`, `run_started_at` and
`updated_at`. Jobs keep `id`, `run_id`, `name`, `status`, `conclusion`, `html_url`, and each step's `name`, `status`,
`conclusion` and `number`.

| File | What |
|---|---|
| `actions_runs_fe77184_midbuild.json` | `GET /repos/…/actions/runs?head_sha=fe771848…` at 22:34:33Z, while three runs were going for viva-biogears PR #27's head. The runs were a `workflow_dispatch` run of `compose-image.yml` (46528356607, the one that pushes), that workflow's `pull_request` run, and `biogears-engine-ci` |
| `actions_jobs_46528356607_midbuild.json` | `GET /repos/…/actions/runs/46528356607/jobs` at the same moment: 4 of 14 steps done, `Build (linux/amd64)` in progress |
| `actions_runs_fe77184_done.json`, `actions_jobs_46528356607_done.json` | The same two calls after the dispatched run succeeded (13 named steps, all `success`) |
| `actions_runs_c4e4882_failed.json`, `actions_jobs_46220259002_failed.json` | Run 46220259002: `compose-image.yml` on main for c4e4882 failed with **no jobs at all** (`total_count: 0`), because GitHub never started the workflow |
| `actions_workflow_last_success.json` | `GET /repos/…/actions/workflows/compose-image.yml/runs?status=success&per_page=1` (run 46479373410, 10 min) |
| `github_dispatch_response_example.json` | GitHub's own documented example answer to `POST …/dispatches` with `return_run_details: true` (`components.examples.workflow-dispatch-response` in github/rest-api-description, `api.github.com.json`). It is the one fixture not captured from a call, because a real dispatch starts a real build |

## The image registry (ghcr.io/vivarium-collective/viva-biogears-compose)

These are the raw bytes, unmodified. The manifest's sha256 is its digest, `sha256:f40c0b2b9f9ffeca859d70c7221a3c98535d00f7bf133a4d6af7d905c7db813c`.

| File | What |
|---|---|
| `ghcr_manifest_sha-fe771848f25b54fd154f6569ebed5036b9b7b3e7.json` | `GET /v2/…/manifests/sha-fe771848…` (`application/vnd.docker.distribution.manifest.v2+json`): the image the dispatched run 46528356607 pushed |
| `ghcr_config_fe771848f25b54fd154f6569ebed5036b9b7b3e7.json` | Its config blob, `sha256:d93a686d…`. `config.Labels["org.opencontainers.image.revision"]` is `fe771848f25b54fd154f6569ebed5036b9b7b3e7` |

ghcr.io answers an unauthenticated manifest request with `401` and
`WWW-Authenticate: Bearer realm="https://ghcr.io/token",service="ghcr.io",scope="repository:vivarium-collective/viva-biogears-compose:pull"`.
The test registry answers the same challenge.

## compose-api (compose.cam.uchc.edu, 0.7.110, anonymous GETs)

| File | What |
|---|---|
| `compose_environments_viva_biogears.json` | The `viva-biogears` item of `GET /registry/environments` (prebuilt; its image is viva-biogears@2's digest) |
| `compose_versions_viva_biogears.json` | `GET /registry/environments/viva-biogears/versions` (versions 1 and 2, both `ready`, default 2). `created_by`, an account id, is replaced by `google-oauth2\|<redacted>` |
| `compose_version_viva_biogears_2.json` | `GET /registry/environments/viva-biogears/versions/2`, keeping the identity fields and `interfaces` (the version's read-back, the same shape as `GET …/manifest`; 16 components) |

## compose-api 0.7.124, an entry's own mash-up (compose.cam.uchc.edu, anonymous GETs, 2026-12-04)

Used by `tests/test_compose_own_mash_up.py` and `tests/test_compose_build_source.py`. `vivarium-tyssue` has no prebuilt environment and a mash-up of its own,
`mash-66ce760a00`, so it stands in for v2ecoli's (`mash-f3ae3f0e91`), which is private and absent from anonymous reads.
The tests set a version's `number`, `state` and entry commit on copies of these answers where a test is about them.

| File | What |
|---|---|
| `production_environments_0.7.124.json` | `GET /registry/environments`, unmodified (14 environments) |
| `production_entries_0.7.124.json` | `GET /registry/entries` (65 entries); three `evidence` texts named a person: the names are removed |
| `production_versions_mash_66ce760a00.json` | `GET /registry/environments/mash-66ce760a00/versions` (versions 1 and 2, both `ready`, default 2). `created_by`, an account id, is replaced by `google-oauth2\|<redacted>` |
| `production_version_mash_66ce760a00_2.json` | `GET …/versions/2`, without `lock`, `installed`, and the `runner` and `pixi_toml` texts of `spec`; `entries` and `interfaces` (the read-back) are kept. `created_by` redacted as above |
| `production_compliance_mash_66ce760a00_2.json` | `GET …/versions/2/compliance`, unmodified |

## What a run and its readiness check did before the source route (`own_mash_up_run_as_released.json`)

What a study run, then the readiness check, of the own-mash-up fixture workspace asked of compose-api (every request:
method, path, query and a digest of the body) and answered, in nine situations: no version records HEAD, a ready one does,
one is resolving, building, failed or not yet read back, HEAD is the registry's pin, the version listing cannot be read,
the entry has no mash-up of its own. It is not a capture from a service: the answers are those of the stand-in compose-api
in `tests/test_compose_own_mash_up.py`, which serves the production answers above. It was written by running that module's
tests at the code of vivarium-workbench main before Commit and build's source route (see "Recorded at" below), so the
expected values are not the source route's own; `test_the_run_and_the_readiness_check_ask_and_answer_what_they_did_before_the_source_route`
holds every later change to the run to it (the readiness check's `build` and, for an answer that names no environment,
`head` are the card's additions and are left out on both sides).

To record it again (only when the run itself is meant to change): `git archive <reference commit> | tar -x -C <dir>`, copy
`tests/test_compose_own_mash_up.py` over the one in `<dir>/tests`, and from `<dir>` run
`OWN_MASH_UP_GOLDEN_WRITE=1 python -m pytest tests/test_compose_own_mash_up.py -k ask_and_answer` with a Python that has
the workbench's dependencies (running from `<dir>` is what makes the reference code the one imported); copy the file it
writes back.

Recorded at: vivarium-workbench main `b6d9e4e7` (v0.6.29), 2026-12-16.
