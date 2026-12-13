# Reproducibility: `vwb reproduce`

The reproducibility spine answers one question on every commit: **do this
workspace's studies still reproduce the verdicts they claim?**

A study records a verdict in its `study.yaml` (e.g. `passing`), derived from a
graded run. Over time the simulators, the framework, or the model move. `vwb
reproduce` reruns each study's canonical command, regrades it with the study's
own tests, and compares the **fresh** verdict to the **recorded** one — stamping
the library versions and date the rerun ran under, so "passing" always means
"reproduced today, under these versions," not "passed once, long ago."

It also compares the **baseline run's environment fingerprint** (the `env_id`
committed in each `study.yaml` run entry) against the rerun's. When they differ it
flags **`env_drift`** on that study (and lists the slug under `summary.env_drifted`):
the verdict reproduced, but under a *different* simulator environment — weaker
evidence. Drift is a **warning only** — it never fails the gate; the verdict
reconcile does. (`env_drift` is detection, not reconstruction: `reproduce` runs
against the current environment, it does not rebuild the recorded one.)

It is thin glue over machinery the workbench already has — the canonical-run
runner, the grading kernel, the run-derived verdict with provenance, and the
environment fingerprint — surfaced as one command so every workspace's
reproducibility check is the same code path, not a bespoke per-repo script.

## Verdicts

| reconcile | meaning | gate |
|---|---|---|
| `reproduced` | fresh verdict == recorded verdict | pass |
| `regressed` | recorded was `passing`, fresh run no longer is | **fail** |
| `error` | the rerun or regrade failed | **fail** |
| `changed` | fresh != recorded but not a regression (e.g. was failing, now passes) | pass (warn) |
| `no-baseline` | no recorded verdict to compare against | pass (warn) |

The gate fails (exit 1) on a regression or error. `--strict` fails on any
non-reproduction (`changed` / `no-baseline`) too.

## CLI

```bash
# Reproduce every study in the workspace, write a report + badge.
vwb reproduce --workspace . --out reproduce-report.json --badge reproduce-badge.json

# A subset, or an investigation's members.
vwb reproduce monod_kinetics yeast_dfba --workspace .
vwb reproduce --investigation spatio-flux-test-suite --workspace .

# Force every rerun to a fixed length; be strict about any drift.
vwb reproduce --steps 60 --strict --workspace .
```

The `--badge` file is a [shields.io endpoint](https://shields.io/endpoint)
JSON (`{schemaVersion, label: "reproduces", message: "N/M today", color}`):
green when all reproduce, red on a regression or error, yellow on a change.

## In CI

`.github/workflows/reproduce.yml` in this repo is a reusable `workflow_call`.
A workspace repo calls it from its own thin workflow:

```yaml
name: Reproduce
on:
  push: { branches: [main] }
  workflow_dispatch:
jobs:
  reproduce:
    uses: vivarium-collective/vivarium-workbench/.github/workflows/reproduce.yml@main
    with:
      sync_args: "--all-extras"       # the workspace's own sim-deps
      system_packages: "graphviz"     # apt deps the canonical runners need (e.g. `dot`)
      publish_badge: true              # commit the badge to gh-pages
```

Unlike the static `publish-workbench` render, reproduce must actually run the
studies, so it syncs the workspace **with** its sim-deps and installs
vivarium-workbench into that env. With `publish_badge: true` the badge lands on
`gh-pages` under `reproduce/badge.json`; render it in the workspace README:

```markdown
![reproduces](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/<owner>/<repo>/gh-pages/reproduce/badge.json)
```
