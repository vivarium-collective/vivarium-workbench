# compose-api's runner, as deployed

`runner.py` is compose-api's own entry point for a composed environment's image, copied unchanged from
[biosimulations/compose-api](https://github.com/biosimulations/compose-api) at tag `0.7.116`
(commit `53db7d610117b81df7d9d248841ba760f8a25aef`), path `compose_api/environments/runner.py`.

- sha256 `47f449145ec7671eca650c09b00571922b784374b11db287618af50727b27922`
- fetched 2026-12-01 with
  `gh api "repos/biosimulations/compose-api/contents/compose_api/environments/runner.py?ref=0.7.116" -H 'Accept: application/vnd.github.raw'`

Its `apply_environment` is what applies a run document's top-level `environment` (a run's settings,
`vivarium_workbench/lib/run_environment.py`) on the cluster. `tests/test_backend_dispatch_compose.py` runs the
document the workbench sends through it, so the test's oracle is compose-api's code, not a restatement of it. The file
imports only the standard library at module level, and it runs nothing on import.

To refresh it for a newer compose-api: fetch the same path at the new tag, update the tag, commit and sha256 above,
and run `uv run pytest tests/test_backend_dispatch_compose.py -k settings`.
