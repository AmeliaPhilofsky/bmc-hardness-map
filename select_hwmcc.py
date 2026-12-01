#!/usr/bin/env python3
"""Pick real BMC benchmarks from HWMCC'25 (bit-level safety track).

A benchmark is SAFE if at least one model checker returned unsat with a checked
certificate and none returned sat; UNSAFE if one returned sat (counterexample
checked) and none returned unsat. For a safe benchmark, BMC is unsatisfiable at
every bound k. A few unsafe ones are kept as controls: there BMC becomes satisfiable
once k reaches the counterexample length, and every counterexample our unroller
produces must re-simulate to a bad state.

Each candidate is read straight from the archive; only the cone of influence of
its property counts towards size. Kept: --min-latches <= COI latches, COI AND gates
<= --max-ands, at least one COI input, at most --per-family per design family.

  python3 select_hwmcc.py --results hwmcc25-bitlevel-safety-cert.csv \\
      --tar hwmcc25-benchmarks-bitlevel-safety.tar.gz --out instances/hwmcc_sel
writes <out>/aig/<slug>.aig and <out>/selection.jsonl.
"""

import argparse
import collections
import csv
import gzip
import json
import os
import random
import re
import tarfile

from bmc_aig import Aig


def classify(paths):
    res = collections.defaultdict(lambda: {"sat": [], "unsat": []})
    for p in paths:
        with open(p, newline="") as f:
            for row in csv.reader(f):
                if len(row) < 4 or row[0].lower() in ("benchmark", "name"):
                    continue
                bench, solver, result = row[0].strip(), row[1].strip(), row[2].strip().lower()
                try:
                    t = float(row[3])
                except ValueError:
                    t = None
                if result in ("sat", "unsat"):
                    res[bench][result].append((t, solver))
    status = {}
    for b, r in res.items():
        if r["unsat"] and not r["sat"]:
            status[b] = ("SAFE", min(t for t, _ in r["unsat"] if t is not None) if any(t is not None for t, _ in r["unsat"]) else None, len(r["unsat"]))
        elif r["sat"] and not r["unsat"]:
            status[b] = ("UNSAFE", min(t for t, _ in r["sat"] if t is not None) if any(t is not None for t, _ in r["sat"]) else None, len(r["sat"]))
    return status


def family_of(bench):
    parts = bench.split("/")
    return "/".join(parts[:3]) if len(parts) > 3 else "/".join(parts[:-1])


def slug_of(bench):
    s = re.sub(r"\.aig(\.gz)?$", "", bench)
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[-80:]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", nargs="+", required=True, help="HWMCC'25 bit-level safety CSV(s)")
    ap.add_argument("--tar", required=True, help="hwmcc25-benchmarks-bitlevel-safety.tar.gz")
    ap.add_argument("--out", required=True)
    ap.add_argument("--n-safe", type=int, default=40)
    ap.add_argument("--n-unsafe", type=int, default=5)
    ap.add_argument("--per-family", type=int, default=3)
    ap.add_argument("--min-latches", type=int, default=8)
    ap.add_argument("--max-ands", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--xor-bins", type=float, nargs="+", default=[0.0, 0.05, 0.2, 0.4, 0.6, 1.01],
                    help="edges of XOR-share bins (share of AND gates inside XOR patterns); safe "
                         "designs are spread evenly over the bins so every XOR density is covered")
    args = ap.parse_args()

    status = classify(args.results)
    print("results: %d safe, %d unsafe benchmarks" % (
        sum(1 for s in status.values() if s[0] == "SAFE"), sum(1 for s in status.values() if s[0] == "UNSAFE")))
    os.makedirs(os.path.join(args.out, "aig"), exist_ok=True)

    cands = []
    seen = 0
    with tarfile.open(args.tar, "r:*") as tf:
        for m in tf:
            if not m.isfile() or not re.search(r"\.aig(\.gz)?$", m.name):
                continue
            parts = m.name.split("/")
            bench = None
            for i in range(len(parts)):
                tail = "/".join(parts[i:])
                if tail in status:
                    bench = tail
                    break
            if bench is None:
                continue
            seen += 1
            data = tf.extractfile(m).read()
            if m.name.endswith(".gz"):
                data = gzip.decompress(data)
            try:
                a = Aig.parse(data)
                st = a.stats()
            except Exception as e:      # unreadable or unsupported: skip, say why
                print("skip %s: %s" % (bench, e))
                continue
            st.update({"benchmark": bench, "family": family_of(bench), "status": status[bench][0],
                       "mc_time_s": status[bench][1], "n_checkers": status[bench][2]})
            if st["coi_latches"] < args.min_latches or st["coi_ands"] > args.max_ands or st["coi_inputs"] < 1:
                continue
            st["_data"] = data
            cands.append(st)
    print("read %d benchmarks from the archive, %d within size limits" % (seen, len(cands)))

    rng = random.Random(args.seed)
    rng.shuffle(cands)
    edges = args.xor_bins
    def bin_of(c):
        for i in range(len(edges) - 1):
            if edges[i] <= c["xor_frac"] < edges[i + 1]:
                return i
        return len(edges) - 2
    safe = [c for c in cands if c["status"] == "SAFE"]
    by_bin = collections.defaultdict(list)
    for c in safe:
        by_bin[bin_of(c)].append(c)
    print("safe designs within size limits per XOR-share bin: " + ", ".join(
        "%.2f-%.2f: %d" % (edges[i], min(edges[i + 1], 1.0), len(by_bin[i])) for i in range(len(edges) - 1)))
    chosen, per = [], collections.Counter()
    # round-robin over bins, so sparse bins (usually the XOR-heavy ones) are fully used
    n = 0
    while n < args.n_safe:
        progress = False
        for i in range(len(edges) - 1):
            while by_bin[i]:
                c = by_bin[i].pop(0)
                if per[c["family"]] < args.per_family:
                    per[c["family"]] += 1
                    chosen.append(c)
                    n += 1
                    progress = True
                    break
            if n >= args.n_safe:
                break
        if not progress:
            break
    m = 0
    for c in (c for c in cands if c["status"] == "UNSAFE"):
        if m >= args.n_unsafe:
            break
        if per[c["family"]] < args.per_family:
            per[c["family"]] += 1
            chosen.append(c)
            m += 1
    with open(os.path.join(args.out, "selection.jsonl"), "w") as f:
        for c in chosen:
            slug = slug_of(c["benchmark"])
            path = os.path.abspath(os.path.join(args.out, "aig", slug + ".aig"))
            with open(path, "wb") as g:
                g.write(c.pop("_data"))
            c["slug"], c["aig_path"] = slug, path
            f.write(json.dumps(c) + "\n")
    fams = collections.Counter(c["family"] for c in chosen)
    sel_bins = collections.Counter(bin_of(c) for c in chosen if c["status"] == "SAFE")
    print("selected safe designs per XOR-share bin: " + ", ".join(
        "%.2f-%.2f: %d" % (edges[i], min(edges[i + 1], 1.0), sel_bins[i]) for i in range(len(edges) - 1)))
    print("selected %d safe and %d unsafe benchmarks from %d families -> %s"
          % (sum(c["status"] == "SAFE" for c in chosen), sum(c["status"] == "UNSAFE" for c in chosen),
             len(fams), os.path.join(args.out, "selection.jsonl")))


if __name__ == "__main__":
    main()
