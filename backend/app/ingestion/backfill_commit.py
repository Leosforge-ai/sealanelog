"""Merge staged historic port calls and write them to the hot buffer in one transaction.

``merge`` runs offline against a read-only copy of the hot buffer. ``commit`` opens the real
database through the single-writer code path and must run while the API service is stopped.
"""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import duckdb

from app.config import Settings
from app.db.connection import duckdb_config
from app.db.lake_flusher import EVENTS, LakeFlusher
from app.db.writer import BatchWriter, write_backfilled_calls
from app.ingestion.historical_backfill import CallDeduper, exclusion_reason
from app.ingestion.static_harvest import (
    counts_from_staging,
    insert_missing_vessels,
    majority,
    vessel_rows,
)
from app.schemas import PortCall

COLUMNS = (
    "call_id, mmsi, imo, port_id, arrival_ts, departure_ts, dwell_hours, detection_source, "
    "confidence, source, source_file, source_licence, run_id"
)
MERGED_DDL = """
CREATE TABLE merged (
    call_id VARCHAR, mmsi BIGINT, imo BIGINT, port_id VARCHAR, arrival_ts TIMESTAMP,
    departure_ts TIMESTAMP, dwell_hours DOUBLE, detection_source VARCHAR, confidence DOUBLE,
    source VARCHAR, source_file VARCHAR, source_licence VARCHAR, run_id VARCHAR)
"""


def merge(args) -> None:
    """Existing calls win, then BarentsWatch, then DMA; the same rule as per-source staging."""
    with duckdb.connect(args.ports_db, read_only=True, config=duckdb_config()) as live:
        deduper = CallDeduper(
            live.execute(
                "SELECT mmsi, port_id, arrival_ts, departure_ts FROM port_calls"
            ).fetchall()
        )
    out = duckdb.connect(config=duckdb_config())
    out.execute(MERGED_DDL)
    duplicates, days, excluded, unknown_arrival = {}, [], {}, {}
    # A stop already under way at the first fix has no known arrival; drop it rather than
    # record the start of the data as the arrival.
    first_arrival = datetime.fromisoformat(args.window_start) + timedelta(minutes=30)
    for source, path in (("barentswatch_historic", args.bw), ("dma_ais", args.dma)):
        with duckdb.connect(path, read_only=True, config=duckdb_config()) as stage:
            rows = stage.execute(
                f"SELECT {COLUMNS} FROM staged_calls ORDER BY arrival_ts"
            ).fetchall()
            days += [
                (s, d.isoformat(), n)
                for s, d, n in stage.execute(
                    "SELECT source, day, calls_staged FROM progress"
                ).fetchall()
            ]
        duplicates[source] = excluded[source] = unknown_arrival[source] = 0
        for row in rows:
            if exclusion_reason(mmsi=row[1]):
                excluded[source] += 1
                continue
            if row[4] < first_arrival:
                unknown_arrival[source] += 1
                continue
            call = PortCall(
                call_id=row[0],
                mmsi=row[1],
                port_id=row[3],
                arrival_ts=row[4],
                departure_ts=row[5],
                detection_source="LOCAL_GEOFENCE",
            )
            if deduper.accept(call):
                out.execute(f"INSERT INTO merged VALUES ({', '.join('?' * 13)})", row)
            else:
                duplicates[source] += 1
    out.execute(f"COPY merged TO '{args.out}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    # Static vessel data counted by the backfill (majority taken at commit).
    static = []
    for source, path in (("barentswatch_historic", args.bw), ("dma_ais", args.dma)):
        with duckdb.connect(path, read_only=True, config=duckdb_config()) as stage:
            if stage.execute("SELECT count(*) FROM information_schema.tables "
                             "WHERE table_name = 'staged_static'").fetchone()[0]:
                static += [(source, *row) for row in counts_from_staging(stage, source)]
    out.execute("CREATE TABLE static (source VARCHAR, mmsi BIGINT, field VARCHAR, "
                "value VARCHAR, n BIGINT, day DATE)")
    if static:
        out.executemany("INSERT INTO static VALUES (?, ?, ?, ?, ?, ?)", static)
    out.execute(f"COPY static TO '{args.out.with_suffix('.static.parquet')}' (FORMAT PARQUET)")
    args.out.with_suffix(".days.json").write_text(json.dumps(days))
    merged = out.execute("SELECT count(*) FROM merged").fetchone()[0]
    print(
        json.dumps(
            {
                "merged": merged,
                "duplicates": duplicates,
                "non_vessel_calls_dropped": excluded,
                "arrival_before_window_dropped": unknown_arrival,
            }
        )
    )


def harvest_from_parquet(db: duckdb.DuckDBPyConnection, path: str) -> dict:
    """Write ``vessels`` rows from the static counts of a merge; existing rows win."""
    inserted, excluded = 0, 0
    for (source,) in db.execute("SELECT DISTINCT source FROM read_parquet(?)", [path]).fetchall():
        counts = db.execute(
            "SELECT mmsi, field, value, n, day FROM read_parquet(?) WHERE source = ?",
            [path, source],
        ).fetchall()
        rows, left_out = vessel_rows(majority(counts), source)
        inserted += insert_missing_vessels(db, rows)
        excluded += len(left_out)
    return {"inserted": inserted, "excluded": excluded}


def commit(args) -> None:
    days = [tuple(day) for day in json.loads(args.out.with_suffix(".days.json").read_text())]
    settings = Settings()
    writer = BatchWriter.open(settings)
    try:
        result = writer.serialized(
            lambda db: write_backfilled_calls(db, str(args.out), args.run_id, days)
        )
        static_path = args.out.with_suffix(".static.parquet")
        if static_path.exists():
            result["vessels_harvested"] = writer.serialized(
                lambda db: harvest_from_parquet(db, str(static_path))
            )
        # Re-export the port_calls lake file now rather than at the service's next 15-minute flush.
        lake = LakeFlusher(writer, settings)
        try:
            lake.export("port_calls", "events/port_calls.parquet", EVENTS["port_calls"])
            result["lake_export"] = "ok"
        except (duckdb.Error, OSError) as exc:
            result["lake_export"] = f"failed: {type(exc).__name__}"
        writer.serialized(lambda db: db.execute("CHECKPOINT"))
    finally:
        writer.db.close()
    print(json.dumps(result))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("merge", "commit"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--run-id", default="")
    parser.add_argument("--ports-db")
    parser.add_argument("--bw")
    parser.add_argument("--dma")
    parser.add_argument("--window-start", default="2026-12-01T00:00:00")
    args = parser.parse_args()
    (merge if args.action == "merge" else commit)(args)


if __name__ == "__main__":
    main()
