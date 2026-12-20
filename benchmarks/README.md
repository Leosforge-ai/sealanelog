# Lake benchmarks

Benchmarks for reads and processing as the AIS volume grows. They compare DuckDB threads, hourly
against daily compacted Bronze files, and DuckDB SQL against Polars lazy scans. They run only on
scratch copies, never on the production DuckDB file, R2 bucket or `lake_watermarks`.

1. `fetch_lake.py SCRATCH` downloads the Bronze hourly partitions and the reference tables from
   R2. It only reads the bucket.
2. `run_all.sh SCRATCH SCALE DAYS` builds a synthetic lake and runs every workload on it. The lake
   repeats real days with shifted timestamps, and `SCALE` copies of each position with shifted
   MMSIs. Each step runs niced, inside a 4 GB systemd memory scope. A watchdog stops a run if
   MemAvailable falls below 4 GB.
3. `remote.py SCRATCH OUT` times the same single-vessel read straight from the R2 hourly files,
   with a cold and a warm connection.
4. `report.py results/*.jsonl` prints one Markdown table per workload.

Run each command from `backend/` with `PYTHONPATH=.:../benchmarks` and delete the scratch folder
afterwards.
