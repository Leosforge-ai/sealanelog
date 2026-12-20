import asyncio
import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import duckdb
import httpx

from app.config import Settings
from app.db.r2 import R2Client
from app.db.writer import POSITION_COLUMNS, BatchWriter
from app.engines.voyages import ARCHIVED_AIS, MRV_PARQUET_COLUMNS, VOYAGE_PARQUET_COLUMNS
from app.schemas import as_utc

logger = logging.getLogger(__name__)
HOUR = timedelta(hours=1)
PARTITION = re.compile(r"ais/dt=(\d{4}-\d{2}-\d{2})/hour=(\d{2})\.parquet$")
POSITION_FIELDS = ", ".join(POSITION_COLUMNS)
MRV_QUERY = f"SELECT {', '.join(MRV_PARQUET_COLUMNS)} FROM vessel_emissions_mrv"
VOYAGE_EXPRESSIONS = {
    "boundary": (
        "CASE WHEN coalesce(boundary, 'TTW') = 'TTW' THEN 'TTW' "
        "ELSE error('Voyage emissions boundary must be TTW') END AS boundary"
    ),
    "commercial_safe": "commercial_safe IS TRUE AS commercial_safe",
}
VOYAGE_FIELDS = ", ".join(
    VOYAGE_EXPRESSIONS.get(column, column) for column in VOYAGE_PARQUET_COLUMNS
)
NOT_BLOCKED = "mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)"
REFERENCES = {
    "ports": "SELECT * FROM ports",
    "vessels": f"""
        SELECT * FROM vessels
        WHERE {NOT_BLOCKED} AND ais_ship_type IS NOT NULL AND ais_ship_type NOT IN (35, 36, 37)
    """,
    "thetis_mrv": MRV_QUERY,
}
EVENTS = {
    "port_calls": f"""
        SELECT * FROM port_calls WHERE detection_source IN ('LOCAL_GEOFENCE', 'DIGITRAFFIC')
          AND {NOT_BLOCKED}
    """,
    "voyages": f"SELECT {VOYAGE_FIELDS} FROM voyages WHERE {NOT_BLOCKED}",
}


def _path_literal(path: str) -> str:
    """COPY ... TO takes the file name as a literal since DuckDB 2.0 (no parameter)."""
    return "'" + path.replace("'", "''") + "'"


def _copy(db, uri: str, query: str, params: list, *, snapshot: bool = False) -> int:
    options = "FORMAT JSON" if snapshot else "FORMAT PARQUET, COMPRESSION ZSTD"
    if uri.startswith("r2://"):
        # An incomplete multipart upload cannot replace the existing R2 object.
        return db.execute(
            f"COPY ({query}) TO {_path_literal(uri)} ({options}, USE_TMP_FILE false)", params
        ).fetchone()[0]
    target = Path(uri)
    new_parents = []
    directory = target.parent
    while not directory.exists():
        new_parents.append(directory.parent)
        directory = directory.parent
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        count = db.execute(
            f"COPY ({query}) TO {_path_literal(str(temporary))} ({options})", params
        ).fetchone()[0]
        with temporary.open("rb") as file:
            os.fsync(file.fileno())
        temporary.replace(target)
        for directory in (target.parent, *new_parents):
            fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        return count
    finally:
        temporary.unlink(missing_ok=True)


def _watermark(db, dataset: str, timestamp: datetime, uri: str, count: int) -> None:
    db.execute(
        """
        INSERT INTO lake_watermarks
            (dataset, last_flushed_ts, last_flush_uri, row_count, updated_at)
        VALUES (?, ?, ?, ?, timezone('UTC', now()))
        ON CONFLICT (dataset) DO UPDATE SET last_flushed_ts = excluded.last_flushed_ts,
            last_flush_uri = excluded.last_flush_uri, row_count = excluded.row_count,
            updated_at = excluded.updated_at
        """,
        [dataset, timestamp, uri, count],
    )


