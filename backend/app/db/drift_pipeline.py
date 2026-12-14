"""Batched, idempotent Silver/Gold stationary-drift cleaning over the Bronze position table.

Bronze (``ais_positions``) is only read. Per window the SQL layer deduplicates sources,
validates coordinates and flags single-ping teleports with window functions; Python streams
the result one vessel at a time through ``VesselDrift`` and writes Silver/Gold through the
single-writer ``BatchWriter``. Memory is bounded by the window length and the vessel batch.
"""

import argparse
import logging
import resource
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import groupby
from pathlib import Path

import duckdb

from app.config import Settings
from app.db.writer import BatchWriter
from app.engines.drift import GOLD_COLUMNS, KN_PER_MS, SILVER_COLUMNS, DriftConfig, VesselDrift

logger = logging.getLogger(__name__)
SCHEMA = Path(__file__).with_name("silver_gold.sql")
STATE_COLUMNS = (
    "mmsi", "last_ts", "last_lat", "last_lon", "phase", "first_ts", "origin_lat", "origin_lon",
    "ping_count", "sum_east_m", "sum_north_m", "max_drift_m", "radius_m", "service", "ref_ts",
    "ref_east_m", "ref_north_m", "last_emit_ts", "last_ping", "pending", "suspect", "suspect_ts",
)  # fmt: skip
STREAM_CHUNK = 20_000
WRITE_BATCH = 20_000
KEEP_CHECKPOINTS = 8
EARTH_RADIUS_M = 6_371_008.8


def _haversine(lat1: str, lon1: str, lat2: str, lon2: str) -> str:
    return (
        f"(2 * {EARTH_RADIUS_M} * asin(least(1, sqrt("
        f"pow(sin(radians({lat2} - {lat1}) / 2), 2) + cos(radians({lat1})) * cos(radians({lat2}))"
        f" * pow(sin(radians({lon2} - {lon1}) / 2), 2)))))"
    )


# Bronze rows for one window and vessel batch, with teleports flagged. Context rows carry each
# vessel's last accepted ping in from the previous window; rows at or after $window_end are
# read only so the final pings of the window can be judged against their successor.
WINDOW_SQL = f"""
WITH raw AS (
    SELECT mmsi, ts, latitude AS lat, longitude AS lon, sog_knots AS sog, cog_deg AS cog,
           heading_deg AS hdg, nav_status AS nav, source, FALSE AS ctx
    FROM {{bronze}}
    WHERE ts >= $window_start AND ts < $lead_end AND mmsi IN (SELECT unnest($vessels))
      AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
      AND latitude <> 91 AND longitude <> 181
    UNION ALL
    SELECT mmsi, last_ts, last_lat, last_lon, NULL, NULL, NULL, NULL, '', TRUE
    FROM silver_stay_state
    WHERE as_of = $window_start AND last_ts IS NOT NULL AND mmsi IN (SELECT unnest($vessels))
), dedup AS (
    SELECT * FROM raw
    QUALIFY row_number() OVER (PARTITION BY mmsi, ts ORDER BY ctx DESC, source) = 1
), legs AS (
    SELECT *, lag(lat) OVER w AS plat, lag(lon) OVER w AS plon, lag(ts) OVER w AS pts,
           lead(lat) OVER w AS nlat, lead(lon) OVER w AS nlon, lead(ts) OVER w AS nts
    FROM dedup WINDOW w AS (PARTITION BY mmsi ORDER BY ts)
), measured AS (
    SELECT *,
        {_haversine("plat", "plon", "lat", "lon")} AS d_prev,
        {_haversine("lat", "lon", "nlat", "nlon")} AS d_next,
        {_haversine("plat", "plon", "nlat", "nlon")} AS d_skip,
        (epoch_us(ts) - epoch_us(pts)) / 1e6 AS t_prev,
        (epoch_us(nts) - epoch_us(ts)) / 1e6 AS t_next,
        (epoch_us(nts) - epoch_us(pts)) / 1e6 AS t_skip
    FROM legs
)
SELECT mmsi, ts, lat, lon, sog, cog, hdg, nav, source,
    (pts IS NOT NULL AND nts IS NOT NULL AND t_prev > 0 AND t_next > 0
     AND d_prev >= $jump AND d_next >= $jump
     AND d_prev / t_prev > $teleport AND d_next / t_next > $teleport
     AND d_skip / t_skip <= $teleport) AS teleport
FROM measured WHERE NOT ctx AND ts < $window_end
ORDER BY mmsi, ts
"""


@dataclass
class RunStats:
    start: datetime | None = None
    end: datetime | None = None
    windows: int = 0
    bronze_rows: int = 0
    silver_rows: int = 0
    glitches: int = 0
    strays: int = 0
    stays_closed: int = 0
    seconds: float = 0.0
    peak_rss_mb: float = 0.0


