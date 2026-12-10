# Composition accuracy — why a coupled composite is only first-order per interval

A short note on a subtlety that bites anyone building a believable ODE model out
of several [process-bigraph](https://github.com/vivarium-collective/process-bigraph)
processes: **a process can be as accurate as it likes inside its own `update`,
but the moment two or more processes write the same store, the *combined* result
behaves like one first-order (forward-Euler) step per interval.**

## The mechanism

When you run a composite, process-bigraph advances the schedule one interval at a
time. For each process due at that step it calls `update(state, interval)`, which
returns a *delta* for its output ports. When several processes write the **same
store** in the same advance, the engine applies their deltas **side by side** —
it sums the per-interval changes into the store once per interval — using the
store type's `apply` law (for a `float`, plain addition).

The key point is *when* the processes see each other: they don't, within an
interval. Every process computes its delta from the **same** start-of-interval
state, and the engine adds the results afterward. So for a store `S` driven by
processes with right-hand sides `f₁, f₂, …`:

```
S(t + Δt) = S(t) + Δt · f₁(S(t)) + Δt · f₂(S(t)) + …
          = S(t) + Δt · Σ fᵢ(S(t))
```

That is exactly one explicit-Euler step of the *combined* system `dS/dt = Σ fᵢ`,
taken at the composite interval `Δt`. Each process integrating its own term
perfectly across `Δt` does **not** help — the coupling error lives in the
summation between processes, not inside any one process. The combined trajectory
carries `O(Δt)` error per step and can drift off a shared fixed point.

A measured example (field test, rec #6): a coupled **logistic** composite — two
processes writing one population store — landed about **1% off its exact fixed
point at interval `0.1`**, purely from this per-interval coupling, even though
each process's own math was exact.

## What to do about it

For tightly coupled ODEs where accuracy matters, pick one:

- **Use a smaller composite interval.** The coupling error is `O(Δt)`; halving
  `Δt` roughly halves it. Cheapest fix, and often enough.
- **Integrate the combined right-hand side in one step.** Put the coupled
  equations behind a *single* Step/Process that owns the whole RHS and integrates
  it accurately across the interval (e.g. RK4 sub-steps no larger than a
  `max_substep` config), returning one delta. This removes the between-process
  summation entirely because there is only one process. The smoke scaffold's
  `LotkaVolterraProcess` (`vivarium_workbench/lib/smoke.py`) is the worked
  example of this shape: predator and prey are coupled inside one process and
  RK4-integrated across each `0.1` interval, so its orbits stay closed for any
  run length.

A rule of thumb: **coupling that must stay accurate belongs inside one process;
composition across processes is for coupling that tolerates a first-order
hand-off each interval** (most multi-timescale biology, where the composite
interval is already far below the dynamics of interest).

## Scope — this is a modeling note, not a framework bug

Side-by-side summation of same-store updates is the defined, intended semantics
of process-bigraph composition, not a defect, and the Workbench does not override
it. This note exists so model authors recognize the accuracy ceiling and reach
for the smaller interval or single-process integrator deliberately. The authoring
scaffold a new process starts from (`vwb` "new process") carries the same warning
inline: its one-line `rate * level * interval` body is a first-order demo, not a
reference integrator.

## See also

- [process-bigraph](https://github.com/vivarium-collective/process-bigraph) — the
  engine that owns the `update` → delta → `apply` composition semantics described
  here.
- [studies-and-investigations.md](studies-and-investigations.md) — how Workbench
  studies/investigations lower to runnable process-bigraph composites.
- `vivarium_workbench/lib/smoke.py` — `LotkaVolterraProcess`, the single-process
  RK4 integrator that avoids the coupling error for a believable starter model.
