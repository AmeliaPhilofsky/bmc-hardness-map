#!/usr/bin/env python3
"""Drop trivial BMC benchmarks after a short calibration run.

A safe benchmark is trivial if, at the largest calibrated bound, Kissat finished in
under --min-seconds with fewer than --min-conflicts conflicts: it would never show a
wall within the size limit. Unsafe controls are always kept.

  python3 filter_bmc.py --selection instances/hwmcc_sel/selection.jsonl \\
      --calibration results/hwmcc_cal.csv --out instances/hwmcc_sel/kept.jsonl
"""

import argparse
import collections
import csv
import json


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selection", required=True)
    ap.add_argument("--calibration", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-seconds", type=float, default=1.0)
    ap.add_argument("--min-conflicts", type=int, default=2000)
    args = ap.parse_args()

    last = {}
    for r in csv.DictReader(open(args.calibration)):
        if r["config"] != "kissat":
            continue
        slug = r["instance"].rsplit("_k", 1)[0][3:]
        k = int(r["bound"])
        if slug not in last or k > last[slug][0]:
            last[slug] = (k, r)
    kept = dropped = 0
    why = collections.Counter()
    with open(args.out, "w") as out:
        for line in open(args.selection):
            if not line.strip():
                continue
            s = json.loads(line)
            if s["status"] != "SAFE":
                out.write(line)
                kept += 1
                continue
            if s["slug"] not in last:
                why["no calibration run (too large even at the smallest bound)"] += 1
                dropped += 1
                continue
            k, r = last[s["slug"]]
            hard = r["verdict"] != "UNSAT" or float(r["wall_s"]) >= args.min_seconds or \
                int(r["conflicts"] or 0) >= args.min_conflicts
            if hard:
                s["calibration"] = {"bound": k, "verdict": r["verdict"], "wall_s": float(r["wall_s"]),
                                    "conflicts": r["conflicts"]}
                out.write(json.dumps(s) + "\n")
                kept += 1
            else:
                why["trivial: solved at bound %d in < %.0f s with < %d conflicts" % (
                    k, args.min_seconds, args.min_conflicts)] += 1
                dropped += 1
    print("kept %d benchmarks, dropped %d" % (kept, dropped))
    for w, c in why.items():
        print("  dropped %d: %s" % (c, w))


if __name__ == "__main__":
    main()