def ensure_schema(db: duckdb.DuckDBPyConnection) -> None:
    db.execute(SCHEMA.read_text())


def _unnest_select(columns: tuple[str, ...]) -> str:
    return ", ".join(f"unnest(?) AS {name}" for name in columns)


def _lists(rows: list[tuple]) -> list[list]:
    return [list(column) for column in zip(*rows, strict=True)]


def _insert(db, table: str, columns: tuple[str, ...], rows: list[tuple], *, replace=False):
    if not rows:
        return
    verb = "INSERT OR REPLACE" if replace else "INSERT"
    db.execute(
        f"{verb} INTO {table} ({', '.join(columns)}) SELECT {_unnest_select(columns)}",
        _lists(rows),
    )


def _floor_hour(moment: datetime) -> datetime:
    return moment.replace(minute=0, second=0, microsecond=0)


def _batches[T](items: list[T], size: int) -> Iterator[list[T]]:
    for index in range(0, len(items), size):
        yield items[index : index + size]


def peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


class DriftPipeline:
    def __init__(
        self,
        writer: BatchWriter,
        config: DriftConfig | None = None,
        *,
        bronze: str = "ais_positions",
        vessel_batch: int = 1000,
    ):
        self.writer = writer
        self.config = config or DriftConfig()
        self.bronze = bronze
        self.vessel_batch = vessel_batch
        writer.serialized(ensure_schema)

    # --- planning -------------------------------------------------------------------------

    def _read(self, sql: str, parameters=None) -> list[tuple]:
        with self.writer.db.cursor() as reader:
            return reader.execute(sql, parameters).fetchall()

    def watermark(self) -> datetime | None:
        return self._read("SELECT max(as_of) FROM silver_checkpoints")[0][0]

    def _default_bounds(self) -> tuple[datetime, datetime]:
        first, last = self._read(f"SELECT min(ts), max(ts) FROM {self.bronze}")[0]
        if first is None:
            raise ValueError("No Bronze positions to process")
        return _floor_hour(first), _floor_hour(datetime.now(UTC).replace(tzinfo=None))

    def run(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
        *,
        window: timedelta = timedelta(hours=6),
        rewind: bool = False,
    ) -> RunStats:
        """Process [start, end) in windows. Naive datetimes are UTC.

        Defaults: continue from the watermark up to the top of the current hour. Starting
        before the watermark recomputes from there; unless that run reaches the old watermark,
        pass ``rewind=True`` to confirm that later Silver/Gold output may be discarded.
        """
        default_start, default_end = self._default_bounds() if (start is None or end is None) else (
            None, None
        )
        mark = self.watermark()
        start = start or mark or default_start
        end = end or default_end
        if end <= start:
            return RunStats()
        if mark is not None and start != mark:
            known = self._resumable()
            if start not in known:
                raise ValueError(f"No checkpoint at {start}; resume at {mark} or a recorded window")
            if end < mark and not rewind:
                raise ValueError("Rerunning an earlier window would discard later output; rewind")
            self._rewind(start)
        stats = RunStats(start=start, end=end)
        began = time.monotonic()
        cursor = start
        while cursor < end:
            upto = min(cursor + window, end)
            self._window(cursor, upto, stats)
            cursor = upto
        stats.seconds = time.monotonic() - began
        stats.peak_rss_mb = peak_rss_mb()
        return stats

    def _resumable(self) -> set[datetime]:
        """Boundaries whose carried state is still stored, including the cold start."""
        rows = self._read(
            "SELECT as_of, window_start FROM silver_checkpoints ORDER BY as_of DESC"
        )
        known = {as_of for as_of, _ in rows[:KEEP_CHECKPOINTS]}
        if len(rows) <= KEEP_CHECKPOINTS:
            known.add(rows[-1][1])
        return known

    def _rewind(self, start: datetime) -> None:
        """Drop everything derived at or after `start`, including late-resolved pending pings."""

        def operation(db):
            # Pings carried unwritten (pending candidates, a held suspect) may predate `start`.
            (pending,) = db.execute(
                """SELECT min(ts) FROM (
                       SELECT first_ts AS ts FROM silver_stay_state
                       WHERE as_of = $s AND phase = 'pending'
                       UNION ALL SELECT suspect_ts FROM silver_stay_state WHERE as_of = $s)""",
                {"s": start},
            ).fetchone()
            low = min(start, pending) if pending else start
            db.execute("DELETE FROM silver_ais_positions WHERE ts >= ?", [low])
            db.execute("DELETE FROM gold_stationary_stays WHERE entered_at >= ?", [low])
            db.execute("DELETE FROM silver_stay_state WHERE as_of > ?", [start])
            db.execute("DELETE FROM silver_checkpoints WHERE as_of > ?", [start])

        self.writer.serialized(operation)

    # --- one window -----------------------------------------------------------------------

    def _window(self, start: datetime, end: datetime, stats: RunStats) -> None:
        # A rerun of this exact window starts from its own opening state: clear its outputs.
        if self._read("SELECT 1 FROM silver_checkpoints WHERE as_of = ?", [end]):
            self._rewind(start)
        mmsis = [
            row[0]
            for row in self._read(
                f"""SELECT DISTINCT mmsi FROM {self.bronze} WHERE ts >= ? AND ts < ?
                    UNION SELECT mmsi FROM silver_stay_state WHERE as_of = ?
                    ORDER BY mmsi""",
                [start, end, start],
            )
        ]
        window_stats = RunStats()
        pending_meta: dict[tuple[int, datetime], tuple] = {}
        pending_kinds: list[tuple] = []
        for batch in _batches(mmsis, self.vessel_batch):
            self._batch(batch, start, end, window_stats, pending_meta, pending_kinds)
        self.writer.serialized(lambda db: self._apply_updates(db, pending_meta, pending_kinds))

        def finish(db):
            _insert(
                db,
                "silver_checkpoints",
                ("as_of", "window_start", "bronze_rows", "silver_rows", "glitches", "strays",
                 "stays_closed"),
                [(end, start, window_stats.bronze_rows, window_stats.silver_rows,
                  window_stats.glitches, window_stats.strays, window_stats.stays_closed)],
            )  # fmt: skip
            keep = db.execute(
                "SELECT as_of FROM silver_checkpoints ORDER BY as_of DESC LIMIT 1 OFFSET ?",
                [KEEP_CHECKPOINTS - 1],
            ).fetchone()
            if keep:
                db.execute("DELETE FROM silver_stay_state WHERE as_of < ?", [keep[0]])

        self.writer.serialized(finish)
        stats.windows += 1
        for name in ("bronze_rows", "silver_rows", "glitches", "strays", "stays_closed"):
            setattr(stats, name, getattr(stats, name) + getattr(window_stats, name))

    def _batch(self, batch, start, end, stats, pending_meta, pending_kinds) -> None:
        statics = {
            mmsi: (length, ship_type)
            for mmsi, length, ship_type in self._read(
                "SELECT mmsi, length_m, ais_ship_type FROM vessels"
                " WHERE mmsi IN (SELECT unnest(?::BIGINT[]))",
                [batch],
            )
        }
        states = {
            row[0]: dict(zip(STATE_COLUMNS, row, strict=True))
            for row in self._read(
                f"SELECT {', '.join(STATE_COLUMNS)} FROM silver_stay_state"
                " WHERE as_of = ? AND mmsi IN (SELECT unnest(?::BIGINT[]))",
                [start, batch],
            )
        }
        silver: list[tuple] = []
        gold: list[tuple] = []
        carried: list[tuple] = []

        def settle(machine: VesselDrift) -> None:
            state = machine.finish_window(end)
            if state:
                carried.append(tuple(state.get(name) for name in STATE_COLUMNS))
            new_silver, new_gold = machine.drain()
            silver.extend(new_silver)
            gold.extend(new_gold)
            pending_meta.update(machine.meta)
            pending_kinds.extend(machine.kinds)
            stats.stays_closed += machine.stays_closed
            stats.strays += machine.strays
            stats.silver_rows += len(new_silver)

        def flush() -> None:
            rows, gold_rows = silver[:], gold[:]
            silver.clear()
            gold.clear()

            def write(db):
                _insert(db, "silver_ais_positions", SILVER_COLUMNS, rows)
                _insert(db, "gold_stationary_stays", GOLD_COLUMNS, gold_rows, replace=True)

            self.writer.serialized(write)

        cfg = self.config
        parameters = {
            "window_start": start,
            "window_end": end,
            "lead_end": end + timedelta(seconds=cfg.teleport_lead_s),
            "vessels": batch,
            "jump": cfg.teleport_min_jump_m,
            "teleport": cfg.teleport_speed_kn / KN_PER_MS,
        }
        seen: set[int] = set()
        with self.writer.db.cursor() as reader:
            reader.execute(WINDOW_SQL.format(bronze=self.bronze), parameters)
            for mmsi, rows in groupby(_stream(reader), key=lambda row: row[0]):
                seen.add(mmsi)
                length, ship_type = statics.get(mmsi, (None, None))
                machine = VesselDrift.resume(cfg, mmsi, length, ship_type, states.get(mmsi))
                for _, *ping, teleport in rows:
                    stats.bronze_rows += 1
                    if teleport:
                        stats.glitches += 1
                    else:
                        machine.feed(tuple(ping))
                settle(machine)
                if len(silver) >= WRITE_BATCH:
                    flush()
        for mmsi in states.keys() - seen:  # carried vessels that sent nothing this window
            length, ship_type = statics.get(mmsi, (None, None))
            settle(VesselDrift.resume(cfg, mmsi, length, ship_type, states[mmsi]))
        flush()

        def checkpoint(db):
            _insert(db, "silver_stay_state", ("as_of", *STATE_COLUMNS),
                    [(end, *row) for row in carried])  # fmt: skip

        self.writer.serialized(checkpoint)

    @staticmethod
    def _apply_updates(db, meta: dict, kinds: list[tuple]) -> None:
        if meta:
            rows = [(mmsi, entered, *values) for (mmsi, entered), values in meta.items()]
            names = ("mmsi", "entered", "n", "lat", "lon", "drift", "stop")
            db.execute(
                f"""UPDATE silver_ais_positions AS s SET collapsed_ping_count = m.n,
                    centroid_lat = m.lat, centroid_lon = m.lon, max_drift_m = m.drift,
                    stop_type = m.stop
                    FROM (SELECT {_unnest_select(names)}) AS m
                    WHERE s.mmsi = m.mmsi AND s.stay_entered_at = m.entered
                      AND s.stay_entered_at >= ?""",
                [*_lists(rows), min(row[1] for row in rows)],
            )
        if kinds:
            db.execute(
                f"""UPDATE silver_ais_positions AS s SET record_kind = m.kind
                    FROM (SELECT {_unnest_select(("mmsi", "ts", "kind"))}) AS m
                    WHERE s.mmsi = m.mmsi AND s.ts = m.ts""",
                _lists(kinds),
            )


