"""Derive port calls from historical AIS (BarentsWatch Historic, DMA daily files).

Only port calls and static vessel data leave this module; raw positions stay in a scratch DuckDB
that is deleted per day. The geofence logic is the live ``PortCallDetector``, so backfilled calls
match live detection. Static data (name, call sign, IMO, ship type, size) is counted per MMSI and
value in ``staged_static``, so ``app/ingestion/static_harvest.py`` can take the majority value over
all rows of a vessel, from the same files, without any external request.
"""

import json
import math
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import islice
from pathlib import Path

import duckdb

from app.db.bulk import bulk_insert
from app.db.connection import duckdb_config
from app.engines.port_calls import PortCallDetector, PortZone, VesselTrack
from app.ingestion.port_corrections import active_ports, terminal_zones
from app.schemas import Port, PortCall, VesselLatestState, VesselPosition

SOURCES = {
    "barentswatch_historic": "NLOD 2.0 (Kystverket/BarentsWatch)",
    "dma_ais": "Danish public data conditions (Danish Maritime Authority)",
}
# Aids to navigation, craft associated with a ship, SAR aircraft, SART/MOB/EPIRB beacons.
# Ship MMSIs start with a maritime identification digit triple 201-775; 1xx are buoys/SAR craft.
MIN_SHIP_MMSI = 201_000_000
NON_VESSEL_MMSI_PREFIXES = ("99", "98", "111", "970", "972", "974")
DEDUPE_TOLERANCE = timedelta(minutes=30)
CELL_DEGREES = 0.05
KEEP_RADIUS_FACTOR = 3  # positions kept within this many geofence radii of a port
EXCLUDED_DMA_TYPES = frozenset({"Military", "Pleasure", "Sailing"})
DMA_NAV = {
    "Under way using engine": 0,
    "At anchor": 1,
    "Not under command": 2,
    "Restricted maneuverability": 3,
    "Constrained by her draught": 4,
    "Moored": 5,
    "Aground": 6,
    "Engaged in fishing": 7,
    "Under way sailing": 8,
    "Power-driven vessel towing astern": 11,
    "Power-driven vessel pushing ahead or towing alongside": 12,
}
STAGING_DDL = """
CREATE TABLE IF NOT EXISTS progress (
    source VARCHAR, day DATE, run_id VARCHAR, completed_at TIMESTAMP, positions BIGINT,
    calls_staged BIGINT, duplicates BIGINT, PRIMARY KEY (source, day));
CREATE TABLE IF NOT EXISTS staged_calls (
    call_id VARCHAR PRIMARY KEY, mmsi BIGINT, imo BIGINT, port_id VARCHAR, arrival_ts TIMESTAMP,
    departure_ts TIMESTAMP, dwell_hours DOUBLE, detection_source VARCHAR, confidence DOUBLE,
    source VARCHAR, source_file VARCHAR, source_licence VARCHAR, run_id VARCHAR);
CREATE TABLE IF NOT EXISTS skipped_calls (
    call_id VARCHAR, mmsi BIGINT, port_id VARCHAR, arrival_ts TIMESTAMP, source VARCHAR,
    reason VARCHAR);
CREATE TABLE IF NOT EXISTS excluded_vessels (
    mmsi BIGINT, source VARCHAR, reason VARCHAR, near_port BOOLEAN, PRIMARY KEY (mmsi, source));
CREATE TABLE IF NOT EXISTS carry (source VARCHAR, mmsi BIGINT, payload VARCHAR);
CREATE TABLE IF NOT EXISTS staged_static (
    source VARCHAR, day DATE, mmsi BIGINT, field VARCHAR, value VARCHAR, n BIGINT);
"""

def _text(column: str) -> str:
    return f"nullif(trim({column}), '')"


def _positive(column: str) -> str:
    return (f"CASE WHEN TRY_CAST({column} AS DOUBLE) > 0 "
            f"THEN CAST(TRY_CAST({column} AS DOUBLE) AS VARCHAR) END")


