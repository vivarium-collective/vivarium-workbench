# Runner page database

catalog/<short>    written by Claude (owner only)
  id: "<pkg>.composites.<short>"   short: "<short>"   workspace: "<name>"
  description: str
  parameters: {name: {type: "float", default: number}}   <- from viva-local list_composites

requests/<id>      written by visitors (queue) and Claude (results)
  composite, short, params {name: value overrides}, steps, requested_at (ms)
  status: queued -> running -> done | failed
  run_id, source: "viva-local", error (failed only)
  summary: {observable: {max, t_at_max, min, last}}      (one entry per observable)
  result: {time: [...], series: {observable: [...]}}      (<= ~101 points per series)

The runner page is workspace-agnostic: the chart overlays every numeric series in
`result.series` (one colour per observable name), the x axis is `result.time`, and
the summary is computed per observable. No composite-specific observable names are
baked into the page — they come from whatever the composite emits.
