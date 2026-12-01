#!/bin/bash
# Real BMC unsatisfiable problems: HWMCC'25 bit-level safety benchmarks certified SAFE,
# unrolled to growing bounds k (BMC is UNSAT at every k), plus a few UNSAFE controls.
#   1. download the HWMCC'25 results and the bit-level safety benchmarks (~92 MB)
#   2. select certified-safe designs of manageable size, at most 3 per family
#   3. calibrate: Kissat, 60 s, bounds 16 and 64; drop designs that stay trivial
#   4. main run: bounds 1..256 (each CNF capped at 1M clauses), Kissat, CaDiCaL,
#      CryptoMiniSat, 300 s, then DRAT proofs for Kissat/CaDiCaL UNSAT answers.
# The wall for each design is the bound where it stops being solved within 300 s.
# CNF files go to $WORK (default /tmp/$USER-hwmcc, ~1 GB); results stay in results/.
# Usage (bash, inside tmux):  bash run_hwmcc.sh       Worst case about 2-3 h.
set -e
cd "$(dirname "$0")"
WORKERS=${WORKERS:-20}
PROOF_TMP=${PROOF_TMP:-/tmp}
PROOF_WORKERS=${PROOF_WORKERS:-4}
WORK=${WORK:-/tmp/$USER-hwmcc}
DL=${DL:-$HOME/hwmcc25}
Z=https://zenodo.org/records/17428464/files
mkdir -p "$DL" "$WORK" results
for f in hwmcc25-bitlevel-safety-cert.csv hwmcc25-bitlevel-safety.csv hwmcc25-benchmarks-bitlevel-safety.tar.gz; do
  [ -s "$DL/$f" ] || curl -fL --retry 3 -o "$DL/$f" "$Z/$f?download=1"
done
SEL=instances/hwmcc_sel
[ -f $SEL/selection.jsonl ] || python3 select_hwmcc.py --results "$DL/hwmcc25-bitlevel-safety-cert.csv" \
  --tar "$DL/hwmcc25-benchmarks-bitlevel-safety.tar.gz" --out $SEL --n-safe 40 --n-unsafe 5
{ date; hostname; uptime; lscpu | grep "Model name"; } > results_hwmcc_machine.txt
( while true; do echo "$(date '+%F %T') $(cut -d' ' -f1-3 /proc/loadavg)"; sleep 120; done ) \
  > results/hwmcc_load.log 2>&1 &
LOADER=$!
trap "kill $LOADER 2>/dev/null" EXIT
# calibration
[ -f $WORK/cal/manifest.jsonl ] || python3 gen_bmc.py --selection $SEL/selection.jsonl --out $WORK/cal \
  --bounds 16 64 --max-clauses 1000000
python3 run_bench.py --manifest $WORK/cal/manifest.jsonl --out results/hwmcc_cal.csv \
  --configs kissat --solver-seeds 1 --timeout 60 --workers $WORKERS
python3 filter_bmc.py --selection $SEL/selection.jsonl --calibration results/hwmcc_cal.csv --out $SEL/kept.jsonl
# main run
[ -f $WORK/main/manifest.jsonl ] || python3 gen_bmc.py --selection $SEL/kept.jsonl --out $WORK/main \
  --bounds 1 2 4 8 16 32 64 128 256 --max-clauses 1000000
cp $WORK/main/manifest.jsonl results/hwmcc_manifest.jsonl
python3 run_bench.py --manifest $WORK/main/manifest.jsonl --out results/hwmcc.csv \
  --configs kissat cadical cms --solver-seeds 1 --timeout 300 --workers $WORKERS
python3 check_proofs.py --results results/hwmcc.csv --manifest $WORK/main/manifest.jsonl \
  --out results/hwmcc_proofs.csv --workers $PROOF_WORKERS --tmp "$PROOF_TMP" --min-free-gb 3 --max-proof-gb 2
{ date; uptime; } >> results_hwmcc_machine.txt
python3 summarize.py results/hwmcc.csv > results/hwmcc_summary.txt
echo "summary written to results/hwmcc_summary.txt"