# Counts one DMA chunk (scratch table ``raw``) into ``day_static``: Class A rows only, 'Unknown',
# 'Undefined', empty and 0 ignored, IMO only when it has seven digits.
DMA_STATIC_SQL = f"""
INSERT INTO day_static
SELECT mmsi, field, value, count(*) FROM (
    SELECT mmsi, 'name' AS field, {_text('name_txt')} AS value FROM raw WHERE mobile = 'Class A'
    UNION ALL SELECT mmsi, 'callsign', {_text('callsign_txt')} FROM raw WHERE mobile = 'Class A'
    UNION ALL SELECT mmsi, 'imo', CASE WHEN TRY_CAST(imo_txt AS BIGINT)
                                       BETWEEN 1000000 AND 9999999
                                  THEN CAST(TRY_CAST(imo_txt AS BIGINT) AS VARCHAR) END
              FROM raw WHERE mobile = 'Class A'
    UNION ALL SELECT mmsi, 'ship_type', {_text('ship_type')} FROM raw WHERE mobile = 'Class A'
    UNION ALL SELECT mmsi, 'width', {_positive('width_txt')} FROM raw WHERE mobile = 'Class A'
    UNION ALL SELECT mmsi, 'length', {_positive('length_txt')} FROM raw WHERE mobile = 'Class A'
    UNION ALL SELECT mmsi, 'draught', {_positive('draught_txt')} FROM raw WHERE mobile = 'Class A'
)
WHERE value IS NOT NULL AND lower(value) NOT IN ('unknown', 'undefined')
  AND mmsi BETWEEN 100000000 AND 999999999
GROUP BY ALL
"""


# ---- exclusion rules -------------------------------------------------------------------------


def exclusion_reason(
    *,
    ship_type: int | str | None = None,
    category: str | None = None,
    mobile: str | None = None,
    mmsi: int | None = None,
) -> str | None:
    """Why a vessel is out of scope (Class B, leisure, military, non-vessel), or None."""
    if mobile is not None and mobile != "Class A":
        return "class_b" if mobile == "Class B" else "not_a_vessel"
    if mmsi is not None and (
        mmsi < MIN_SHIP_MMSI or str(mmsi).startswith(NON_VESSEL_MMSI_PREFIXES)
    ):
        return "not_a_vessel"
    if ship_type == 35 or ship_type == "Military" or category == "Military":
        return "military"
    if ship_type in (36, 37) or ship_type in EXCLUDED_DMA_TYPES or category == "Pleasure":
        return "leisure"
    return None


# ---- duplicate rule --------------------------------------------------------------------------


def overlaps(
    existing: tuple[datetime, datetime | None], new: tuple[datetime, datetime | None]
) -> bool:
    """Overlapping interval (open end = still berthed) or arrivals within 30 minutes."""
    (e_arr, e_dep), (n_arr, n_dep) = existing, new
    if abs(e_arr - n_arr) <= DEDUPE_TOLERANCE:
        return True
    return n_arr < (e_dep or datetime.max) and e_arr < (n_dep or datetime.max)


def _naive(moment: datetime | None) -> datetime | None:
    return moment.replace(tzinfo=None) if moment else None


class CallDeduper:
    """Existing calls win. Accepted calls are registered so later sources dedupe against them."""

    def __init__(self, existing: Iterable[tuple[int, str, datetime, datetime | None]] = ()):
        self.by_key: dict[tuple[int, str], list[tuple[datetime, datetime | None]]] = defaultdict(
            list
        )
        for mmsi, port_id, arrival, departure in existing:
            self.by_key[(mmsi, port_id)].append((arrival, departure))

    def accept(self, call: PortCall) -> bool:
        key = (call.mmsi, call.port_id)
        interval = (_naive(call.arrival_ts), _naive(call.departure_ts))
        if any(overlaps(other, interval) for other in self.by_key[key]):
            return False
        self.by_key[key].append(interval)
        return True


# ---- geometry prefilter ----------------------------------------------------------------------


