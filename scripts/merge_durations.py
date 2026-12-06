#!/usr/bin/env python3
"""Merge the per-shard `.test_durations` files into one.

The `refresh test durations` workflow measures the suite in four parallel shards
(see `.github/workflows/test-durations.yml` and `scripts/pytest_gate.sh
--store-durations`). Each shard records only the tests it ran, serially, to its
own file. The shards are disjoint, so the full `.test_durations` is just the union
of the four maps.

Usage:
    merge_durations.py [--expect N] OUT IN [IN ...]

Writes OUT as JSON sorted by test id (stable diffs). Errors loudly if an input is
missing/empty, if two shards claim the same test (that would mean the split
overlapped), or — with --expect N — if the number of inputs isn't exactly N (a
silently-dropped shard would otherwise yield an incomplete file without complaint,
which is the kind of silent gap this whole workflow exists to avoid).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    args = argv[1:]
    expect: int | None = None
    if args and args[0] == "--expect":
        if len(args) < 2 or not args[1].isdigit():
            print("ERROR: --expect needs an integer", file=sys.stderr)
            return 2
        expect = int(args[1])
        args = args[2:]
    if len(args) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    out_path = Path(args[0])
    in_paths = [Path(p) for p in args[1:]]

    if expect is not None and len(in_paths) != expect:
        print(
            f"ERROR: expected {expect} shard file(s) but got {len(in_paths)} "
            f"({', '.join(str(p) for p in in_paths)}) — a shard is missing; "
            f"the merged durations would be incomplete.",
            file=sys.stderr,
        )
        return 1

    merged: dict[str, float] = {}
    for p in in_paths:
        if not p.is_file():
            print(f"ERROR: input not found: {p}", file=sys.stderr)
            return 1
        try:
            data = json.loads(p.read_text())
        except json.JSONDecodeError as e:
            print(f"ERROR: {p} is not valid JSON: {e}", file=sys.stderr)
            return 1
        if not isinstance(data, dict) or not data:
            print(f"ERROR: {p} is empty or not a durations map", file=sys.stderr)
            return 1
        overlap = merged.keys() & data.keys()
        if overlap:
            sample = ", ".join(sorted(overlap)[:3])
            print(
                f"ERROR: {len(overlap)} test(s) measured by more than one shard "
                f"(e.g. {sample}) — the shard split overlapped.",
                file=sys.stderr,
            )
            return 1
        merged.update(data)

    if not merged:
        print("ERROR: nothing to merge (all inputs empty)", file=sys.stderr)
        return 1

    # indent=4 matches pytest-split's committed `.test_durations` style, so the
    # refresh PR's diff is value changes + added/removed tests, not reformatting.
    out_path.write_text(
        json.dumps({k: merged[k] for k in sorted(merged)}, indent=4) + "\n"
    )
    print(f"merged {len(in_paths)} shard file(s) -> {out_path} ({len(merged)} tests)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
