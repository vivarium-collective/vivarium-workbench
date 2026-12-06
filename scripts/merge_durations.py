#!/usr/bin/env python3
"""Merge the per-shard `.test_durations` files into one.

The `refresh test durations` workflow measures the suite in four parallel shards
(see `.github/workflows/test-durations.yml` and `scripts/pytest_gate.sh
--store-durations`). Each shard records only the tests it ran, serially, to its
own file. The shards are disjoint, so the full `.test_durations` is just the union
of the four maps.

Usage:
    merge_durations.py OUT IN [IN ...]

Writes OUT as JSON sorted by test id (stable diffs). Errors loudly if an input is
missing/empty or if two shards claim the same test (that would mean the split
overlapped — a real bug, not something to silently paper over).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    out_path = Path(argv[1])
    in_paths = [Path(p) for p in argv[2:]]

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