def port_cells(ports: Iterable[Port], zones: Iterable[PortZone] = ()) -> set[tuple[int, int]]:
    cells = set()
    circles = [(p.latitude, p.longitude, p.geofence_radius_m) for p in ports]
    circles += [(z.latitude, z.longitude, z.radius_m) for z in zones]
    for latitude, longitude, geofence_radius_m in circles:
        radius = geofence_radius_m * KEEP_RADIUS_FACTOR
        dlat = radius / 110_540
        dlon = radius / (111_320 * max(math.cos(math.radians(latitude)), 0.01))
        for cx in range(
            math.floor((latitude - dlat) / CELL_DEGREES),
            math.floor((latitude + dlat) / CELL_DEGREES) + 1,
        ):
            for cy in range(
                math.floor((longitude - dlon) / CELL_DEGREES),
                math.floor((longitude + dlon) / CELL_DEGREES) + 1,
            ):
                cells.add((cx, cy))
    return cells


# ---- detector driver with carry-over state ---------------------------------------------------


def save_state(db: duckdb.DuckDBPyConnection, source: str, detector: PortCallDetector) -> None:
    """Persist vessels that are not plainly UNDERWAY so stops spanning midnight stay one call."""
    rows = [
        (
            source,
            mmsi,
            json.dumps(
                {
                    "latest": track.latest.model_dump_json(),
                    "slow_since": track.slow_since.isoformat() if track.slow_since else None,
                    "open_call": track.open_call.model_dump_json() if track.open_call else None,
                }
            ),
        )
        for mmsi, track in detector.tracks.items()
        if track.latest.port_state != "UNDERWAY" or track.slow_since
    ]
    db.execute("DELETE FROM carry WHERE source = ?", [source])
    if rows:
        db.executemany("INSERT INTO carry VALUES (?, ?, ?)", rows)


def load_state(db: duckdb.DuckDBPyConnection, source: str, detector: PortCallDetector) -> None:
    for mmsi, payload in db.execute(
        "SELECT mmsi, payload FROM carry WHERE source = ?", [source]
    ).fetchall():
        data = json.loads(payload)
        detector.tracks[mmsi] = VesselTrack(
            VesselLatestState.model_validate_json(data["latest"]),
            datetime.fromisoformat(data["slow_since"]) if data["slow_since"] else None,
            PortCall.model_validate_json(data["open_call"]) if data["open_call"] else None,
        )


def drop_vessels(detector: PortCallDetector, mmsis: set[int]) -> None:
    for mmsi in mmsis:
        detector.tracks.pop(mmsi, None)


def run_positions(
    detector: PortCallDetector,
    rows: Iterable[tuple],
    source: str,
    imos: dict[int, int],
    cutoff: datetime | None = None,
) -> tuple[list[PortCall], int]:
    """rows: (mmsi, ts, latitude, longitude, sog_knots, nav_status), ordered by ts."""
    finished: list[PortCall] = []
    count = 0
    for mmsi, ts, lat, lon, sog, nav in rows:
        if cutoff and ts >= cutoff:
            break
        try:
            position = VesselPosition(
                mmsi=mmsi,
                ts=ts,
                latitude=lat,
                longitude=lon,
                sog_knots=sog,
                nav_status=nav if nav is not None and 0 <= nav <= 15 else None,
                source=source,
            )
        except ValueError:
            continue
        count += 1
        _, event = detector.observe(position, imo=imos.get(mmsi))
        if event and event.departure_ts is not None:
            finished.append(event)
    return finished, count


# ---- staging --------------------------------------------------------------------------------


