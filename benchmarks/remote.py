"""Single-vessel history read straight from the production R2 hourly partitions (read-only).

Local copies show CPU cost; this shows what R2 adds per file. "cold" opens a new connection per
run (empty external file cache), "warm" reuses one, as the API does. The DuckDB file is a
throwaway in the scratch folder and the R2 secret comes from Settings, never printed.

    cd backend && PYTHONPATH=.:../benchmarks uv run python ../benchmarks/remote.py SCRATCH OUT
"""

import json
import resource
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from common import api_rss_mb, available_gb, summary, watchdog

from app.config import Settings
from app.db.connection import connect

END = datetime(2026, 12, 20)
WINDOWS = {"24h": 1, "6d": 6}
VESSELS = {"oscar_wilde": 209479000, "busy": 230035990}


def main(scratch: Path, results: Path) -> None:
    watchdog()
    settings = Settings(duckdb_path=scratch / "remote.duckdb")
    if not settings.r2_enabled:
        raise SystemExit("R2 is not configured")
    base = f"r2://{settings.r2_bucket}/ais"
    sql = """
        SELECT DISTINCT * FROM (
            SELECT ts, latitude, longitude, sog_knots, nav_status
            FROM read_parquet(?, hive_partitioning = true)
            WHERE dt BETWEEN ? AND ? AND mmsi = ? AND ts >= ? AND ts < ?
        ) ORDER BY ts, longitude, latitude, sog_knots, nav_status
    """
    for window, days in WINDOWS.items():
        start = END - timedelta(days=days)
        files = [f"{base}/dt={start + timedelta(hours=h):%Y-%m-%d}/"
                 f"hour={start + timedelta(hours=h):%H}.parquet" for h in range(24 * days)]
        for vessel, mmsi in VESSELS.items():
            for threads in (2, 4, 8):
                for mode in ("cold", "warm"):
                    params = [files, start.date(), END.date(), mmsi, start, END]
                    db, walls, cpus = connect(settings), [], []
                    db.execute(f"SET threads = {threads}")
                    db.execute(sql, params).fetchall()  # warm-up, not timed
                    for _ in range(7):
                        if mode == "cold":
                            db.close()
                            db = connect(settings)
                            db.execute(f"SET threads = {threads}")
                        cpu, wall = time.process_time(), time.perf_counter()
                        count = len(db.execute(sql, params).fetchall())
                        walls.append(time.perf_counter() - wall)
                        cpus.append(time.process_time() - cpu)
                    db.close()
                    measured = {"walls": walls, "cpus": cpus, "result": count,
                                "peak_rss_mb": resource.getrusage(
                                    resource.RUSAGE_SELF).ru_maxrss / 1024}
                    row = {"kind": "remote", "scale": 1, "layout": f"r2-hourly-{mode}",
                           "window": window, "vessel": vessel, "threads": threads,
                           "files": len(files), "wall": summary(measured["walls"]),
                           "cpu": summary(measured["cpus"]),
                           "peak_rss_mb": measured["peak_rss_mb"], "result": measured["result"],
                           "api_rss_mb": api_rss_mb(), "min_available_gb": available_gb()}
                    with results.open("a") as file:
                        file.write(json.dumps(row) + "\n")
                    print(json.dumps(row), flush=True)
    (scratch / "remote.duckdb").unlink(missing_ok=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
