#!/bin/bash
# SAT vs UNSAT at every XOR density, on the same circuits.
# Each circuit (MUX/XOR3, 24 gates per input, window = 2 x inputs, XOR 0-100%) gets
#   - its SAT instance: the planted preimage, as in the XOR study, and
#   - its UNSAT twin: the same question with the fewest target bits flipped so that no
#     input reaches it, proven by simulating all 2^inputs inputs.
# Sizes 12, 16, 20, 24 inputs (the exhaustive proof limits this to <= 24), 5 circuits each,
# Kissat, CaDiCaL, CryptoMiniSat + Gauss, 1 solver seed, 300 s, then DRAT proofs.
# About 435 instances, 1,300 runs; worst case ~1.5 h.
# Usage (bash, inside tmux):  bash run_twin.sh
set -e
cd "$(dirname "$0")"
WORKERS=${WORKERS:-20}
PROOF_TMP=${PROOF_TMP:-/tmp}
PROOF_WORKERS=${PROOF_WORKERS:-4}
d=instances/twin
[ -f $d/manifest.jsonl ] || python3 gen_xor.py --out $d --inputs 12 16 20 24 --gates-per-input 24 \
  --xor-pcts 0 10 20 30 40 50 60 70 80 90 100 --seeds 5 --unsat-twin
{ date; hostname; uptime; lscpu | grep "Model name"; } > results_twin_machine.txt
( while true; do echo "$(date '+%F %T') $(cut -d' ' -f1-3 /proc/loadavg)"; sleep 120; done ) \
  > results/twin_load.log 2>&1 &
LOADER=$!
trap "kill $LOADER 2>/dev/null" EXIT
python3 run_bench.py --manifest $d/manifest.jsonl --out results/twin.csv \
  --configs kissat cadical cms_gauss_xnat --solver-seeds 1 --timeout 300 --workers $WORKERS
python3 check_proofs.py --results results/twin.csv --manifest $d/manifest.jsonl \
  --out results/twin_proofs.csv --workers $PROOF_WORKERS --tmp "$PROOF_TMP" --min-free-gb 3 --max-proof-gb 2
{ date; uptime; } >> results_twin_machine.txt
python3 summarize.py results/twin.csv > results/twin_summary.txt
echo "summary written to results/twin_summary.txt"
