"""Lake and processing benchmarks: DuckDB threads, hourly vs daily layout, DuckDB vs Polars.

Each configuration runs in a fresh child process, so its peak RSS and CPU are its own; the
parent appends one JSON line per configuration to the results file and stops if free memory
falls below BENCH_MIN_AVAILABLE_GB. Only scratch paths given on the command line are read or
written.

    uv run python ../benchmarks/bench.py history LAKE results.jsonl --scale 1 ...
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from common import (
    POSITION_FIELDS,
    WINDOW_END,
    api_rss_mb,
    available_gb,
    layout_files,
    measure,
    summary,
    watchdog,
)

VESSELS = {
    "busy": 230035990,
    "oscar_wilde": 209479000,
    "typical": 304183000,
    "sparse": 319459000,
}
WINDOWS = {"24h": 1, "7d": 7, "30d": 30}
HISTORY_COLUMNS = ["ts", "latitude", "longitude", "sog_knots", "nav_status"]
EARTH_RADIUS_M = 6_371_008.8


def _duckdb(spec):
    import duckdb

    config = {"threads": spec["threads"], "memory_limit": spec.get("memory_limit", "2GB"),
              "TimeZone": "UTC"}
    if spec.get("temp"):
        config["temp_directory"] = spec["temp"]
    return duckdb.connect(spec.get("database", ":memory:"), read_only=bool(spec.get("database")),
                          config=config)


def _window(spec):
    end = WINDOW_END
    return end - timedelta(days=WINDOWS[spec["window"]]), end


# Workload 1: one vessel's history, as LakeFlusher.history reads the lake.

def history_duckdb(spec):
    db = _duckdb(spec)
    start, end = _window(spec)
    files = layout_files(Path(spec["lake"]), spec["layout"], start, end)
    columns = ", ".join(HISTORY_COLUMNS)
    sql = f"""
        SELECT DISTINCT * FROM (
            SELECT {columns} FROM read_parquet(?, hive_partitioning = true)
            WHERE dt BETWEEN ? AND ? AND mmsi = ? AND ts >= ? AND ts < ?
        ) ORDER BY ts, longitude, latitude, sog_knots, nav_status
    """
    params = [files, start.date(), end.date(), spec["mmsi"], start, end]
    return lambda: len(db.execute(sql, params).fetchall())


def history_polars(spec):
    import polars as pl

    start, end = _window(spec)
    files = layout_files(Path(spec["lake"]), spec["layout"], start, end)
    mmsi = spec["mmsi"]

    def run():
        frame = (
            pl.scan_parquet(files)
            .filter((pl.col("mmsi") == mmsi) & (pl.col("ts") >= start) & (pl.col("ts") < end))
            .select(HISTORY_COLUMNS)
            .unique()
            .sort(["ts", "longitude", "latitude", "sog_knots", "nav_status"])
            .collect(engine=spec.get("polars_engine", "streaming"))
        )
        return len(frame.rows())

    return run


# Workload 2: the hourly flush, its steady-state re-check, and a daily compaction.

def _hour(spec):
    start = datetime.fromisoformat(spec["hour"])
    return start, start + timedelta(hours=1)


def flush_duckdb(spec):
    db = _duckdb(spec)
    start, end = _hour(spec)
    target = Path(spec["out"]) / "flush.parquet"

    def run():
        count = db.execute(
            f"COPY (SELECT {POSITION_FIELDS} FROM ais_positions WHERE ts >= ? AND ts < ? "
            f"ORDER BY mmsi, ts, source) TO '{target}' (FORMAT PARQUET, COMPRESSION ZSTD)",
            [start, end],
        ).fetchone()[0]
        target.unlink()
        return count

    return run


def recheck_duckdb(spec):
    """LakeFlusher._hour on an hour already in the lake: hot rows EXCEPT the lake file."""
    db = _duckdb(spec)
    start, end = _hour(spec)
    cold = str(Path(spec["lake"]) / "hourly" / f"dt={start:%Y-%m-%d}" / f"hour={start:%H}.parquet")
    hot = f"SELECT {POSITION_FIELDS} FROM ais_positions WHERE ts >= ? AND ts < ?"
    sql = f"SELECT 1 FROM ({hot} EXCEPT SELECT {POSITION_FIELDS} FROM read_parquet(?)) LIMIT 1"
    return lambda: len(db.execute(sql, [start, end, cold]).fetchall())


def compact_duckdb(spec):
    from build_lake import compact_duckdb as compact
    from build_lake import day_hours

    db = _duckdb(spec)
    sources = day_hours(Path(spec["lake"]), datetime.fromisoformat(spec["day"]).date())
    target = Path(spec["out"]) / "daily.parquet"

    def run():
        count = compact(db, sources, target, spec["row_group_size"])
        target.unlink()
        return count

    return run


def compact_polars(spec):
    from build_lake import compact_polars as compact
    from build_lake import day_hours

    sources = day_hours(Path(spec["lake"]), datetime.fromisoformat(spec["day"]).date())
    target = Path(spec["out"]) / "daily.parquet"

    def run():
        compact(sources, target, spec["row_group_size"])
        target.unlink()

    return run


# Workload 3: all vessels, sailed distance per vessel-day and stationary positions per port.

def _haversine_sql(lat1, lon1, lat2, lon2):
    return (
        f"2 * {EARTH_RADIUS_M} * asin(least(1, sqrt(pow(sin(radians({lat2} - {lat1}) / 2), 2)"
        f" + cos(radians({lat1})) * cos(radians({lat2}))"
        f" * pow(sin(radians({lon2} - {lon1}) / 2), 2))))"
    )


def analytics_duckdb(spec):
    db = _duckdb(spec)
    start = WINDOW_END - timedelta(days=WINDOWS[spec["window"]])
    files = layout_files(Path(spec["lake"]), spec["layout"], start, WINDOW_END)
    distance = f"""
        SELECT mmsi, CAST(ts AS DATE) AS day, count(*) AS positions,
            sum(CASE WHEN ts - pts < INTERVAL 1 HOUR
                THEN {_haversine_sql('plat', 'plon', 'latitude', 'longitude')} END) / 1852
                AS sailed_nm,
            count(*) FILTER (WHERE sog_knots < 0.5) AS stationary
        FROM (
            SELECT mmsi, ts, latitude, longitude, sog_knots,
                lag(latitude) OVER w AS plat, lag(longitude) OVER w AS plon, lag(ts) OVER w AS pts
            FROM read_parquet(?) WHERE ts >= ? AND ts < ?
            WINDOW w AS (PARTITION BY mmsi ORDER BY ts)
        ) GROUP BY ALL
    """
    dwell = f"""
        WITH cells AS (
            SELECT p.port_id, p.latitude, p.longitude, coalesce(p.geofence_radius_m, 5000) AS r,
                CAST(floor(p.latitude * 10) AS INTEGER) + dy AS cy,
                CAST(floor(p.longitude * 5) AS INTEGER) + dx AS cx
            FROM read_parquet(?) p, range(-1, 2) a(dy), range(-1, 2) b(dx)
        ), stationary AS (
            SELECT mmsi, ts, latitude, longitude,
                CAST(floor(latitude * 10) AS INTEGER) AS cy,
                CAST(floor(longitude * 5) AS INTEGER) AS cx
            FROM read_parquet(?) WHERE ts >= ? AND ts < ? AND sog_knots < 0.5
        )
        SELECT s.mmsi, c.port_id, count(*) AS positions, min(s.ts) AS first, max(s.ts) AS last
        FROM stationary s JOIN cells c USING (cy, cx)
        WHERE {_haversine_sql('s.latitude', 's.longitude', 'c.latitude', 'c.longitude')} <= c.r
        GROUP BY ALL
    """

    def run():
        a = len(db.execute(distance, [files, start, WINDOW_END]).fetchall())
        b = len(db.execute(dwell, [spec["ports"], files, start, WINDOW_END]).fetchall())
        return [a, b]

    return run


def _haversine_pl(lat1, lon1, lat2, lon2):
    import polars as pl

    lat1, lon1, lat2, lon2 = (pl.col(name).radians() for name in (lat1, lon1, lat2, lon2))
    inner = ((lat2 - lat1) / 2).sin().pow(2) + lat1.cos() * lat2.cos() * (
        (lon2 - lon1) / 2
    ).sin().pow(2)
    return 2 * EARTH_RADIUS_M * inner.sqrt().clip(upper_bound=1).arcsin()


def analytics_polars(spec):
    import polars as pl

    start = WINDOW_END - timedelta(days=WINDOWS[spec["window"]])
    end = WINDOW_END
    files = layout_files(Path(spec["lake"]), spec["layout"], start, end)
    engine = spec.get("polars_engine", "streaming")

    def run():
        window = pl.scan_parquet(files).filter((pl.col("ts") >= start) & (pl.col("ts") < end))
        same = pl.col("mmsi") == pl.col("mmsi").shift()
        distance = (
            window.select("mmsi", "ts", "latitude", "longitude", "sog_knots")
            .sort("mmsi", "ts")
            .with_columns(
                plat=pl.when(same).then(pl.col("latitude").shift()),
                plon=pl.when(same).then(pl.col("longitude").shift()),
                pts=pl.when(same).then(pl.col("ts").shift()),
            )
            .with_columns(leg=_haversine_pl("plat", "plon", "latitude", "longitude"))
            .group_by("mmsi", pl.col("ts").dt.date().alias("day"))
            .agg(
                positions=pl.len(),
                sailed_nm=pl.col("leg").filter(pl.col("ts") - pl.col("pts")
                                               < timedelta(hours=1)).sum() / 1852,
                stationary=(pl.col("sog_knots") < 0.5).sum(),
            )
            .collect(engine=engine)
        )
        offsets = pl.LazyFrame({"d": [-1, 0, 1]})
        cells = (
            pl.scan_parquet(spec["ports"])
            .select("port_id", pl.col("latitude").alias("plat"), pl.col("longitude").alias("plon"),
                    pl.col("geofence_radius_m").fill_null(5000).alias("r"))
            .join(offsets.select(dy="d"), how="cross")
            .join(offsets.select(dx="d"), how="cross")
            .with_columns(
                cy=(pl.col("plat") * 10).floor().cast(pl.Int32) + pl.col("dy"),
                cx=(pl.col("plon") * 5).floor().cast(pl.Int32) + pl.col("dx"),
            )
        )
        dwell = (
            window.filter(pl.col("sog_knots") < 0.5)
            .select("mmsi", "ts", "latitude", "longitude",
                    cy=(pl.col("latitude") * 10).floor().cast(pl.Int32),
                    cx=(pl.col("longitude") * 5).floor().cast(pl.Int32))
            .join(cells, on=["cy", "cx"])
            .filter(_haversine_pl("latitude", "longitude", "plat", "plon") <= pl.col("r"))
            .group_by("mmsi", "port_id")
            .agg(positions=pl.len(), first=pl.col("ts").min(), last=pl.col("ts").max())
            .collect(engine=engine)
        )
        return [distance.height, dwell.height]

    return run


# Workload 4: loading newly acquired feed rows into DuckDB.

def _ingest_db(spec):
    import duckdb

    path = Path(spec["out"]) / "ingest.duckdb"
    path.unlink(missing_ok=True)
    db = duckdb.connect(str(path), config={"threads": spec["threads"], "memory_limit": "2GB"})
    schema = Path(__file__).parents[1] / "backend" / "app" / "db" / "migrations.sql"
    db.execute(schema.read_text())
    return db


def _sample_rows(spec):
    import duckdb

    return duckdb.sql(
        f"SELECT {POSITION_FIELDS} FROM read_parquet(?) LIMIT {spec['rows']}",
        params=[spec["source"]],
    ).fetchall()


def ingest_rows(spec):
    """A writer micro-batch of Python rows: app.db.bulk (Polars) against executemany."""
    db = _ingest_db(spec)
    rows = _sample_rows(spec)
    columns = POSITION_FIELDS.split(", ")
    if spec["method"] == "polars_bulk":
        sys.path.insert(0, str(Path(__file__).parents[1] / "backend"))
        from app.db.bulk import bulk_insert

        def load():
            bulk_insert(db, "ais_positions", columns, rows)
    else:
        sql = (f"INSERT INTO ais_positions ({POSITION_FIELDS}) "
               f"VALUES ({', '.join('?' * len(columns))})")

        def load():
            db.executemany(sql, rows)

    def run():
        db.begin()
        load()
        db.rollback()
        return len(rows)

    return run


def ingest_file(spec):
    """A downloaded feed file (CSV or JSON records) into ais_positions."""
    import polars as pl

    db = _ingest_db(spec)
    path, kind = spec["file"], spec["format"]
    select = (
        "SELECT mmsi, ts, latitude, longitude, sog_knots, cog_deg, heading_deg, nav_status, "
        "destination, eta_raw, source FROM "
    )

    def run():
        db.begin()
        if spec["method"] == "duckdb":
            reader = "read_csv(?)" if kind == "csv" else "read_json(?, format = 'array')"
            db.execute(f"INSERT INTO ais_positions {select}{reader}", [path])
        else:
            frame = pl.read_csv(path, try_parse_dates=True) if kind == "csv" else pl.read_json(path)
            frame = frame.with_columns(pl.col("ts").str.to_datetime() if kind == "json"
                                       else pl.col("ts"))
            stream = frame.__arrow_c_stream__()
            db.register("_feed", stream)
            db.execute(f"INSERT INTO ais_positions {select}_feed")
            db.unregister("_feed")
        count = db.execute("SELECT count(*) FROM ais_positions").fetchone()[0]
        db.rollback()
        return count

    return run


KINDS = {
    "history": {"duckdb": history_duckdb, "polars": history_polars},
    # No Polars flush: DuckDB 2.0.1 hands results to Polars only through pyarrow (.pl(),
    # to_arrow_reader()), which is not a dependency. Polars -> DuckDB needs no pyarrow.
    "flush": {"duckdb": flush_duckdb},
    "recheck": {"duckdb": recheck_duckdb},
    "compact": {"duckdb": compact_duckdb, "polars": compact_polars},
    "analytics": {"duckdb": analytics_duckdb, "polars": analytics_polars},
    "ingest_rows": {"duckdb": ingest_rows},
    "ingest_file": {"duckdb": ingest_file, "polars": ingest_file},
}


def child(spec: dict) -> None:
    watchdog()
    operation = KINDS[spec["kind"]][spec["engine"]](spec)
    result = measure(operation, spec["reps"], spec.get("warmup", 1))
    print(json.dumps(result, default=str))


def run(spec: dict, results: Path) -> dict:
    if available_gb() < 4.5:
        raise SystemExit(f"MemAvailable {available_gb():.1f} GB, stopping before {spec}")
    env = {**os.environ, "POLARS_MAX_THREADS": str(spec["threads"])}
    api_before = api_rss_mb()
    done = subprocess.run(
        [sys.executable, __file__, "child", json.dumps(spec)],
        capture_output=True, text=True, env=env,
    )
    if done.returncode == 3:
        raise SystemExit(f"Memory floor reached during {spec}")
    if done.returncode:
        # Usually the 4 GB scope killing a configuration that needs more: record it, go on.
        row = {**spec, "failed": done.returncode, "error": done.stderr[-500:],
               "api_rss_mb": [api_before, api_rss_mb()]}
        with results.open("a") as file:
            file.write(json.dumps(row, default=str) + "\n")
        print(json.dumps(row, default=str), flush=True)
        return row
    measured = json.loads(done.stdout.strip().splitlines()[-1])
    row = {
        **{key: value for key, value in spec.items()
           if key not in {"out", "temp", "database", "source", "file", "ports"}},
        "wall": summary(measured["walls"]),
        "cpu": summary(measured["cpus"]),
        "peak_rss_mb": measured["peak_rss_mb"],
        "result": measured["result"],
        "api_rss_mb": [api_before, api_rss_mb()],
        "min_available_gb": available_gb(),
    }
    with results.open("a") as file:
        file.write(json.dumps(row, default=str) + "\n")
    print(json.dumps({k: row[k] for k in row if k not in {"result"}}, default=str), flush=True)
    return row


def main() -> None:
    if sys.argv[1] == "child":
        child(json.loads(sys.argv[2]))
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("suite", choices=["history", "flush", "compact", "analytics", "ingest"])
    parser.add_argument("lake", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--scale", type=int, default=1)
    parser.add_argument("--layouts", default="hourly")
    parser.add_argument("--windows", default="24h,7d,30d")
    parser.add_argument("--threads", default="2,4,8")
    parser.add_argument("--engines", default="duckdb,polars")
    parser.add_argument("--vessels", default=",".join(VESSELS))
    parser.add_argument("--reps", type=int, default=11)
    parser.add_argument("--hot", type=Path)
    parser.add_argument("--hour", default="2026-12-19T18:00:00")
    parser.add_argument("--day", default="2026-12-18")
    parser.add_argument("--row-group-sizes", default="122880")
    parser.add_argument("--ports", type=Path)
    parser.add_argument("--memory-limit", default="2GB")
    parser.add_argument("--batch-rows", default="500,2500,50000")
    args = parser.parse_args()
    scratch = Path(tempfile.mkdtemp(dir=args.lake, prefix="run-"))
    base = {"scale": args.scale, "reps": args.reps, "lake": str(args.lake), "out": str(scratch),
            "temp": str(scratch / "spill"), "memory_limit": args.memory_limit}
    threads = [int(t) for t in args.threads.split(",")]
    engines = args.engines.split(",")
    try:
        if args.suite == "history":
            for layout in args.layouts.split(","):
                for window in args.windows.split(","):
                    for vessel in args.vessels.split(","):
                        for engine in engines:
                            for count in threads:
                                run({**base, "kind": "history", "engine": engine,
                                     "threads": count, "layout": layout, "window": window,
                                     "vessel": vessel, "mmsi": VESSELS[vessel]}, args.results)
        elif args.suite == "flush":
            for count in threads:
                run({**base, "kind": "flush", "engine": "duckdb", "threads": count,
                     "database": str(args.hot), "hour": args.hour}, args.results)
                run({**base, "kind": "recheck", "engine": "duckdb", "threads": count,
                     "database": str(args.hot), "hour": args.hour}, args.results)
        elif args.suite == "compact":
            for size in [int(s) for s in args.row_group_sizes.split(",")]:
                for engine in engines:
                    for count in threads:
                        run({**base, "kind": "compact", "engine": engine, "threads": count,
                             "day": args.day, "row_group_size": size}, args.results)
        elif args.suite == "analytics":
            for layout in args.layouts.split(","):
                for window in args.windows.split(","):
                    for engine in engines:
                        for count in threads:
                            run({**base, "kind": "analytics", "engine": engine, "threads": count,
                                 "layout": layout, "window": window, "ports": str(args.ports)},
                                args.results)
        elif args.suite == "ingest":
            ingest(args, base, threads, engines, scratch)
    finally:
        subprocess.run(["rm", "-rf", str(scratch)], check=False)


def ingest(args, base, threads, engines, scratch: Path) -> None:
    import duckdb

    start = datetime.fromisoformat(args.hour)
    source = str(Path(args.lake) / "hourly" / f"dt={start:%Y-%m-%d}" / f"hour={start:%H}.parquet")
    for rows in [int(r) for r in args.batch_rows.split(",")]:
        for method in ("polars_bulk", "executemany"):
            if method == "executemany" and rows > 2500:
                continue  # minutes per batch; the 2,500-row result already shows the gap
            run({**base, "kind": "ingest_rows", "engine": "duckdb", "threads": threads[0],
                 "rows": rows, "method": method, "source": source}, args.results)
    # A feed file: one hour of positions as CSV, and a minute-sized JSON records payload
    # (AISHub returns a JSON array of records per poll).
    files = {"csv": scratch / "hour.csv", "json": scratch / "poll.json"}
    db = duckdb.connect(config={"threads": 4, "memory_limit": "2GB"})
    db.execute(f"COPY (SELECT {POSITION_FIELDS} FROM read_parquet(?)) TO '{files['csv']}'",
               [source])
    db.execute(
        f"COPY (SELECT {POSITION_FIELDS} FROM read_parquet(?) LIMIT {20_000 * args.scale}) "
        f"TO '{files['json']}' (FORMAT JSON, ARRAY true)", [source],
    )
    db.close()
    for kind, path in files.items():
        for engine in engines:
            for count in threads:
                run({**base, "kind": "ingest_file", "engine": engine, "method": engine,
                     "threads": count, "format": kind, "file": str(path)}, args.results)


if __name__ == "__main__":
    main()
