# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Source coverage study, step 4: the region table (personal tier / full stream / satellite or other).

    uv run sealanelog_source_table.py <source_coverage_stats.json>   # prints the markdown table
"""
import json
import sys


def grade(x, hi=0.6, lo=0.2):
    return "covered" if x >= hi else "partly covered" if x >= lo else "not covered"


def main() -> None:
    d = json.load(open(sys.argv[1]))
    print("| Region | Personal tier today (our boxes + Nordic feeds) | Full stream of the same source (fixed network now) | With satellite or another source |")
    print("| --- | --- | --- | --- |")
    for r in d["regions"]:
        if r["evidence_cells"] < 20:
            print(f"| {r['region']} | box almost silent, 469 positions | unknown: too few traffic-evidence cells | unknown |")
            continue
        ours, pub, ended = r["ev_received_by_us"], r["ev_published_now"], r["ev_only_ended_feeds"]
        unk, dark = r["ev_no_cell_and_near_coast"], r["ev_beyond_terrestrial"]
        c1 = f"{grade(ours)} ({ours * 100:.0f}%)"
        c2 = f"{grade(pub)} ({pub * 100:.0f}%)" + (f"; {ended * 100:.0f}% only via ended feeds" if ended >= 0.05 else "") + \
            (f"; unknown {unk * 100:.0f}%" if unk >= 0.25 else "")
        c3 = (f"{dark * 100:.0f}% of traffic evidence is beyond shore range: satellite only, coverage claim unverified" if dark >= 0.4
              else f"shore range covers most; {dark * 100:.0f}% beyond it (satellite)")
        print(f"| {r['region']} | {c1} | {c2} | {c3} |")


if __name__ == "__main__":
    main()