@dataclass
class Backfill:
    staging: duckdb.DuckDBPyConnection
    ports: list[Port]
    run_id: str
    live_start: datetime
    categories: dict[int, str] = field(default_factory=dict)
    imos: dict[int, int] = field(default_factory=dict)
    deduper: CallDeduper = field(default_factory=CallDeduper)

    def __post_init__(self):
        self.staging.execute(STAGING_DDL)
        self.ports = active_ports(self.ports)
        self.zones = terminal_zones()
        self.cells = port_cells(self.ports, self.zones)
        # Calls staged by a previous run are also existing calls.
        self.deduper = CallDeduper(self.deduper_rows())

    def deduper_rows(self):
        return self.staging.execute(
            "SELECT mmsi, port_id, arrival_ts, departure_ts FROM staged_calls"
        ).fetchall()

    def is_done(self, source: str, day: date) -> bool:
        return bool(
            self.staging.execute(
                "SELECT 1 FROM progress WHERE source = ? AND day = ?", [source, day]
            ).fetchone()
        )

    def detector(self, source: str) -> PortCallDetector:
        detector = PortCallDetector(self.ports, zones=self.zones)
        load_state(self.staging, source, detector)
        return detector

    def excluded(self, source: str) -> set[int]:
        return {
            m
            for (m,) in self.staging.execute(
                "SELECT mmsi FROM excluded_vessels WHERE source = ?", [source]
            ).fetchall()
        }

    def exclude(self, source: str, flagged: dict[int, str], near: set[int]) -> None:
        for mmsi, reason in flagged.items():
            self.staging.execute(
                "INSERT INTO excluded_vessels VALUES (?, ?, ?, ?) "
                "ON CONFLICT (mmsi, source) DO UPDATE "
                "SET near_port = excluded_vessels.near_port OR EXCLUDED.near_port",
                [mmsi, source, reason, mmsi in near],
            )

    def stage_calls(self, source: str, calls: list[PortCall]) -> tuple[int, int]:
        added = duplicates = 0
        for call in sorted(calls, key=lambda c: c.arrival_ts):
            if _naive(call.arrival_ts) >= self.live_start or not self.deduper.accept(call):
                duplicates += 1
                self.staging.execute(
                    "INSERT INTO skipped_calls VALUES (?, ?, ?, ?, ?, 'overlaps_existing')",
                    [call.call_id, call.mmsi, call.port_id, _naive(call.arrival_ts), source],
                )
                continue
            file = (
                f"aisdk-{call.arrival_ts:%Y-%m-%d}.zip"
                if source == "dma_ais"
                else "historic.ais.barentswatch.no/v1/historic/tracks"
            )
            self.staging.execute(
                "INSERT INTO staged_calls VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    call.call_id,
                    call.mmsi,
                    call.imo,
                    call.port_id,
                    _naive(call.arrival_ts),
                    _naive(call.departure_ts),
                    call.dwell_hours,
                    call.detection_source,
                    call.confidence,
                    source,
                    file,
                    SOURCES[source],
                    self.run_id,
                ],
            )
            added += 1
        return added, duplicates

    def stage_static(self, source: str, day: date, scratch: duckdb.DuckDBPyConnection) -> int:
        """Keep the day's static value counts of vessels that are not excluded."""
        rows = scratch.execute(
            "SELECT ?, ?, mmsi, field, value, sum(n) FROM day_static "
            "WHERE mmsi NOT IN (SELECT mmsi FROM flagged) GROUP BY ALL", [source, day],
        ).fetchall()
        bulk_insert(self.staging, "staged_static",
                    ("source", "day", "mmsi", "field", "value", "n"), rows)
        return len(rows)

    def complete(self, source: str, day: date, positions: int, added: int, duplicates: int) -> None:
        self.staging.execute(
            "INSERT INTO progress VALUES (?, ?, ?, now(), ?, ?, ?)",
            [source, day, self.run_id, positions, added, duplicates],
        )

    def process_day(
        self,
        source: str,
        day: date,
        load: Callable[[duckdb.DuckDBPyConnection], dict[int, str]],
        scratch: duckdb.DuckDBPyConnection,
    ) -> tuple[int, int, int]:
        """``load`` fills scratch ``day_rows`` and returns {mmsi: reason} flags for the day."""
        if self.is_done(source, day):
            return 0, 0, 0
        flags = {**{m: "known" for m in self.excluded(source)}, **load(scratch)}
        for mmsi in scratch.execute("SELECT DISTINCT mmsi FROM day_rows").fetchall():
            reason = exclusion_reason(category=self.categories.get(mmsi[0]), mmsi=mmsi[0])
            if reason:
                flags.setdefault(mmsi[0], reason)
        if flags:
            scratch.executemany("INSERT INTO flagged VALUES (?, ?)", list(flags.items()))
        near = {m for (m,) in scratch.execute("SELECT DISTINCT mmsi FROM day_rows").fetchall()}
        self.exclude(source, {m: r for m, r in flags.items() if r != "known"}, near)
        detector = self.detector(source)
        drop_vessels(detector, set(flags))
        cursor = scratch.execute(
            "SELECT mmsi, ts, latitude, longitude, sog_knots, nav_status FROM day_rows "
            "WHERE mmsi NOT IN (SELECT mmsi FROM flagged) ORDER BY ts, mmsi"
        )
        rows = iter(lambda: cursor.fetchmany(50_000), [])
        finished, positions = [], 0
        for batch in rows:
            done, count = run_positions(detector, batch, source, self.imos, self.live_start)
            finished += done
            positions += count
        added, duplicates = self.stage_calls(source, finished)
        self.stage_static(source, day, scratch)
        save_state(self.staging, source, detector)
        self.complete(source, day, positions, added, duplicates)
        return positions, added, duplicates


