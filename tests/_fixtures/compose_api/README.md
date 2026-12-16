# compose-api fixtures: real artifacts, not hand-written

Each file was produced by the real system, recorded on 2026-10-22, so the tests that read them check the
workbench against what compose-api and its runners actually produce.

| File | What it is | How it was made |
|---|---|---|
| `particle_diffusion.pbg` | viva-pde-particle's `particle_diffusion` composite (`n_particles=200`) as the compose mode exports it: `local:<module>.<Class>` addresses and a `user_emitter` recording `particle_totals` | `export_composite_pbg(..., address_form="registry", document_hook=inject_emitter_for_declared_paths)` run inside the environment's own image, `ghcr.io/vivarium-collective/viva-pde-particle-compose@sha256:7ada6256…`, on viva-pde-particle `65f9a62` |
| `results_particle_diffusion.zip` | that document's results, as compose-api's job zips them | `python -m viva_pde_particle.compose_runner run particle_diffusion.pbg -o output -n 0.05` in the same image, then `cd output && zip -r ../results.zip ./*` (the job script's command) |
| `results_4706_no_emitter.zip` | the `.pber` of production simulation 4706, a pilot run whose document had no emitter: `{}` | its one `.pber` member copied byte for byte from `GET /results/simulation/results/file?simulation_id=4706` |
| `results_12966_cancelled.pber` | production simulation 12966's results file: mash-f3ae3f0e91@3, compose-api 0.7.109, cancelled about seven minutes into a 3000 s run; 1,721 states, t = 0 to 1720, sha256 `ae45d547…`. compose-api kept no `results.zip` for it | `GET /datasets/c8120c16-68f6-4cf8-b7be-4fa66dbbef91/content` on 2026-11-25, saved byte for byte |
| `datasets_12966_cancelled.json` | that run's datasets: its input, `job.out` and the results file (kind `results`) | `compose-api -o json datasets list --sim 12966` (compose-api-client 0.7.109) on 2026-11-25, saved as printed |
| `datasets_14361_batch.json` | the 25 datasets of production simulation 14361, a batch run (one seed, one 60 s generation) that wrote a parquet store: paths, kinds, sizes and sha256 as listed | `GET /datasets?simulation_id=14361&limit=1000` on 2026-12-16, each row as the client's `to_dict()` |
| `workflow_config_14361.json` | that run's record of what the batch ran | its `output/batch_baseline/workflow_config.json` dataset, saved byte for byte on 2026-12-16 |
| `viva-pde-particle.manifest.json` | the environment's interface manifest | `GET https://compose.cam.uchc.edu/registry/environments/viva-pde-particle/manifest` (0.7.33) |
| `environments.json`, `entries.json` | the registry's environments and entries | `GET /registry/environments`, `GET /registry/entries` on the same deployment |
| `environments_0.7.76.json`, `entries_0.7.76.json` | the same two lists as production served them on 2026-10-30 (0.7.76): 62 entries, 4 environments (two of them mash-ups), and `viva-basic-processes`, an entry at level `tested`, pinned by commit (its `source` links `…/tree/<commit>`), that no environment bundles | `GET https://compose.cam.uchc.edu/registry/environments`, `GET https://compose.cam.uchc.edu/registry/entries`, saved byte for byte. The inferred-environment tests read these; the older pair is kept for the tests written against it |
| `tyssue_anisotropic.export_no_readouts.pbg`, `tyssue_anisotropic.export_with_readouts.pbg` | vivarium-tyssue's `anisotropic` composite (study `anisotropic-tension`) exported by the workbench for compose-api, recorded 2026-12-16: the first with the study declaring no observables (its own `DataFrameParquetEmitter` is the only emitter; compose-api's pre-flight refused it: that module is under no registry entry), the second with the study declaring the mesh tables as observables, which is the document compose-api accepted and ran (production simulations 14390 to 14394, all completed) | `export_document` of the 0.6.29 workbench on the study's own composite, saved as exported (`.pbg`: the exporter's JSON) |

`../../_contracts/compose_api_openapi_0.7.133.json` is the `openapi.json` shipped in the locked `compose-api-client`
(PyPI `compose-api-client` 0.7.133; production, at 0.7.133 on 2026-12-16, serves the same spec apart from compose-api's
`format: binary` rewrite of its upload fields); `test_backend_dispatch_compose.py` fails when the two differ.

The registry files above are the 2026-10-22 captures, kept as they are. On 2026-10-29 the live registry (0.7.76) had moved:
`viva-pde-particle` has versions 1 to 3 and its default is version 3 (digest `444501fa…`; the captured digest `7ada6256…`
is version 1), and its manifest also lists the engine's emitters. Every class in `particle_diffusion.pbg` is provided
by the live manifest. The old manifest stays useful because it lacks `RAMEmitter`, which keeps the engine-class
carve-out in the preflight under test.
