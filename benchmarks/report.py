"""Print the benchmark results (JSON lines from bench.py) as one Markdown table per workload."""

import json
import sys
from collections import defaultdict
from pathlib import Path

KEYS = {
    "history": ("layout", "window", "vessel", "engine", "threads"),
    "flush": ("engine", "threads"),
    "recheck": ("engine", "threads"),
    "compact": ("row_group_size", "engine", "threads"),
    "analytics": ("layout", "window", "engine", "threads"),
    "ingest_rows": ("rows", "method", "threads"),
    "ingest_file": ("format", "engine", "threads"),
    "remote": ("layout", "window", "vessel", "threads"),
}


def main(paths: list[Path]) -> None:
    tables = defaultdict(list)
    for path in paths:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            tables[row["kind"]].append(row)
    for kind, rows in tables.items():
        keys = KEYS[kind]
        print(f"\n### {kind}\n")
        print("| " + " | ".join((*keys, "scale", "median s", "p95 s", "CPU s", "peak RSS MB"))
              + " |")
        print("|" + "---|" * (len(keys) + 5))
        for row in sorted(rows, key=lambda r: tuple(str(r.get(k)) for k in (*keys, "scale"))):
            if row.get("failed"):
                print("| " + " | ".join(str(row.get(k)) for k in keys)
                      + f" | {row['scale']}x | failed ({row['failed']}) | | | |")
                continue
            print("| " + " | ".join(str(row.get(k)) for k in keys)
                  + f" | {row['scale']}x | {row['wall']['median']:.3f} | {row['wall']['p95']:.3f}"
                  f" | {row['cpu']['median']:.2f} | {row['peak_rss_mb']:.0f} |")


if __name__ == "__main__":
    main([Path(arg) for arg in sys.argv[1:]])