def _stream(reader) -> Iterable[tuple]:
    while rows := reader.fetchmany(STREAM_CHUNK):
        yield from rows


def report(db: duckdb.DuckDBPyConnection, start: datetime, end: datetime, bronze: str) -> dict:
    """Compression and stay breakdown for a window, read from the tables."""
    (bronze_rows, vessels) = db.execute(
        f"SELECT count(*), count(DISTINCT mmsi) FROM {bronze} WHERE ts >= ? AND ts < ?",
        [start, end],
    ).fetchone()
    (silver_rows,) = db.execute(
        "SELECT count(*) FROM silver_ais_positions WHERE ts >= ? AND ts < ?", [start, end]
    ).fetchone()
    kinds = dict(
        db.execute(
            "SELECT record_kind, count(*) FROM silver_ais_positions WHERE ts >= ? AND ts < ?"
            " GROUP BY 1",
            [start, end],
        ).fetchall()
    )
    stays = db.execute(
        """SELECT stay_type, is_open, count(*), count(DISTINCT mmsi), sum(duration_s) / 3600,
                  quantile_cont(duration_s, 0.5) / 3600, sum(ping_count)
           FROM gold_stationary_stays WHERE departed_at >= ? AND entered_at < ?
           GROUP BY 1, 2 ORDER BY 1, 2""",
        [start, end],
    ).fetchall()
    return {
        "bronze_rows": bronze_rows,
        "bronze_vessels": vessels,
        "silver_rows": silver_rows,
        "reduction_pct": round(100 * (1 - silver_rows / bronze_rows), 2) if bronze_rows else 0,
        "silver_kinds": kinds,
        "stays": stays,
    }


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo else parsed


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build Silver/Gold stationary-stay tables")
    parser.add_argument("--database", type=Path, help="DuckDB file (default: DUCKDB_PATH setting)")
    parser.add_argument("--start", type=_parse_time, help="UTC ISO time; default: watermark")
    parser.add_argument("--end", type=_parse_time, help="UTC ISO time; default: current hour")
    parser.add_argument("--window-hours", type=float, default=6.0)
    parser.add_argument("--vessel-batch", type=int, default=1000)
    parser.add_argument("--memory-limit", help="DuckDB memory_limit for this process, e.g. 2GB")
    parser.add_argument("--rewind", action="store_true", help="allow discarding later output")
    args = parser.parse_args(argv)

    settings = Settings()
    if args.database:
        settings = settings.model_copy(
            update={"duckdb_path": args.database.expanduser().resolve()}
        )
    writer = BatchWriter.open(settings)
    try:
        if args.memory_limit:
            writer.db.execute("SET memory_limit = ?", [args.memory_limit])
        pipeline = DriftPipeline(writer, vessel_batch=args.vessel_batch)
        stats = pipeline.run(
            args.start, args.end, window=timedelta(hours=args.window_hours), rewind=args.rewind
        )
        print(stats)
        if stats.windows:
            print(report(writer.db, stats.start, stats.end, pipeline.bronze))
    finally:
        writer.db.close()


if __name__ == "__main__":
    main()