class LakeFlusher:
    def __init__(self, writer: BatchWriter, settings: Settings):
        self.writer = writer
        self.settings = settings
        self.base = settings.lake_base_uri
        self.retention = timedelta(hours=settings.hot_buffer_retention_hours)
        self.lake_retention = timedelta(days=settings.lake_retention_days)

    def partitions(self) -> list[tuple[str, date]]:
        """Raw ``ais/dt=…/hour=….parquet`` objects in the lake as (key under base, day)."""
        if self.settings.r2_enabled:
            client = R2Client(self.settings)
            try:
                keys = client.list("ais/")
            finally:
                client.close()
        else:
            root = Path(self.base)
            keys = [
                path.relative_to(root).as_posix() for path in root.glob("ais/dt=*/hour=*.parquet")
            ]
        return [
            (key, date.fromisoformat(match[1]))
            for key in keys
            if (match := PARTITION.search(key))
        ]

    def delete_partitions(self, keys: list[str]) -> None:
        """Delete these raw position objects and forget their flush watermarks."""
        if self.settings.r2_enabled:
            client = R2Client(self.settings)
            try:
                for key in keys:
                    client.delete(key)
            finally:
                client.close()
        else:
            for key in keys:
                (Path(self.base) / key).unlink(missing_ok=True)
        datasets = [
            f"ais_positions/{match[0].removeprefix('ais/').removesuffix('.parquet')}"
            for key in keys
            if (match := PARTITION.search(key))
        ]
        self.writer.serialized(
            lambda db: db.execute(
                "DELETE FROM lake_watermarks WHERE dataset IN (SELECT unnest(?))", [datasets]
            )
        )

    def prune(self, now: datetime | None = None) -> int:
        """Keep raw Bronze positions for the configured days: delete older ``dt=`` partitions.

        Only lake objects go. The hot buffer is pruned by ``_hour`` after a successful flush.
        """
        today = as_utc(now or datetime.now(UTC)).date()
        stale = [key for key, day in self.partitions() if day < today - self.lake_retention]
        if stale:
            self.delete_partitions(stale)
        return len(stale)

    def purge_mmsis(self, mmsis: list[int], windows: dict | None = None) -> int:
        """Rewrite raw position partitions that contain these MMSIs without them.

        ``windows`` limits it to periods ``{mmsi: [(since, until), ...]}`` (None = unbounded);
        without it every row of these vessels goes.
        """
        rewritten = 0
        rows = [(mmsi, *window) for mmsi in mmsis
                for window in (windows or {}).get(mmsi) or [(None, None)]]
        for key, _ in self.partitions():
            uri = f"{self.base}/{key}"

            def rewrite(db, uri=uri):
                db.execute(
                    "CREATE OR REPLACE TEMP TABLE lake_purge_windows "
                    "(mmsi BIGINT, w_start TIMESTAMP, w_end TIMESTAMP)"
                )
                db.executemany("INSERT INTO lake_purge_windows VALUES (?, ?, ?)", rows)
                gone = (
                    "EXISTS (SELECT 1 FROM lake_purge_windows w WHERE w.mmsi = r.mmsi "
                    "AND (w.w_start IS NULL OR r.ts >= w.w_start) "
                    "AND (w.w_end IS NULL OR r.ts < w.w_end))"
                )
                try:
                    hit = db.execute(
                        f"SELECT 1 FROM read_parquet(?) r WHERE {gone} LIMIT 1", [uri]
                    ).fetchone()
                    if not hit:
                        return False
                    db.execute(
                        "CREATE OR REPLACE TEMP TABLE purge_rows AS "
                        f"SELECT * FROM read_parquet(?) r WHERE NOT {gone}",
                        [uri],
                    )
                    try:
                        _copy(
                            db, uri,
                            "SELECT * FROM purge_rows ORDER BY mmsi, ts, source", [],
                        )
                    finally:
                        db.execute("DROP TABLE IF EXISTS purge_rows")
                    return True
                finally:
                    db.execute("DROP TABLE IF EXISTS lake_purge_windows")

            try:
                rewritten += self.writer.serialized(rewrite)
            except (duckdb.Error, OSError):
                logger.exception("Lake purge failed for one raw position partition")
        return rewritten

    def _hour(self, db, start: datetime, cutoff: datetime) -> None:
        end = start + HOUR
        partition = f"dt={start:%Y-%m-%d}/hour={start:%H}"
        dataset = f"ais_positions/{partition}"
        uri = f"{self.base}/ais/{partition}.parquet"
        hot = f"SELECT {POSITION_FIELDS} FROM ais_positions WHERE ts >= ? AND ts < ?"
        recorded = db.execute(
            "SELECT row_count FROM lake_watermarks WHERE dataset = ? AND last_flush_uri = ?",
            [dataset, uri],
        ).fetchone()
        # Look for a prior copy even if the process stopped before committing the watermark.
        exists = bool(recorded) or (
            bool(
                db.execute(
                    "SELECT file FROM glob(?) WHERE file = ?",
                    [f"{uri.removesuffix('parquet')}[p]arquet", uri],
                ).fetchone()
            )
            if uri.startswith("r2://")
            else Path(uri).is_file()
        )
        count = recorded[0] if recorded else 0
        changed = not recorded
        if exists:
            cold = f"SELECT {POSITION_FIELDS} FROM {ARCHIVED_AIS}"
            missing = db.execute(
                f"SELECT 1 FROM ({hot} EXCEPT {cold}) LIMIT 1", [start, end, uri]
            ).fetchone()
            changed = changed or bool(missing)
            if changed:
                merged = f"{cold} UNION {hot} ORDER BY mmsi, ts, source"
                count = _copy(db, uri, merged, [uri, start, end])
        else:
            count = _copy(db, uri, f"{hot} ORDER BY mmsi, ts, source", [start, end])

        db.begin()
        try:
            if changed:
                _watermark(db, dataset, end, uri, count)
            # This exclusive watermark covers only the successfully copied hour.
            db.execute(
                "DELETE FROM ais_positions WHERE ts >= ? AND ts < least(?, ?)",
                [start, end, cutoff],
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise

    def flush(self, now: datetime | None = None, *, strict: bool = False) -> None:
        now = as_utc(now or datetime.now(UTC)).replace(tzinfo=None)
        completed = now.replace(minute=0, second=0, microsecond=0)
        cutoff = now - self.retention

        def hours(db):
            return db.execute(
                """
                SELECT DISTINCT date_trunc('hour', ts) AS hour FROM ais_positions
                WHERE ts < ? ORDER BY hour
                """,
                [completed],
            ).fetchall()

        for (start,) in self.writer.serialized(hours):
            try:
                self.writer.serialized(lambda db: self._hour(db, start, cutoff))
            except (duckdb.Error, OSError):
                if strict:
                    raise
                logger.exception("AIS lake flush failed for UTC hour %s", start)

        try:
            self.prune()
        except (duckdb.Error, OSError, httpx.HTTPError):
            if strict:
                raise
            logger.exception("Lake retention prune failed")

        for folder, datasets in (("reference", REFERENCES), ("events", EVENTS)):
            for name, query in datasets.items():
                try:
                    self.export(name, f"{folder}/{name}.parquet", query)
                except (duckdb.Error, OSError):
                    if strict:
                        raise
                    logger.exception("Lake export failed for %s", name)

    def export(
        self, name: str, path: str, query: str, *, snapshot: bool = False
    ) -> None:
        uri = f"{self.base}/{path}"

        def write(db):
            count = _copy(db, uri, query, [], snapshot=snapshot)
            _watermark(db, name, datetime.now(UTC).replace(tzinfo=None), uri, count)

        self.writer.serialized(write)

    def snapshot(self) -> None:
        self.export(
            "latest_snapshot",
            "live/latest_snapshot.json",
            """
            SELECT 'snapshot' AS type,
                coalesce(list(positions ORDER BY mmsi), []) AS upserts, [] AS removed
            FROM (
                SELECT s.mmsi, s.latitude, s.longitude, s.sog_knots AS sog, s.cog_deg AS cog,
                       s.heading_deg AS heading, s.port_state, s.current_port_id,
                       v.name, v.imo, v.flag_iso2, v.glec_vessel_class,
                       coalesce(v.vessel_category, 'Other') AS category,
                       coalesce(v.sanctioned, false) AS sanctioned
                FROM vessel_latest_state s LEFT JOIN vessels v USING (mmsi)
                WHERE s.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
            ) positions
            """,
            snapshot=True,
        )

    def _read[T](self, operation: Callable[[duckdb.DuckDBPyConnection], T]) -> T:
        """Run a read on its own cursor in one transaction, outside the writer lock.

        DuckDB's MVCC gives it a snapshot, so a flush holding the lock for an R2 copy does not
        delay it, and the watermarks it reads match the hot rows it reads: an hour flushed in
        between (watermark set, hot rows deleted in one commit) is seen whole on one side.
        """
        with self.writer.db.cursor() as reader:
            reader.begin()
            try:
                return operation(reader)
            finally:
                reader.rollback()

    def track(self, mmsi: int, start: datetime, *, include_lake: bool) -> list[tuple]:
        start = as_utc(start).replace(tzinfo=None)

        def read(db):
            query = """
                SELECT longitude, latitude, ts, sog_knots FROM ais_positions
                WHERE mmsi = ? AND ts >= ?
            """
            params = [mmsi, start]
            if include_lake:
                files = db.execute(
                    """
                    SELECT last_flush_uri FROM lake_watermarks
                    WHERE starts_with(dataset, 'ais_positions/dt=')
                      AND starts_with(last_flush_uri, ?) AND last_flushed_ts > ?
                    """,
                    [f"{self.base}/ais/", start],
                ).fetchall()
                if files:
                    query += """
                        UNION SELECT longitude, latitude, ts, sog_knots
                        FROM read_parquet(?, hive_partitioning = true)
                        WHERE dt >= ? AND mmsi = ? AND ts >= ?
                    """
                    params.extend([[uri for (uri,) in files], start.date(), mmsi, start])
            return db.execute(
                f"SELECT DISTINCT * FROM ({query}) ORDER BY ts, longitude, latitude, sog_knots",
                params,
            ).fetchall()

        return self._read(read)

    def history(
        self, mmsi: int, start: datetime, end: datetime, *, include_lake: bool
    ) -> list[tuple]:
        """(ts, lat, lon, sog, nav) in [start, end) from the hot buffer and, when asked, the lake
        partitions overlapping the window, in time order."""
        start = as_utc(start).replace(tzinfo=None)
        end = as_utc(end).replace(tzinfo=None)
        columns = "ts, latitude, longitude, sog_knots, nav_status"

        def read(db):
            query = f"SELECT {columns} FROM ais_positions WHERE mmsi = ? AND ts >= ? AND ts < ?"
            params: list = [mmsi, start, end]
            if include_lake:
                # A partition's watermark is the end of its hour.
                files = db.execute(
                    """
                    SELECT last_flush_uri FROM lake_watermarks
                    WHERE starts_with(dataset, 'ais_positions/dt=')
                      AND starts_with(last_flush_uri, ?)
                      AND last_flushed_ts > ? AND last_flushed_ts - INTERVAL 1 HOUR < ?
                    """,
                    [f"{self.base}/ais/", start, end],
                ).fetchall()
                if files:
                    query += f"""
                        UNION SELECT {columns} FROM read_parquet(?, hive_partitioning = true)
                        WHERE dt BETWEEN ? AND ? AND mmsi = ? AND ts >= ? AND ts < ?
                    """
                    params.extend(
                        [[uri for (uri,) in files], start.date(), end.date(), mmsi, start, end]
                    )
            rows = db.execute(
                f"SELECT DISTINCT * FROM ({query}) "
                "ORDER BY ts, longitude, latitude, sog_knots, nav_status",
                params,
            ).fetchall()
            return [(as_utc(ts), lat, lon, sog, nav) for ts, lat, lon, sog, nav in rows]

        return self._read(read)


async def run_periodic(operation, stop: asyncio.Event, interval_min: float) -> None:
    while not stop.is_set():
        try:
            await asyncio.to_thread(operation)
        except (duckdb.Error, OSError):
            logger.exception("Periodic lake operation %s failed", operation.__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_min * 60)
        except TimeoutError:
            pass


def main() -> None:
    try:
        settings = Settings()
        writer = BatchWriter.open(settings)
        try:
            lake = LakeFlusher(writer, settings)
            lake.flush(strict=True)
            lake.snapshot()
        finally:
            writer.db.close()
    except Exception:
        raise SystemExit("Lake flush failed.") from None
    print("Lake flush and snapshot complete.")


if __name__ == "__main__":
    main()
