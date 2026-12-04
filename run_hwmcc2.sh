#!/bin/bash
# Extension of run_hwmcc.sh: find walls the first run could not reach.
#   - up to 80 certified-safe designs (the first 40 are the same as before) + 5 unsafe controls
#   - CNFs up to 4M clauses (was 1M) and bounds up to 512 (was 256)
#   - staged by bound (<=16, 32, 64, 128, 256, 512); before each stage, skip instances already
#     run (results/hwmcc.csv is reused, so nothing from the first run is repeated) and bounds
#     above a design's wall (the smallest bound where every solver timed out)
#   - each stage: generate -> solve (Kissat, CaDiCaL, CryptoMiniSat, 300 s) -> DRAT proofs for
#     UNSAT answers that took <= 120 s -> delete the stage's CNFs, so /tmp holds one stage at a time
# Needs the HWMCC'25 archive again (it was deleted to free space); downloads ~92 MB.
# Usage (bash, inside tmux):  bash run_hwmcc2.sh       Several hours; safe to rerun if interrupted.
set -e
cd "$(dirname "$0")"
WORKERS=${WORKERS:-20}
PROOF_TMP=${PROOF_TMP:-/tmp}
PROOF_WORKERS=${PROOF_WORKERS:-4}
WORK=${WORK:-/tmp/$USER-hwmcc2}
DL=${DL:-$HOME/hwmcc25}
MAXCL=${MAXCL:-4000000}
Z=https://zenodo.org/records/17428464/files
mkdir -p "$DL" "$WORK" results
SEL=instances/hwmcc_sel2
if [ ! -f $SEL/selection.jsonl ]; then          # download only for the selection step
  for f in hwmcc25-bitlevel-safety-cert.csv hwmcc25-benchmarks-bitlevel-safety.tar.gz; do
    [ -s "$DL/$f" ] || curl -fL --retry 3 -o "$DL/$f" "$Z/$f?download=1"
  done
  python3 select_hwmcc.py --results "$DL/hwmcc25-bitlevel-safety-cert.csv" \
    --tar "$DL/hwmcc25-benchmarks-bitlevel-safety.tar.gz" --out $SEL --n-safe 80 --n-unsafe 5
  rm -f "$DL/hwmcc25-benchmarks-bitlevel-safety.tar.gz"      # selected designs are extracted; free the space
fi
{ date; hostname; uptime; lscpu | grep "Model name"; } > results_hwmcc2_machine.txt
( while true; do echo "$(date '+%F %T') $(cut -d' ' -f1-3 /proc/loadavg) $(df -h /tmp | tail -1 | awk '{print $4}')"; sleep 120; done ) \
  > results/hwmcc2_load.log 2>&1 &
LOADER=$!
trap "kill $LOADER 2>/dev/null" EXIT
# calibration (resumes: designs calibrated in the first run are not rerun)
if [ ! -f $SEL/kept.jsonl ]; then
  python3 gen_bmc.py --selection $SEL/selection.jsonl --out $WORK/cal --bounds 16 64 --max-clauses 1000000 \
    --results results/hwmcc_cal.csv --configs kissat
  if [ -s $WORK/cal/manifest.jsonl ]; then
    python3 run_bench.py --manifest $WORK/cal/manifest.jsonl --out results/hwmcc_cal.csv \
      --configs kissat --solver-seeds 1 --timeout 60 --workers $WORKERS
  fi
  python3 filter_bmc.py --selection $SEL/selection.jsonl --calibration results/hwmcc_cal.csv --out $SEL/kept.jsonl
  rm -rf $WORK/cal
fi
for B in "1 2 4 8 16" "32" "64" "128" "256" "512"; do
  echo "=== stage: bounds $B ==="
  rm -rf $WORK/stage
  python3 gen_bmc.py --selection $SEL/kept.jsonl --out $WORK/stage --bounds $B --max-clauses $MAXCL \
    --results results/hwmcc.csv --append-manifest results/hwmcc_manifest.jsonl
  if [ -s $WORK/stage/manifest.jsonl ]; then
    python3 run_bench.py --manifest $WORK/stage/manifest.jsonl --out results/hwmcc.csv \
      --configs kissat cadical cms --solver-seeds 1 --timeout 300 --workers $WORKERS
    python3 check_proofs.py --results results/hwmcc.csv --manifest $WORK/stage/manifest.jsonl \
      --out results/hwmcc_proofs.csv --workers $PROOF_WORKERS --tmp "$PROOF_TMP" \
      --min-free-gb 3 --max-proof-gb 2 --max-solve-s 120
  fi
  rm -rf $WORK/stage
done
{ date; uptime; } >> results_hwmcc2_machine.txt
python3 summarize.py results/hwmcc.csv > results/hwmcc_summary.txt
echo "summary written to results/hwmcc_summary.txt"