# ---- loaders ---------------------------------------------------------------------------------


def _cells_table(scratch: duckdb.DuckDBPyConnection, cells: set[tuple[int, int]]) -> None:
    scratch.execute("CREATE OR REPLACE TABLE cells (cx INTEGER, cy INTEGER)")
    scratch.executemany("INSERT INTO cells VALUES (?, ?)", sorted(cells))


def _new_scratch(scratch: duckdb.DuckDBPyConnection) -> None:
    scratch.execute("""
        CREATE OR REPLACE TABLE day_rows (mmsi BIGINT, ts TIMESTAMP, latitude DOUBLE,
            longitude DOUBLE, sog_knots DOUBLE, nav_status INTEGER);
        CREATE OR REPLACE TABLE flagged (mmsi BIGINT, reason VARCHAR);
        CREATE OR REPLACE TABLE day_static (mmsi BIGINT, field VARCHAR, value VARCHAR, n BIGINT);
    """)


def load_barentswatch_day(
    scratch: duckdb.DuckDBPyConnection,
    cells: set[tuple[int, int]],
    parquet_glob: str,
    day: date,
) -> dict[int, str]:
    _new_scratch(scratch)
    _cells_table(scratch, cells)
    start, end = (
        datetime.combine(day, datetime.min.time()),
        datetime.combine(day + timedelta(1), datetime.min.time()),
    )
    scratch.execute(
        f"""
        INSERT INTO day_rows
        SELECT mmsi, ts, latitude, longitude, sog_knots, nav_status
        FROM read_parquet(?) p JOIN cells c
          ON c.cx = floor(p.latitude / {CELL_DEGREES})
          AND c.cy = floor(p.longitude / {CELL_DEGREES})
        WHERE ts >= ? AND ts < ?
        """,
        [parquet_glob, start, end],
    )
    scratch.execute(
        """
        INSERT INTO day_static
        SELECT mmsi, field, value, count(*) FROM (
            SELECT mmsi, 'name' AS field, nullif(trim(name), '') AS value
            FROM read_parquet(?) WHERE ts >= ? AND ts < ?
            UNION ALL SELECT mmsi, 'ais_ship_type', CAST(ship_type AS VARCHAR)
            FROM read_parquet(?) WHERE ts >= ? AND ts < ? AND ship_type BETWEEN 1 AND 99
        ) WHERE value IS NOT NULL AND lower(value) NOT IN ('unknown', 'undefined')
        GROUP BY ALL
        """,
        [parquet_glob, start, end, parquet_glob, start, end],
    )
    flagged = scratch.execute(
        "SELECT DISTINCT mmsi, ship_type FROM read_parquet(?) WHERE ship_type IN (35, 36, 37)",
        [parquet_glob],
    ).fetchall()
    flags = {mmsi: exclusion_reason(ship_type=t) for mmsi, t in flagged}
    for mmsi, reason in flags.items():
        scratch.execute("INSERT INTO flagged VALUES (?, ?)", [mmsi, reason])
    return {m: r for m, r in flags.items() if r}


