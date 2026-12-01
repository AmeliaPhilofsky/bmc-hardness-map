#!/usr/bin/env python3
"""Unroll selected HWMCC benchmarks to BMC CNFs at a series of bounds.

For each benchmark in a selection file (select_hwmcc.py) and each bound k, writes
<out>/<name>/tseitin.cnf and inst.json and one manifest line. Bounds stop for a
benchmark once the CNF would exceed --max-clauses. Safe benchmarks have expected
answer UNSAT at every k; unsafe controls have expected ANY (either answer is fine,
but every counterexample must re-simulate to a bad state).

  python3 gen_bmc.py --selection instances/hwmcc_sel/selection.jsonl \\
      --out instances/hwmcc_main --bounds 1 2 4 8 16 32 64 128 256
"""

import argparse
import json
import os

import circuits as C
from bmc_aig import Aig


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selection", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bounds", type=int, nargs="+", default=[1, 2, 4, 8, 16, 32, 64, 128, 256])
    ap.add_argument("--max-clauses", type=int, default=3000000)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    man_path = os.path.join(args.out, "manifest.jsonl")
    n = 0
    with open(man_path + ".part", "w") as man:
        for line in open(args.selection):
            if not line.strip():
                continue
            s = json.loads(line)
            a = Aig.read(s["aig_path"])
            per_frame = 3 * s["coi_ands"] + 4 * (s["bad"] + s["constraints"]) + s["coi_inputs"]
            for k in sorted(args.bounds):
                if per_frame * (k + 1) > args.max_clauses:
                    break
                nv, cls, info = a.bmc_cnf(k)
                if len(cls) > args.max_clauses:
                    break
                name = "hw_%s_k%03d" % (s["slug"], k)
                d = os.path.join(args.out, name)
                os.makedirs(d, exist_ok=True)
                C.write_dimacs(os.path.join(d, "tseitin.cnf"), nv, cls, [],
                               comments=[name, s["benchmark"], "HWMCC'25 %s, BMC bound %d" % (s["status"], k)])
                rec = {
                    "name": name, "dir": os.path.abspath(d), "family": "bmc",
                    "benchmark": s["benchmark"], "bench_family": s["family"], "aig_path": s["aig_path"],
                    "hwmcc_status": s["status"], "mc_time_s": s["mc_time_s"],
                    "expected": "UNSAT" if s["status"] == "SAFE" else "ANY",
                    "inputs": s["coi_inputs"], "gates": s["coi_ands"], "regs": s["coi_latches"],
                    "bound": k, "free_bits": s["coi_inputs"] * (k + 1) + s["uninit_latches"],
                    "constraints": s["constraints"], "model_vars": nv,
                    "xor_frac": s.get("xor_frac"), "mux_frac": s.get("mux_frac"),
                    "xor_pct": 0, "n_xor": 0, "seed": 0, "window": 0, "depth": 0, "degenerate": False,
                    "cnf": {"tseitin": {"vars": nv, "clauses": len(cls), "xor_clauses": 0}},
                }
                with open(os.path.join(d, "inst.json"), "w") as f:
                    json.dump(rec, f)
                man.write(json.dumps(rec) + "\n")
                n += 1
    os.replace(man_path + ".part", man_path)
    print("wrote %d BMC instances to %s" % (n, man_path))


if __name__ == "__main__":
    main()
