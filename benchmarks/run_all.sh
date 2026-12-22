#!/usr/bin/env bash
# Full benchmark sequence on scratch copies. Usage: benchmarks/run_all.sh SCRATCH SCALE DAYS
# SCRATCH must hold r2/ from fetch_lake.py. Every step runs niced, in a 4 GB memory scope.
set -euo pipefail
scratch=$(realpath "$1"); scale=$2; days=$3
lake=$scratch/x$scale; results=$scratch/results; mkdir -p "$results"
windows=24h,7d; [[ $days -ge 30 ]] && windows=24h,7d,30d
# The row-group and unsorted comparisons run at 1x only; heavy 7-day analytics run twice above it.
sizes=122880; areps=3; [[ $scale -eq 1 ]] && sizes=122880,30720; [[ $scale -gt 1 ]] && areps=2
cd "$(dirname "$0")/../backend"
step() {
  systemd-run --user --scope -q -p MemoryMax=4G -p MemorySwapMax=0 \
    nice -n 10 ionice -c2 -n7 uv run python ../benchmarks/"$@"
}
first=$(date -d "2026-12-19 - $((days - 1)) days" +%F)
last7=$(date -d "2026-12-19 - 6 days" +%F)

step build_lake.py hourly "$scratch/r2" "$lake" --days "$days" --scale "$scale"
[[ -n ${SKIP_HOURLY_HISTORY:-} ]] || \
  step bench.py history "$lake" "$results/history.jsonl" --scale "$scale" --windows "$windows"
step build_lake.py hot "$lake" "$lake/hot.duckdb" --hours 12
step bench.py flush "$lake" "$results/flush.jsonl" --scale "$scale" --hot "$lake/hot.duckdb" --reps 7
rm -f "$lake/hot.duckdb"
step bench.py compact "$lake" "$results/compact.jsonl" --scale "$scale" --reps 3 \
  --row-group-sizes "$sizes"
step bench.py analytics "$lake" "$results/analytics.jsonl" --scale "$scale" --layouts hourly \
  --windows 24h,7d --reps "$areps" --ports "$scratch/r2/reference/ports.parquet"
step bench.py ingest "$lake" "$results/ingest.jsonl" --scale "$scale" --reps 7 --threads 2,4

# Daily layouts: 7 days each of two row-group sizes and unsorted, then hourly beyond 7 days goes.
if [[ $scale -eq 1 ]]; then
  step build_lake.py daily "$lake" --layout daily_rg30720 --row-group-size 30720 --days 7
  step build_lake.py daily "$lake" --layout daily_unsorted --unsorted --days 7
fi
step build_lake.py daily "$lake" --layout daily_rg122880 --days "$days" --drop-hourly-before "$last7"
du -sh "$lake"/* > "$results/sizes_x$scale.txt"
step bench.py history "$lake" "$results/history.jsonl" --scale "$scale" --windows "$windows" \
  --layouts daily_rg122880
[[ $scale -ne 1 ]] || step bench.py history "$lake" "$results/history.jsonl" --scale "$scale" \
  --windows 24h,7d --layouts daily_rg30720,daily_unsorted --engines duckdb
step bench.py analytics "$lake" "$results/analytics.jsonl" --scale "$scale" \
  --layouts daily_rg122880 --windows 24h,7d --reps "$areps" --ports "$scratch/r2/reference/ports.parquet"
echo "scale $scale from $first done"