def dma_chunks(zip_path: Path, chunk_lines: int, tmp_dir: Path) -> Iterable[Path]:
    """Stream the single CSV member of the zip in line chunks without extracting it."""
    with zipfile.ZipFile(zip_path) as archive:
        (member,) = [i for i in archive.infolist() if not i.is_dir()]
        with archive.open(member) as handle:
            header = handle.readline()
            index = 0
            while lines := list(islice(handle, chunk_lines)):
                path = tmp_dir / f"chunk-{index % 2}.csv"
                path.write_bytes(header + b"".join(lines))
                yield path
                index += 1
    for leftover in tmp_dir.glob("chunk-*.csv"):
        leftover.unlink()


def load_dma_day(
    scratch: duckdb.DuckDBPyConnection,
    cells: set[tuple[int, int]],
    zip_path: Path,
    tmp_dir: Path,
    chunk_lines: int = 1_000_000,
) -> dict[int, str]:
    _new_scratch(scratch)
    _cells_table(scratch, cells)
    scratch.execute("CREATE OR REPLACE TABLE nav_map (name VARCHAR, code INTEGER)")
    scratch.executemany("INSERT INTO nav_map VALUES (?, ?)", list(DMA_NAV.items()))
    types = ", ".join(f"'{t}'" for t in sorted(EXCLUDED_DMA_TYPES))
    for chunk in dma_chunks(zip_path, chunk_lines, tmp_dir):
        scratch.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE raw AS
            SELECT strptime("# Timestamp", '%d/%m/%Y %H:%M:%S') AS ts, "Type of mobile" AS mobile,
                   TRY_CAST(MMSI AS BIGINT) AS mmsi, TRY_CAST(Latitude AS DOUBLE) AS latitude,
                   TRY_CAST(Longitude AS DOUBLE) AS longitude,
                   "Navigational status" AS nav, TRY_CAST(SOG AS DOUBLE) AS sog,
                   "Ship type" AS ship_type, "IMO" AS imo_txt, "Callsign" AS callsign_txt,
                   "Name" AS name_txt, "Width" AS width_txt, "Length" AS length_txt,
                   "Draught" AS draught_txt
            FROM read_csv(?, header = true, all_varchar = true, ignore_errors = true,
                          columns = {{{", ".join(f"'{c}': 'VARCHAR'" for c in _all_columns())}}})
            """,
            [str(chunk)],
        )
        scratch.execute(DMA_STATIC_SQL)
        scratch.execute(f"""
            INSERT INTO flagged
            SELECT DISTINCT mmsi, CASE WHEN mobile = 'Class B' THEN 'class_b'
                WHEN ship_type = 'Military' THEN 'military' ELSE 'leisure' END
            FROM raw WHERE mmsi IS NOT NULL AND (mobile = 'Class B' OR ship_type IN ({types}))
        """)
        scratch.execute(f"""
            INSERT INTO day_rows
            SELECT mmsi, ts, latitude, longitude, sog, m.code
            FROM raw r JOIN cells c
              ON c.cx = floor(r.latitude / {CELL_DEGREES})
              AND c.cy = floor(r.longitude / {CELL_DEGREES})
            LEFT JOIN nav_map m ON m.name = r.nav
            WHERE mobile IN ('Class A', 'Class B')
              AND mmsi BETWEEN 100000000 AND 999999999
              AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
              AND latitude <> 91 AND longitude <> 181 AND ts IS NOT NULL
        """)
    return dict(
        scratch.execute("SELECT mmsi, any_value(reason) FROM flagged GROUP BY mmsi").fetchall()
    )


def _all_columns() -> tuple[str, ...]:
    return (
        "# Timestamp",
        "Type of mobile",
        "MMSI",
        "Latitude",
        "Longitude",
        "Navigational status",
        "ROT",
        "SOG",
        "COG",
        "Heading",
        "IMO",
        "Callsign",
        "Name",
        "Ship type",
        "Cargo type",
        "Width",
        "Length",
        "Type of position fixing device",
        "Draught",
        "Destination",
        "ETA",
        "Data source type",
        "A",
        "B",
        "C",
        "D",
    )


# ---- CLI -------------------------------------------------------------------------------------


def _context(args) -> Backfill:
    with duckdb.connect(args.ports_db, read_only=True, config=duckdb_config()) as db:
        ports = [
            Port.model_validate(
                dict(
                    zip(
                        [d[0] for d in db.execute("SELECT * FROM ports LIMIT 0").description],
                        row,
                        strict=True,
                    )
                )
            )
            for row in db.execute("SELECT * FROM ports").fetchall()
        ]
        vessels = db.execute("SELECT mmsi, imo, vessel_category FROM vessels").fetchall()
        existing = db.execute(
            "SELECT mmsi, port_id, arrival_ts, departure_ts FROM port_calls"
        ).fetchall()
    staging = duckdb.connect(str(args.staging), config=duckdb_config())
    return Backfill(
        staging,
        ports,
        args.run_id,
        datetime.fromisoformat(args.live_start),
        categories={m: c for m, _, c in vessels if c},
        imos={m: i for m, i, _ in vessels if i},
        deduper=CallDeduper(existing),
    )


def main() -> None:
    import argparse
    import logging
    import shutil
    import urllib.request

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=sorted(SOURCES))
    parser.add_argument("--ports-db", required=True, help="read-only copy of the hot buffer")
    parser.add_argument("--staging", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--live-start", required=True, help="first UTC timestamp live detection covers"
    )
    parser.add_argument("--from-day", required=True, type=date.fromisoformat)
    parser.add_argument("--to-day", required=True, type=date.fromisoformat)
    parser.add_argument("--bw-glob")
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--memory-limit", default="3GB")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    log = logging.getLogger("backfill")
    args.work_dir.mkdir(parents=True, exist_ok=True)
    bf = _context(args)
    day = args.from_day
    while day <= args.to_day:
        if bf.is_done(args.source, day):
            day += timedelta(1)
            continue
        scratch_path = args.work_dir / "day.duckdb"
        scratch_path.unlink(missing_ok=True)
        zip_path = args.work_dir / f"aisdk-{day}.zip"
        try:
            if args.source == "dma_ais":
                url = f"http://aisdata.ais.dk/aisdk-{day}.zip"
                try:
                    with (
                        urllib.request.urlopen(url, timeout=60) as src,
                        open(zip_path, "wb") as dst,
                    ):
                        shutil.copyfileobj(src, dst, 1 << 20)
                except OSError as exc:
                    log.warning("%s unavailable (%s); stopping", url, exc)
                    break
            with duckdb.connect(
                str(scratch_path), config={**duckdb_config(), "memory_limit": args.memory_limit}
            ) as scratch:
                if args.source == "dma_ais":
                    load = lambda s: load_dma_day(s, bf.cells, zip_path, args.work_dir)  # noqa: E731
                else:
                    load = lambda s: load_barentswatch_day(s, bf.cells, args.bw_glob, day)  # noqa: E731
                positions, added, duplicates = bf.process_day(args.source, day, load, scratch)
            log.info(
                "%s %s positions=%d calls_added=%d duplicates=%d",
                args.source,
                day,
                positions,
                added,
                duplicates,
            )
        finally:
            zip_path.unlink(missing_ok=True)
            scratch_path.unlink(missing_ok=True)
        day += timedelta(1)


if __name__ == "__main__":
    main()
