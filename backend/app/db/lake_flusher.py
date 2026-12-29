import asyncio
import logging
import os
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import duckdb
import httpx

from app.config import Settings
from app.db.bronze import (
    DAY,
    DAY_DATASET,
    DAY_KEY,
    HOUR_DATASET,
    HOUR_KEY,
    RETIRED_DATASET,
    day_dataset,
    day_uri,
    lake_files,
)
from app.db.connection import connect_compaction
from app.db.r2 import R2Client
from app.db.writer import POSITION_COLUMNS, BatchWriter
from app.engines.emissions import METHOD_VERSION
from app.engines.voyages import ARCHIVED_AIS, MRV_PARQUET_COLUMNS, VOYAGE_PARQUET_COLUMNS
from app.schemas import as_utc

logger = logging.getLogger(__name__)
HOUR = timedelta(hours=1)
# Daily Bronze files: 122,880-row groups over rows sorted by MMSI make an MMSI filter skip most
# of a day (benchmarks/README.md). Retired hourly files outlive the watermark swap by this much.
ROW_GROUP_SIZE = 122_880
RETIRE_GRACE = timedelta(hours=1)
RAW_FILES = "read_parquet(?, hive_partitioning = false, union_by_name = true)"
# Compaction, retention and the blocklist purge rewrite or delete lake files one at a time.
REFILE = threading.Lock()
# Compaction and the Silver/Gold job never run together: both are heavy on memory. Reentrant. The
# Silver prune does not take it: the 90-day delete may not wait for a long job.
HEAVY_JOBS = threading.RLock()
POSITION_FIELDS = ", ".join(POSITION_COLUMNS)
MRV_QUERY = f"SELECT {', '.join(MRV_PARQUET_COLUMNS)} FROM vessel_emissions_mrv"
VOYAGE_EXPRESSIONS = {
    "estimated_route_km": "coalesce(filled_km, 0) AS estimated_route_km",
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
        SELECT * FROM port_calls
        WHERE detection_source IN ('LOCAL_GEOFENCE', 'DIGITRAFFIC', 'HK_MARDEP')
          AND {NOT_BLOCKED}
    """,
    "voyages": f"SELECT {VOYAGE_FIELDS} FROM voyages "
               f"LEFT JOIN voyage_repairs USING (voyage_id) WHERE {NOT_BLOCKED}",
}


def _path_literal(path: str) -> str:
    """COPY ... TO takes the file name as a literal since DuckDB 2.0 (no parameter)."""
    return "'" + path.replace("'", "''") + "'"


def _copy(
    db, uri: str, query: str, params: list, *, snapshot: bool = False,
    row_group_size: int | None = None,
) -> int:
    options = "FORMAT JSON" if snapshot else "FORMAT PARQUET, COMPRESSION ZSTD"
    if row_group_size:
        options += f", ROW_GROUP_SIZE {int(row_group_size)}"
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


def _fingerprint(db, files: list[str]) -> tuple:
    """(columns, rows, sum of row hashes, first ts, last ts) of these Parquet files."""
    columns = [
        name for name, *_ in db.execute(f"DESCRIBE SELECT * FROM {RAW_FILES}", [files]).fetchall()
    ]
    fields = ", ".join(f'"{name}"' for name in columns)
    rows, digest, first, last = db.execute(
        f"SELECT count(*), sum(hash({fields})::HUGEINT), min(ts), max(ts) FROM {RAW_FILES}",
        [files],
    ).fetchone()
    return tuple(sorted(columns)), rows, digest, first, last


def available_gb() -> float:
    """MemAvailable in GB, or infinity where /proc/meminfo is missing."""
    try:
        with open("/proc/meminfo") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024 / 1024
    except OSError:
        pass
    return float("inf")


def method_run_open(db) -> bool:
    """Whether the run of the current emission method version has started and not finished.

    An older version's interrupted run does not count: it can never finish once a newer
    version is current."""
    if not db.execute(
        "SELECT count(*) FROM duckdb_tables() WHERE table_name = 'emission_method_runs'"
    ).fetchone()[0]:
        return False
    return db.execute(
        "SELECT count(*) > 0 FROM emission_method_runs WHERE version = ? AND finished_at IS NULL",
        [METHOD_VERSION],
    ).fetchone()[0]


class LakeFlusher:
    def __init__(self, writer: BatchWriter, settings: Settings):
        self.writer = writer
        self.settings = settings
        self.base = settings.lake_base_uri
        self.retention = timedelta(hours=settings.hot_buffer_retention_hours)
        self.lake_retention = timedelta(days=settings.lake_retention_days)
        self.closing = threading.Event()  # set at shutdown; compaction stops between days

    def partitions(self) -> list[tuple[str, date]]:
        """Raw ``ais/dt=…/hour=….parquet`` and ``ais/dt=…/day.parquet`` objects in the lake as
        (key under base, day)."""
        if self.settings.r2_enabled:
            client = R2Client(self.settings)
            try:
                keys = client.list("ais/")
            finally:
                client.close()
        else:
            root = Path(self.base)
            keys = [path.relative_to(root).as_posix() for path in root.glob("ais/dt=*/*.parquet")]
        return [
            (key, date.fromisoformat(match[1]))
            for key in keys
            if (match := HOUR_KEY.search(key) or DAY_KEY.search(key))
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
        datasets = []
        for key in keys:
            if match := HOUR_KEY.search(key):
                name = f"dt={match[1]}/hour={match[2]}"
                datasets += [HOUR_DATASET.removesuffix("dt=") + name,
                             RETIRED_DATASET.removesuffix("dt=") + name]  # fmt: skip
            elif match := DAY_KEY.search(key):
                datasets.append(day_dataset(date.fromisoformat(match[1])))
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
        with REFILE:
            stale = [key for key, day in self.partitions() if day < today - self.lake_retention]
            if stale:
                self.delete_partitions(stale)
        return len(stale)

    def purge_mmsis(self, mmsis: list[int], windows: dict | None = None) -> int:
        """Rewrite raw position partitions that contain these MMSIs without them.

        ``windows`` limits it to periods ``{mmsi: [(since, until), ...]}`` (None = unbounded);
        without it every row of these vessels goes.
        """
        with REFILE:
            return self._purge(mmsis, windows)

    def _purge(self, mmsis: list[int], windows: dict | None) -> int:
        rewritten = 0
        rows = [(mmsi, *window) for mmsi in mmsis
                for window in (windows or {}).get(mmsi) or [(None, None)]]
        for key, _ in self.partitions():
            uri = f"{self.base}/{key}"
            daily = bool(DAY_KEY.search(key))

            def rewrite(db, uri=uri, daily=daily):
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
                            row_group_size=ROW_GROUP_SIZE if daily else None,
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
        daily = db.execute(
            "SELECT last_flush_uri FROM lake_watermarks WHERE dataset = ?",
            [day_dataset(start.date())],
        ).fetchone()
        if daily:
            self._late_into_day(db, daily[0], start, cutoff)
            return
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

    def _late_into_day(self, db, uri: str, start: datetime, cutoff: datetime) -> None:
        """Positions that reach the hot buffer after their day was compacted join the daily
        file (never a new hourly file, so the day stays in one place). Rows already in the
        file are not added again; the file's own rows are kept as they are."""
        end = start + HOUR
        hot = f"SELECT {POSITION_FIELDS} FROM ais_positions WHERE ts >= ? AND ts < ?"
        cold = f"SELECT {POSITION_FIELDS} FROM {ARCHIVED_AIS} WHERE ts >= ? AND ts < ?"
        new = f"{hot} EXCEPT {cold}"
        params = [start, end, uri, start, end]
        changed = bool(db.execute(f"SELECT 1 FROM ({new}) LIMIT 1", params).fetchone())
        count = 0
        if changed:
            count = _copy(
                db, uri,
                f"SELECT * FROM {RAW_FILES} UNION ALL BY NAME ({new}) ORDER BY mmsi, ts, source",
                [uri, *params], row_group_size=ROW_GROUP_SIZE,
            )
        db.begin()
        try:
            if changed:
                day = start.replace(hour=0)
                _watermark(db, day_dataset(day.date()), day + DAY, uri, count)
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
                    # Legs would be exported under two method versions while the run is open;
                    # the last complete export stays, the first flush after the run exports.
                    self.export(name, f"{folder}/{name}.parquet", query,
                                unless=method_run_open if name == "voyages" else None)
                except (duckdb.Error, OSError):
                    if strict:
                        raise
                    logger.exception("Lake export failed for %s", name)

    def export(
        self, name: str, path: str, query: str, *, snapshot: bool = False, unless=None
    ) -> None:
        uri = f"{self.base}/{path}"

        def write(db):
            # Checked under the same writer lock as the copy: a method run cannot start between.
            if unless is not None and unless(db):
                logger.info("Export of %s waits: %s", name, unless.__name__)
                return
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

    # Daily compaction of Bronze: re-file a completed day's hourly files as one sorted file.

    def compact_niced(self) -> int:
        """``compact`` on a thread of its own at nice 10. DuckDB starts its worker threads for
        the compaction instance from there, so they inherit the lower priority, and no shared
        pool thread keeps it afterwards."""
        result: list = []

        def run():
            try:
                os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
            except OSError:
                pass
            try:
                result.append(self.compact())
            except Exception as error:  # reported by the caller's thread
                result.append(error)

        worker = threading.Thread(target=run, name="lake-compaction")
        worker.start()
        worker.join()
        if isinstance(result[0], Exception):
            if isinstance(result[0], duckdb.Error | OSError):
                raise result[0]
            logger.error("Lake compaction failed", exc_info=result[0])
            return 0
        return result[0]

    def compact(self, now: datetime | None = None) -> int:
        """Compact every completed UTC day whose positions have all left the hot buffer into
        ``ais/dt=D/day.parquet``, one day at a time; return how many days were compacted.

        Safe to run again or after a crash at any point: a day is switched only after its
        daily file is written and matches the hourly files (count, row hashes, first and last
        ts), and the switch is one transaction. Hourly files go only after ``RETIRE_GRACE``.
        """
        with HEAVY_JOBS:
            return self._compact(now)

    def _compact(self, now: datetime | None) -> int:
        now = as_utc(now or datetime.now(UTC)).replace(tzinfo=None)
        done = 0
        with REFILE:
            self._retire(now)
            days = self._read(lambda db: self._compactable(db, now))
            if not days:
                return 0
            present = {f"{self.base}/{key}" for key, _ in self.partitions()}
            lake = None
            try:
                for day, hourly in days.items():
                    if self.closing.is_set():
                        break
                    if (free := available_gb()) < self.settings.lake_compaction_min_available_gb:
                        logger.warning(
                            "Lake compaction paused: %.1f GB of memory free, needs %.1f GB",
                            free, self.settings.lake_compaction_min_available_gb,
                        )
                        break
                    lake = lake or connect_compaction(self.settings)
                    try:
                        done += self._compact_day(lake, day, hourly, present, now)
                    except (duckdb.Error, OSError):
                        logger.exception("Lake compaction failed for UTC day %s", day)
            finally:
                if lake:
                    lake.close()
        return done

    def _compactable(self, db, now: datetime) -> dict[date, list[tuple]]:
        """Days before today, inside the lake retention, with no hot-buffer rows left and not
        yet compacted, mapped to their hourly watermarks (dataset, uri, row_count)."""
        hot_start = db.execute("SELECT min(ts) FROM ais_positions").fetchone()[0]
        compacted = {
            date.fromisoformat(dataset.removeprefix(DAY_DATASET))
            for (dataset,) in db.execute(
                "SELECT dataset FROM lake_watermarks WHERE starts_with(dataset, ?)", [DAY_DATASET]
            ).fetchall()
        }
        days: dict[date, list[tuple]] = {}
        for row in db.execute(
            """
            SELECT dataset, last_flush_uri, row_count FROM lake_watermarks
            WHERE starts_with(dataset, ?) AND starts_with(last_flush_uri, ?) ORDER BY dataset
            """,
            [HOUR_DATASET, f"{self.base}/ais/"],
        ).fetchall():
            day = date.fromisoformat(row[0].removeprefix(HOUR_DATASET)[:10])
            days.setdefault(day, []).append(row)
        first = now.date() - self.lake_retention
        eligible = {}
        for day, hourly in sorted(days.items()):
            end = datetime.combine(day + DAY, datetime.min.time())
            if day in compacted:
                logger.error("UTC day %s has both hourly and daily watermarks; left as is", day)
            elif first <= day < now.date() and (hot_start is None or end <= hot_start):
                eligible[day] = hourly
        return eligible

    def _compact_day(self, lake, day: date, hourly: list[tuple], present: set[str],
                     now: datetime) -> bool:
        uri = day_uri(self.base, day)
        sources = [source for _, source, _ in hourly]
        # Every hourly file of the day in the lake must be a recorded (or retired) one.
        prefix = f"{self.base}/ais/dt={day}/hour="
        known = set(sources) | set(self._read(lambda db: [u for (u,) in db.execute(
            "SELECT last_flush_uri FROM lake_watermarks WHERE starts_with(dataset, ?)",
            [f"{RETIRED_DATASET}{day}/"],
        ).fetchall()]))  # fmt: skip
        if unknown := sorted(u for u in present if u.startswith(prefix) and u not in known):
            logger.error("UTC day %s not compacted: %d unrecorded hourly files, first %s",
                         day, len(unknown), unknown[0])  # fmt: skip
            return False
        count = _copy(
            lake, uri, f"SELECT * FROM {RAW_FILES} ORDER BY mmsi, ts, source", [sources],
            row_group_size=ROW_GROUP_SIZE,
        )
        expected, written = _fingerprint(lake, sources), _fingerprint(lake, [uri])
        if written != expected or count != expected[1]:
            logger.error("UTC day %s not compacted: daily file does not match its hourly files"
                         " (%s vs %s)", day, written, expected)  # fmt: skip
            self._drop_unrecorded(uri)
            return False
        end = datetime.combine(day + DAY, datetime.min.time())

        def switch(db) -> bool:
            db.begin()
            try:
                current = db.execute(
                    """
                    SELECT dataset, last_flush_uri, row_count FROM lake_watermarks
                    WHERE starts_with(dataset, ?) ORDER BY dataset
                    """,
                    [f"{HOUR_DATASET}{day}/"],
                ).fetchall()
                late = db.execute(
                    "SELECT 1 FROM ais_positions WHERE ts < ? LIMIT 1", [end]
                ).fetchone()
                if current != hourly or late:
                    db.rollback()
                    return False
                _watermark(db, day_dataset(day), end, uri, count)
                for dataset, source, _ in hourly:
                    retired = RETIRED_DATASET + dataset.removeprefix(HOUR_DATASET)
                    _watermark(db, retired, now, source, 0)
                db.execute(
                    "DELETE FROM lake_watermarks WHERE dataset IN (SELECT unnest(?))",
                    [[dataset for dataset, _, _ in hourly]],
                )
                db.commit()
                return True
            except BaseException:
                db.rollback()
                raise

        if not self.writer.serialized(switch):
            logger.warning("UTC day %s changed while compacting; it is tried again later", day)
            self._drop_unrecorded(uri)
            return False
        logger.info("Compacted UTC day %s: %d hourly files, %d positions", day, len(sources),
                    count)  # fmt: skip
        return True

    def _drop_unrecorded(self, uri: str) -> None:
        """Delete a daily file that no watermark points to (a failed or abandoned compaction)."""
        recorded = self._read(lambda db: db.execute(
            "SELECT 1 FROM lake_watermarks WHERE last_flush_uri = ?", [uri]
        ).fetchone())  # fmt: skip
        if not recorded:
            self.delete_partitions([uri.removeprefix(f"{self.base}/")])

    def _retire(self, now: datetime) -> int:
        """Delete hourly files retired by a compaction more than ``RETIRE_GRACE`` ago."""
        retired = self._read(lambda db: [uri for (uri,) in db.execute(
            """
            SELECT last_flush_uri FROM lake_watermarks
            WHERE starts_with(dataset, ?) AND last_flushed_ts <= ?
            """,
            [RETIRED_DATASET, now - RETIRE_GRACE],
        ).fetchall()])  # fmt: skip
        if retired:
            self.delete_partitions([uri.removeprefix(f"{self.base}/") for uri in retired])
        return len(retired)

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
                files = lake_files(db, self.base, start)
                if files:
                    query += """
                        UNION SELECT longitude, latitude, ts, sog_knots
                        FROM read_parquet(?, hive_partitioning = true)
                        WHERE dt >= ? AND mmsi = ? AND ts >= ?
                    """
                    params.extend([files, start.date(), mmsi, start])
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
                files = lake_files(db, self.base, start, end)
                if files:
                    query += f"""
                        UNION SELECT {columns} FROM read_parquet(?, hive_partitioning = true)
                        WHERE dt BETWEEN ? AND ? AND mmsi = ? AND ts >= ? AND ts < ?
                    """
                    params.extend([files, start.date(), end.date(), mmsi, start, end])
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
