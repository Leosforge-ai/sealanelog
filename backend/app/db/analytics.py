"""Aggregates for the public analysis pages (``/analysis`` and ``/analysis/heatmap``).

Run by the Silver/Gold job (every ``SILVER_GOLD_INTERVAL_MIN``, 6 h by default) through the single
writer. Each run:

1. **Stays get their port.** A Gold stay that overlaps a port call of the same ship gets that
   call's port in ``gold_stationary_stays.port_id`` (the call with the most overlap). An anchorage
   stay that overlaps no call, ends at most ``WAITING_BEFORE`` before a call's arrival and lies
   within ``WAITING_RADIUS_M`` of that port's point is the ship *waiting* for that call. Both
   links are listed in ``stay_ports``.
2. **Which calls are cleared for commercial use** (``call_sources``, decided once per call):
   calls from Digitraffic, the Hong Kong Marine Department and the historic backfills are; a
   call detected from live positions is when every cleaned position of the ship within an hour of
   its arrival came from a cleared source. Calls with no such positions are not.
3. **Time and CO2 in port** (``call_emissions``, rebuilt): hours at berth and at anchor inside
   the call from its stays, the rest of the call (slow or moving inside the port, counted at
   anchored loads), and the hours waiting at anchor outside it; CO2 of auxiliary engines and
   boilers for each, with a low-high band, for cargo ships, tankers and passenger ships only.
   Calls without stays (before cleaned tracks started, Hong Kong lists) count their whole time
   at berth loads with a wider band.
4. **Aggregates** per fixed window (last 7 and 30 days, every calendar month, everything) and
   per variant (all sources, or cleared sources only), ending at UTC midnight. A cell with fewer
   than ``MIN_SHIPS`` distinct ships is folded into "other" or left out, and counted. A class
   row is withheld too when its total minus the published class rows would leave one to four
   ships (``_protect_remainders``).
5. **Heat map**: ship-hours, positions and modelled CO2 per grid cell, from the cleaned track.
   Day rows are added for every closed day; window cells are recomputed while the cleaned track
   still covers the window (90 days), and kept after. A 1° cell is withheld when its hidden
   0.2° cells together hold one to four ships.

No aggregate holds an MMSI, IMO or name. Reuse the same publication between UTC midnights
unless a removal changes the inputs. On removal, rebuild from retained sources and withdraw
frozen cells whose source tracks have expired.
"""

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import duckdb

from app.db import suppression
from app.db.writer import table_exists
from app.engines.emissions import (
    CO2_PER_FUEL,
    LEG_BAND,
    METHOD_VERSION,
    PHASE_INDEX,
    SFC_AUXILIARY,
    SFC_BOILER,
    berth_fuel,
    class_key,
    factors_for,
    stationary_band,
)
from app.ingestion.source_licenses import COMMERCIAL_SAFE_SOURCES
from app.schemas import VesselStatic

logger = logging.getLogger(__name__)

MIN_SHIPS = 5  # as agg_port_activity: a cell with fewer distinct ships is not published
# In-port CO2 is modelled for cargo ships, tankers and passenger ships (AIS types 60-89);
# tugs, fishing, pilot and other service craft are not.
MODELLED_IN_PORT = frozenset({
    "container_lt_2000_teu", "container_2000_8000_teu", "container_gt_8000_teu", "bulk_carrier",
    "oil_tanker", "chemical_tanker", "lng_carrier", "roro", "general_cargo", "passenger_ferry",
})
WAITING_BEFORE = timedelta(hours=6)
WAITING_RADIUS_M = 30_000
SHIFT_FALLBACK_NM = 0.5
HEAT_CELL_DEG = (0.2, 1.0)
HEAT_GAP_S = 1800  # a gap longer than this between two fixes counts only this long
HEAT_SOURCES = "silver_ais_positions"
VARIANTS = ("all", "cleared")
CLEARED = "(" + ", ".join(f"'{source}'" for source in sorted(COMMERCIAL_SAFE_SOURCES)) + ")"
CLASS_SQL = """CASE WHEN v.glec_vessel_class IS NOT NULL AND v.glec_vessel_class <> 'other'
                    THEN v.glec_vessel_class
                    WHEN v.vessel_category = 'Cargo' THEN 'general_cargo'
                    WHEN v.vessel_category = 'Tanker' THEN 'oil_tanker'
                    WHEN v.vessel_category = 'Passenger' THEN 'passenger_ferry'
                    ELSE 'other' END"""
LENGTH_BAND_SQL = """CASE WHEN v.length_m IS NULL OR v.length_m <= 0 THEN 'unknown'
                          WHEN v.length_m < 50 THEN '<50 m' WHEN v.length_m < 100 THEN '50-100 m'
                          WHEN v.length_m < 200 THEN '100-200 m'
                          WHEN v.length_m < 300 THEN '200-300 m' ELSE '>=300 m' END"""
EARTH_RADIUS_M = 6_371_008.8

Serialized = Callable[[Callable[[duckdb.DuckDBPyConnection], object]], object]


def haversine_sql(lat1: str, lon1: str, lat2: str, lon2: str) -> str:
    return (
        f"(2 * {EARTH_RADIUS_M} * asin(least(1, sqrt("
        f"pow(sin(radians({lat2} - {lat1}) / 2), 2) + cos(radians({lat1})) * cos(radians({lat2}))"
        f" * pow(sin(radians({lon2} - {lon1}) / 2), 2)))))"
    )


SCHEMA = """
CREATE TABLE IF NOT EXISTS call_sources (
    call_id     VARCHAR PRIMARY KEY,
    cleared     BOOLEAN NOT NULL,
    rule        VARCHAR NOT NULL,   -- 'source', 'positions', 'no_positions'
    decided_at  TIMESTAMP NOT NULL
);
CREATE TABLE IF NOT EXISTS agg_an_heat_day (
    day         DATE NOT NULL,
    variant     VARCHAR NOT NULL,
    lat_i       INTEGER NOT NULL,   -- floor(latitude / 0.2)
    lon_i       INTEGER NOT NULL,
    ship_hours  DOUBLE NOT NULL,
    positions   BIGINT NOT NULL,
    co2_kg      DOUBLE NOT NULL,
    PRIMARY KEY (day, variant, lat_i, lon_i)
);
CREATE TABLE IF NOT EXISTS agg_an_heat (
    window_id   VARCHAR NOT NULL,
    variant     VARCHAR NOT NULL,
    cell_deg    DOUBLE NOT NULL,
    lat_i       INTEGER NOT NULL,   -- floor(latitude / cell_deg)
    lon_i       INTEGER NOT NULL,
    ship_hours  DOUBLE NOT NULL,
    positions   BIGINT NOT NULL,
    co2_kg      DOUBLE NOT NULL,
    ships       INTEGER NOT NULL,
    PRIMARY KEY (window_id, variant, cell_deg, lat_i, lon_i)
);
CREATE TABLE IF NOT EXISTS agg_an_heat_windows (
    window_id   VARCHAR NOT NULL,
    variant     VARCHAR NOT NULL,
    cell_deg    DOUBLE NOT NULL,
    start_ts    TIMESTAMP NOT NULL,
    end_ts      TIMESTAMP NOT NULL,
    cells       INTEGER NOT NULL,
    suppressed  INTEGER NOT NULL,
    built_at    TIMESTAMP NOT NULL,
    PRIMARY KEY (window_id, variant, cell_deg)
);
CREATE TABLE IF NOT EXISTS agg_an_speed_day (
    day         DATE NOT NULL,
    vessel_class VARCHAR NOT NULL,
    sog_bin     INTEGER NOT NULL,   -- floor(knots), 25 = 25 kn or more
    hours       DOUBLE NOT NULL,
    ships       INTEGER NOT NULL,   -- distinct ships of the class in this speed bin that day
    PRIMARY KEY (day, vessel_class, sog_bin)
);
CREATE TABLE IF NOT EXISTS agg_an_coverage_day (
    day         DATE NOT NULL,
    source      VARCHAR NOT NULL,
    lat_i       INTEGER NOT NULL,   -- floor(latitude / 5)
    lon_i       INTEGER NOT NULL,
    positions   BIGINT NOT NULL,
    ships       INTEGER NOT NULL,
    PRIMARY KEY (day, source, lat_i, lon_i)
);
CREATE TABLE IF NOT EXISTS analysis_publication (
    singleton BOOLEAN PRIMARY KEY CHECK (singleton),
    built_at TIMESTAMP NOT NULL,
    revision VARCHAR NOT NULL,
    valid BOOLEAN NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_runs (
    built_at     TIMESTAMP PRIMARY KEY,
    data_through TIMESTAMP,
    method_version INTEGER NOT NULL,
    summary      VARCHAR
);
"""


def ensure_schema(db: duckdb.DuckDBPyConnection) -> None:
    db.execute(SCHEMA)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# --- 1. stays and their ports ---------------------------------------------------------------------


def _call_windows(db: duckdb.DuckDBPyConnection, now: datetime) -> None:
    """Every port call with its main port, end (last seen for an open call) and vessel."""
    db.execute(
        f"""CREATE OR REPLACE TEMP TABLE an_call_windows AS
            SELECT c.call_id, c.mmsi, c.port_id,
                   coalesce(pp.parent_port_id, c.port_id) AS main_port_id,
                   c.arrival_ts, CASE WHEN c.departure_ts <= $now THEN c.departure_ts END
                       AS departure_ts, c.detection_source,
                   CASE WHEN c.departure_ts IS NOT NULL THEN least(c.departure_ts, $now)
                        ELSE greatest(c.arrival_ts, least($now, coalesce(ls.ts, c.arrival_ts)))
                   END AS end_ts
            FROM port_calls c
            LEFT JOIN port_call_parents pp USING (call_id)
            LEFT JOIN vessel_latest_state ls ON ls.mmsi = c.mmsi
            WHERE c.arrival_ts < $now
              AND NOT {suppression.interval_suppressed("c.mmsi", "c.arrival_ts", "c.departure_ts")}
        """,
        {"now": now},
    )


def attribute_stays(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> dict:
    """Fill ``gold_stationary_stays.port_id`` from overlapping calls; rebuild ``stay_ports``."""
    now = now or _now()
    if not table_exists(db, "gold_stationary_stays"):
        return {"stays": 0}
    suppression.materialize(db)
    _call_windows(db, now)
    distance = haversine_sql("s.centroid_lat", "s.centroid_lon", "p.latitude", "p.longitude")
    db.execute(
        f"""CREATE OR REPLACE TABLE stay_ports AS
            WITH in_call AS (
                SELECT s.mmsi, s.entered_at, w.call_id, w.port_id, s.stay_type,
                       'in_call' AS relation,
                       epoch(least(s.departed_at, w.end_ts) - greatest(s.entered_at, w.arrival_ts))
                           / 3600.0 AS hours
                FROM gold_stationary_stays s
                JOIN an_call_windows w
                  ON w.mmsi = s.mmsi AND s.entered_at < w.end_ts AND s.departed_at > w.arrival_ts
            ), waiting AS (
                SELECT s.mmsi, s.entered_at, w.call_id, w.port_id, s.stay_type,
                       'waiting' AS relation,
                       s.duration_s / 3600.0 AS hours
                FROM gold_stationary_stays s
                JOIN an_call_windows w
                  ON w.mmsi = s.mmsi AND s.departed_at <= w.arrival_ts
                 AND s.departed_at >= w.arrival_ts - $before
                JOIN ports p ON p.port_id = w.port_id
                WHERE s.stay_type = 'anchorage' AND NOT s.is_open
                  AND {distance} <= $radius
                  AND NOT EXISTS (SELECT 1 FROM in_call i
                                  WHERE i.mmsi = s.mmsi AND i.entered_at = s.entered_at)
                QUALIFY row_number() OVER (PARTITION BY s.mmsi, s.entered_at
                                           ORDER BY w.arrival_ts) = 1
            )
            SELECT * FROM in_call WHERE hours > 0 UNION ALL SELECT * FROM waiting""",
        {"before": WAITING_BEFORE, "radius": WAITING_RADIUS_M},
    )
    updated = db.execute(
        """UPDATE gold_stationary_stays s SET port_id = best.port_id
           FROM (SELECT mmsi, entered_at, arg_max(port_id, hours) AS port_id
                 FROM stay_ports WHERE relation = 'in_call' GROUP BY ALL) best
           WHERE s.mmsi = best.mmsi AND s.entered_at = best.entered_at
             AND (s.port_id IS NULL OR s.is_open OR s.port_id <> best.port_id)"""
    ).fetchone()[0]
    counts = db.execute(
        "SELECT count(*) FILTER (relation = 'in_call'), count(*) FILTER (relation = 'waiting')"
        " FROM stay_ports"
    ).fetchone()
    return {"stays_with_port": updated, "in_call_links": counts[0], "waiting_links": counts[1]}


# --- 2. cleared calls -----------------------------------------------------------------------------


def decide_call_sources(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> int:
    """Decide once per call whether it rests only on sources cleared for commercial use."""
    now = now or _now()
    silver = table_exists(db, "silver_ais_positions")
    silver_end = (
        db.execute("SELECT max(ts) FROM silver_ais_positions").fetchone()[0] if silver else None
    )
    silver_start = (
        db.execute("SELECT min(ts) FROM silver_ais_positions").fetchone()[0] if silver else None
    )
    positions = (
        f"""(SELECT bool_and(s.source IN {CLEARED}) FROM silver_ais_positions s
             WHERE s.mmsi = c.mmsi AND s.ts BETWEEN c.arrival_ts - INTERVAL 1 HOUR
                                                AND c.arrival_ts + INTERVAL 1 HOUR)"""
        if silver else "NULL::BOOLEAN"
    )
    before = db.execute("SELECT count(*) FROM call_sources").fetchone()[0]
    db.execute(
        f"""INSERT INTO call_sources
            SELECT call_id, coalesce(cleared, FALSE),
                   CASE WHEN by_source THEN 'source' WHEN cleared IS NULL THEN 'no_positions'
                        ELSE 'positions' END, $now
            FROM (
                SELECT c.call_id,
                       c.detection_source IN ('DIGITRAFFIC', 'HK_MARDEP')
                           OR pr.source IN ('barentswatch_historic', 'dma_ais') AS by_source,
                       CASE WHEN c.detection_source IN ('DIGITRAFFIC', 'HK_MARDEP')
                                 OR pr.source IN ('barentswatch_historic', 'dma_ais') THEN TRUE
                            ELSE {positions} END AS cleared,
                       c.arrival_ts
                FROM port_calls c LEFT JOIN port_call_provenance pr USING (call_id)
                WHERE c.call_id NOT IN (SELECT call_id FROM call_sources)
            )
            WHERE by_source
               OR $silver_end IS NULL
               OR arrival_ts + INTERVAL 1 HOUR <= $silver_end
               OR arrival_ts < $silver_start""",
        {"now": now, "silver_end": silver_end, "silver_start": silver_start},
    )
    db.execute("DELETE FROM call_sources WHERE call_id NOT IN (SELECT call_id FROM port_calls)")
    return db.execute("SELECT count(*) FROM call_sources").fetchone()[0] - before


# --- 3. time and CO2 in port ----------------------------------------------------------------------


def _stationary_rates(vessel: VesselStatic, fuel: str, phase: str) -> tuple[float, float]:
    """kg CO2 per hour of auxiliary engines and of boilers in one phase."""
    factors = factors_for(vessel)
    size, _ = factors.size_bin(vessel.length_m)
    index = PHASE_INDEX[phase]
    cf = CO2_PER_FUEL[fuel]
    return (size.auxiliary_kw[index] * SFC_AUXILIARY[fuel] / 1000 * cf,
            size.boiler_kw[index] * SFC_BOILER[fuel] / 1000 * cf)  # fmt: skip


def compute_call_emissions(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> int:
    """Rebuild ``call_emissions``: hours and CO2 at berth, at anchor and moving inside each call,
    and the hours waiting at anchor before it. Needs ``attribute_stays`` first."""
    now = now or _now()
    suppression.materialize(db)
    _call_windows(db, now)
    has_links = table_exists(db, "stay_ports")
    links = (
        """LEFT JOIN (
               SELECT call_id,
                      sum(hours) FILTER (relation = 'in_call' AND stay_type = 'berth') AS berth_h,
                      sum(hours) FILTER (relation = 'in_call' AND stay_type = 'anchorage')
                          AS anchored_h,
                      sum(hours) FILTER (relation = 'waiting') AS waiting_h
               FROM stay_ports GROUP BY call_id) l USING (call_id)"""
        if has_links else
        "LEFT JOIN (SELECT NULL::VARCHAR call_id, 0.0 berth_h, 0.0 anchored_h, 0.0 waiting_h"
        " WHERE FALSE) l USING (call_id)"
    )
    rows = db.execute(
        f"""SELECT w.call_id, w.detection_source, p.country_code,
                   epoch(w.end_ts - w.arrival_ts) / 3600.0 AS dwell_h,
                   coalesce(l.berth_h, 0), coalesce(l.anchored_h, 0), coalesce(l.waiting_h, 0),
                   v.glec_vessel_class, v.vessel_category, v.length_m
            FROM an_call_windows w
            JOIN ports p ON p.port_id = w.port_id
            LEFT JOIN vessels v ON v.mmsi = w.mmsi
            {links}"""
    ).fetchall()
    out = []
    for (call_id, detection, country, dwell_h, berth_h, anchored_h, waiting_h,
         glec, category, length) in rows:  # fmt: skip
        vessel = VesselStatic.model_construct(glec_vessel_class=glec, vessel_category=category,
                                              length_m=length)  # fmt: skip
        vessel_class = class_key(vessel)
        basis = "stays" if berth_h + anchored_h > 0 and detection != "HK_MARDEP" else "dwell_only"
        modelled = vessel_class in MODELLED_IN_PORT
        if basis == "dwell_only":
            berth_h, anchored_h, other_h = dwell_h, 0.0, 0.0
        else:
            berth_h, anchored_h = min(berth_h, dwell_h), min(anchored_h, dwell_h)
            other_h = max(0.0, dwell_h - berth_h - anchored_h)
        fuel = berth_fuel(country)
        parts = {}
        for name, phase, hours, part_fuel, time_basis in (
            ("berth", "BERTHED", berth_h, fuel, basis),
            ("anchored", "ANCHORED", anchored_h, "VLSFO", basis),
            ("other", "ANCHORED", other_h, "VLSFO", "dwell_only"),
        ):
            auxiliary, boiler = _stationary_rates(vessel, part_fuel, phase)
            parts[name] = stationary_band(
                vessel_class, phase, auxiliary * hours, boiler * hours, time_basis
            ) if modelled else (None, None, None)
        out.append({
            "call_id": call_id, "method_version": METHOD_VERSION,
            "basis": basis if modelled else "not_modelled",
            "berth_fuel": fuel, "dwell_h": dwell_h, "berth_h": berth_h, "anchored_h": anchored_h,
            "other_h": other_h, "waiting_h": waiting_h,
            **{f"{name}_kg_{level}": value for name, band in parts.items()
               for level, value in zip(("low", "central", "high"), band, strict=True)},
        })  # fmt: skip
    db.execute(
        """CREATE OR REPLACE TABLE call_emissions (
               call_id VARCHAR PRIMARY KEY, method_version INTEGER, basis VARCHAR,
               berth_fuel VARCHAR, dwell_h DOUBLE, berth_h DOUBLE, anchored_h DOUBLE,
               other_h DOUBLE, waiting_h DOUBLE,
               berth_kg_low DOUBLE, berth_kg_central DOUBLE, berth_kg_high DOUBLE,
               anchored_kg_low DOUBLE, anchored_kg_central DOUBLE, anchored_kg_high DOUBLE,
               other_kg_low DOUBLE, other_kg_central DOUBLE, other_kg_high DOUBLE)"""
    )
    if out:
        db.execute(
            "INSERT INTO call_emissions BY NAME SELECT unnest(?, recursive := true)", [out]
        )
    return len(out)


# --- 4. aggregates --------------------------------------------------------------------------------


def _midnight(now: datetime) -> datetime:
    if now.tzinfo is not None:
        now = now.astimezone(UTC).replace(tzinfo=None)
    return datetime.combine(now.date(), datetime.min.time())


def windows(
    db: duckdb.DuckDBPyConnection, now: datetime
) -> list[tuple[str, str, datetime, datetime]]:
    """(window_id, kind, start, end): last 7 and 30 days, each calendar month, all."""
    now = _midnight(now)
    first = db.execute("SELECT min(arrival_ts) FROM port_calls WHERE arrival_ts < ?", [now])
    first = first.fetchone()[0]
    first = min(first, now) if first else now
    out = [("7d", "rolling", now - timedelta(days=7), now),
           ("30d", "rolling", now - timedelta(days=30), now),
           ("all", "all", datetime(first.year, first.month, 1), now)]  # fmt: skip
    month = date(first.year, first.month, 1)
    while month < now.date():
        following = date(month.year + month.month // 12, month.month % 12 + 1, 1)
        out.append((month.strftime("%Y-%m"), "month",
                    datetime(month.year, month.month, 1),
                    min(datetime(following.year, following.month, 1), now)))  # fmt: skip
        month = following
    return out


def _base_tables(db: duckdb.DuckDBPyConnection, now: datetime) -> None:
    """Temp tables of calls and legs with everything the aggregates need, suppression applied."""
    suppression.materialize(db)
    _call_windows(db, now)
    db.execute(
        f"""CREATE OR REPLACE TEMP TABLE an_calls AS
            SELECT w.*, coalesce(cs.cleared, FALSE) AS cleared,
                   {CLASS_SQL} AS vessel_class, {LENGTH_BAND_SQL} AS length_band,
                   v.flag_iso2, coalesce(ce.basis, 'dwell_only') AS basis,
                   ce.dwell_h, ce.berth_h, ce.anchored_h, ce.other_h, ce.waiting_h,
                   ce.berth_kg_low, ce.berth_kg_central, ce.berth_kg_high,
                   ce.anchored_kg_low, ce.anchored_kg_central, ce.anchored_kg_high,
                   ce.other_kg_low, ce.other_kg_central, ce.other_kg_high
            FROM an_call_windows w
            LEFT JOIN call_sources cs USING (call_id)
            LEFT JOIN call_emissions ce USING (call_id)
            LEFT JOIN vessels v ON v.mmsi = w.mmsi"""
    )
    overlap = haversine_sql("po.latitude", "po.longitude", "pd.latitude", "pd.longitude")
    leg_band = " ".join(f"WHEN '{source}' THEN {band[0]}" for source, band in LEG_BAND.items())
    leg_band_high = " ".join(
        f"WHEN '{source}' THEN {band[1]}" for source, band in LEG_BAND.items()
    )
    db.execute(
        f"""CREATE OR REPLACE TEMP TABLE an_legs AS
            WITH legs AS (
                SELECT v.voyage_id, v.mmsi, v.departure_ts, v.arrival_ts, v.actual_sailed_nm,
                       v.estimated_voyage_ttw_t_co2 AS t_co2, v.ttw_kg_co2_per_nm,
                       v.intensity_source, v.ais_coverage_pct,
                       coalesce(v.commercial_safe, FALSE) AS cleared,
                       v.origin_port_id, v.dest_port_id,
                       coalesce(ppo.parent_port_id, v.origin_port_id) AS origin_main,
                       coalesce(ppd.parent_port_id, v.dest_port_id) AS dest_main,
                       a.positions, a.outside,
                       coalesce({overlap} < coalesce(po.geofence_radius_m, 5000)
                                + coalesce(pd.geofence_radius_m, 5000), FALSE) AS overlap,
                       e.sea_kg, e.manoeuvring_kg, e.anchored_kg, e.berthed_kg
                FROM voyages v
                LEFT JOIN port_call_parents ppo ON ppo.call_id = split_part(v.voyage_id, '>', 1)
                LEFT JOIN port_call_parents ppd ON ppd.call_id = split_part(v.voyage_id, '>', 2)
                LEFT JOIN ports po ON po.port_id = v.origin_port_id
                LEFT JOIN ports pd ON pd.port_id = v.dest_port_id
                LEFT JOIN voyage_port_areas a USING (voyage_id)
                LEFT JOIN voyage_emissions e USING (voyage_id)
                WHERE NOT {suppression.interval_suppressed("v.mmsi", "v.departure_ts",
                                                           "v.arrival_ts")}
            )
            SELECT l.*,
                   CASE WHEN l.origin_port_id = l.dest_port_id THEN 'round_trip'
                        WHEN l.origin_main = l.dest_main THEN 'shift'
                        WHEN l.positions > 0 AND l.outside = 0 THEN 'shift'
                        WHEN l.positions IS NULL AND l.overlap
                             AND l.actual_sailed_nm < {SHIFT_FALLBACK_NM} THEN 'shift'
                        ELSE 'voyage' END AS kind,
                   least(l.origin_main, l.dest_main) AS lane_a,
                   greatest(l.origin_main, l.dest_main) AS lane_b,
                   l.t_co2 * (CASE l.intensity_source {leg_band} ELSE 0.6 END) AS t_low,
                   l.t_co2 * (CASE l.intensity_source {leg_band_high} ELSE 1.4 END) AS t_high,
                   coalesce(l.sea_kg + l.manoeuvring_kg, l.t_co2 * 1000) / 1000 AS sea_t,
                   coalesce(l.anchored_kg, 0) / 1000 AS anchored_t,
                   coalesce(l.berthed_kg, 0) / 1000 AS berthed_t,
                   {CLASS_SQL} AS vessel_class
            FROM legs l LEFT JOIN vessels v ON v.mmsi = l.mmsi"""
    )


def berth_validation(db: duckdb.DuckDBPyConnection, year: int) -> list[tuple]:
    """Compare matched ships by type after building an_calls and an_legs.

    Reported annual EU/EEA berth / total versus observed EU/EEA berth / observed
    port and leg CO2. Different periods and coverage make this a plausibility check.
    """
    from app.engines.emissions import LOW_SULPHUR_BERTH_COUNTRIES

    return db.execute(
        """WITH calls AS (
            SELECT v.imo, sum(c.berth_kg_central) AS berth,
                   sum(c.berth_kg_central+c.anchored_kg_central+c.other_kg_central) AS total
            FROM an_calls c JOIN vessels v USING (mmsi) JOIN ports p USING (port_id)
            WHERE c.cleared AND c.basis <> 'not_modelled' AND p.country_code IN $eea
            GROUP BY v.imo
        ), legs AS (
            SELECT v.imo, sum(l.t_co2)*1000 AS kg
            FROM an_legs l JOIN vessels v USING (mmsi)
            WHERE l.cleared GROUP BY v.imo HAVING sum(l.t_co2)>0
        )
        SELECT m.mrv_ship_type, count(*) AS ships,
               round(100*sum(b.co2_tonnes)/sum(m.total_co2_tonnes), 2) AS reported_pct,
               round(100*sum(c.berth)/sum(c.total+l.kg), 2) AS observed_pct
        FROM mrv_berth b JOIN vessel_emissions_mrv m USING (imo, reporting_year)
        JOIN calls c USING (imo) JOIN legs l USING (imo)
        WHERE b.reporting_year=$year AND m.total_co2_tonnes>0
          AND b.co2_tonnes BETWEEN 0 AND m.total_co2_tonnes AND m.mrv_ship_type IS NOT NULL
        GROUP BY m.mrv_ship_type HAVING count(*) >= $k ORDER BY ships DESC, m.mrv_ship_type""",
        {"eea": sorted(LOW_SULPHUR_BERTH_COUNTRIES - {"GB"}), "year": year, "k": MIN_SHIPS},
    ).fetchall()


def _windows_table(db: duckdb.DuckDBPyConnection, now: datetime) -> list:
    spans = windows(db, now)
    db.execute("CREATE OR REPLACE TABLE analysis_windows (window_id VARCHAR PRIMARY KEY,"
               " kind VARCHAR, start_ts TIMESTAMP, end_ts TIMESTAMP)")  # fmt: skip
    db.executemany("INSERT INTO analysis_windows VALUES (?, ?, ?, ?)", spans)
    db.execute(
        # Class-qualified keys keep all joins, suppression and medians scoped to
        # the same population. The public period identifiers stay unchanged.
        """CREATE OR REPLACE TEMP TABLE an_wv AS
           SELECT w.window_id || coalesce(':' || k.class_filter, '') AS window_id,
                  w.start_ts, w.end_ts, v.variant, k.class_filter
           FROM analysis_windows w, (SELECT unnest(['all', 'cleared']) AS variant) v,
                (SELECT NULL AS class_filter UNION SELECT vessel_class FROM an_calls
                 UNION SELECT vessel_class FROM an_legs) k"""
    )
    return spans


# Events of a window and variant: calls and legs by arrival time.
IN_WINDOW = "{e}.arrival_ts >= wv.start_ts AND {e}.arrival_ts < wv.end_ts" \
            " AND (wv.variant = 'all' OR {e}.cleared)"


def _join(alias: str) -> str:
    return (f"JOIN an_wv wv ON {IN_WINDOW.format(e=alias)}"
            f" AND (wv.class_filter IS NULL OR wv.class_filter = {alias}.vessel_class)")


AGGREGATES = {
    # One row per window and variant.
    "agg_an_summary": f"""
        WITH c AS (
            SELECT wv.window_id, wv.variant, count(*) AS calls,
                   count(DISTINCT c.main_port_id) AS ports,
                   sum(c.berth_kg_central) / 1000 AS berth_t,
                   sum(c.berth_kg_low) / 1000 AS berth_t_low,
                   sum(c.berth_kg_high) / 1000 AS berth_t_high,
                   sum(c.anchored_kg_central) / 1000 AS port_anchored_t,
                   sum(c.anchored_kg_low) / 1000 AS port_anchored_t_low,
                   sum(c.anchored_kg_high) / 1000 AS port_anchored_t_high,
                   sum(c.other_kg_central) / 1000 AS port_other_t,
                   sum(c.other_kg_low) / 1000 AS port_other_t_low,
                   sum(c.other_kg_high) / 1000 AS port_other_t_high,
                   avg((c.basis = 'stays')::INTEGER) FILTER (c.basis <> 'not_modelled')
                       AS stays_basis_share,
                   avg(c.cleared::INTEGER) AS cleared_share
            FROM an_calls c {_join("c")} GROUP BY ALL
        ), l AS (
            SELECT wv.window_id, wv.variant,
                   count(*) FILTER (l.kind = 'voyage') AS legs,
                   count(*) AS all_legs,
                   sum(l.t_co2) AS legs_t, sum(l.t_low) AS legs_t_low, sum(l.t_high) AS legs_t_high,
                   sum(l.sea_t) AS sea_t, sum(l.anchored_t) AS leg_anchored_t,
                   sum(l.berthed_t) AS leg_berthed_t,
                   sum(l.sea_t * l.t_low / nullif(l.t_co2, 0)) AS sea_t_low,
                   sum(l.sea_t * l.t_high / nullif(l.t_co2, 0)) AS sea_t_high,
                   sum(l.anchored_t * l.t_low / nullif(l.t_co2, 0)) AS leg_anchored_t_low,
                   sum(l.anchored_t * l.t_high / nullif(l.t_co2, 0)) AS leg_anchored_t_high,
                   sum(l.berthed_t * l.t_low / nullif(l.t_co2, 0)) AS leg_berthed_t_low,
                   sum(l.berthed_t * l.t_high / nullif(l.t_co2, 0)) AS leg_berthed_t_high,
                   avg((l.intensity_source = 'EU_THETIS_MRV')::INTEGER) AS mrv_share,
                   median(l.ais_coverage_pct) FILTER (l.cleared) AS coverage_cleared,
                   median(l.ais_coverage_pct) FILTER (NOT l.cleared) AS coverage_other,
                   avg(l.cleared::INTEGER) AS legs_cleared_share
            FROM an_legs l {_join("l")} GROUP BY ALL
        ), s AS (
            SELECT window_id, variant, count(DISTINCT mmsi) AS ships FROM (
                SELECT wv.window_id, wv.variant, c.mmsi FROM an_calls c {_join("c")}
                UNION ALL
                SELECT wv.window_id, wv.variant, l.mmsi FROM an_legs l {_join("l")}
            ) GROUP BY ALL
        )
        SELECT wv.window_id, wv.variant, coalesce(s.ships, 0) AS ships,
               coalesce(c.calls, 0) AS calls, coalesce(c.ports, 0) AS ports,
               coalesce(l.legs, 0) AS legs, coalesce(l.all_legs, 0) AS all_legs,
               c.* EXCLUDE (window_id, variant, calls, ports),
               l.* EXCLUDE (window_id, variant, legs, all_legs)
        FROM an_wv wv
        LEFT JOIN c USING (window_id, variant) LEFT JOIN l USING (window_id, variant)
        LEFT JOIN s USING (window_id, variant)""",
    # Port pairs (either direction), voyages between main ports only.
    "agg_an_lane_day": f"""
        SELECT wv.window_id, wv.variant, l.lane_a, l.lane_b, l.departure_ts::DATE AS day,
               count(*) AS legs, count(DISTINCT l.mmsi) AS ships
        FROM an_legs l {_join("l")}
        WHERE l.kind = 'voyage' AND l.departure_ts >= wv.start_ts
          AND l.departure_ts::DATE < wv.end_ts::DATE GROUP BY ALL""",
    "agg_an_port_day": f"""
        SELECT wv.window_id, wv.variant, c.main_port_id, c.arrival_ts::DATE AS day,
               count(*) AS calls, count(DISTINCT c.mmsi) AS ships
        FROM an_calls c {_join("c")}
        WHERE c.arrival_ts::DATE < wv.end_ts::DATE GROUP BY ALL""",
    "agg_an_lanes": f"""
        SELECT wv.window_id, wv.variant, l.lane_a, l.lane_b, count(*) AS legs,
               count(*) FILTER (l.origin_main = l.lane_a) AS legs_a_to_b,
               count(DISTINCT l.mmsi) AS ships,
               median(l.actual_sailed_nm) AS nm_median,
               avg(l.actual_sailed_nm * 3600 / nullif(epoch(l.arrival_ts - l.departure_ts), 0))
                   AS mean_knots,
               quantile_cont(epoch(l.arrival_ts - l.departure_ts) / 3600.0, 0.1) AS h_p10,
               median(epoch(l.arrival_ts - l.departure_ts) / 3600.0) AS h_p50,
               quantile_cont(epoch(l.arrival_ts - l.departure_ts) / 3600.0, 0.9) AS h_p90,
               sum(l.t_co2) AS t_sum, sum(l.t_low) AS t_sum_low, sum(l.t_high) AS t_sum_high,
               median(l.t_co2) AS t_median, median(l.ttw_kg_co2_per_nm) AS kg_per_nm_median,
               avg((l.intensity_source = 'EU_THETIS_MRV')::INTEGER) AS mrv_share,
               median(l.ais_coverage_pct) AS coverage_median,
               avg(l.cleared::INTEGER) AS cleared_share
        FROM an_legs l {_join("l")}
        WHERE l.kind = 'voyage'
        GROUP BY ALL""",
    "agg_an_ports": f"""
        WITH waiting AS (
            SELECT wv.window_id, wv.variant, l.dest_main AS main_port_id,
                   sum(l.anchored_t) AS waiting_t,
                   sum(l.anchored_t * l.t_low / nullif(l.t_co2, 0)) AS waiting_t_low,
                   sum(l.anchored_t * l.t_high / nullif(l.t_co2, 0)) AS waiting_t_high
            FROM an_legs l {_join("l")} GROUP BY ALL
        )
        SELECT wv.window_id, wv.variant, c.main_port_id, count(*) AS calls,
               count(DISTINCT c.mmsi) AS ships,
               count(DISTINCT c.port_id) AS terminals,
               quantile_cont(c.dwell_h, 0.1) FILTER (c.departure_ts IS NOT NULL) AS dwell_p10,
               median(c.dwell_h) FILTER (c.departure_ts IS NOT NULL) AS dwell_p50,
               quantile_cont(c.dwell_h, 0.9) FILTER (c.departure_ts IS NOT NULL) AS dwell_p90,
               median(c.berth_h) FILTER (c.basis = 'stays') AS berth_h_median,
               median(c.anchored_h) FILTER (c.basis = 'stays') AS anchored_h_median,
               median(c.waiting_h) FILTER (c.basis = 'stays' AND c.waiting_h > 0)
                   AS waiting_h_median,
               avg((c.waiting_h > 0)::INTEGER) FILTER (c.basis = 'stays') AS waiting_share,
               avg((c.basis = 'stays')::INTEGER) FILTER (c.basis <> 'not_modelled')
                       AS stays_basis_share,
               sum(c.berth_kg_central) / 1000 AS berth_t,
               sum(c.berth_kg_low) / 1000 AS berth_t_low,
               sum(c.berth_kg_high) / 1000 AS berth_t_high,
               sum(c.anchored_kg_central + c.other_kg_central) / 1000 AS port_other_t,
               sum(c.anchored_kg_low + c.other_kg_low) / 1000 AS port_other_t_low,
               sum(c.anchored_kg_high + c.other_kg_high) / 1000 AS port_other_t_high,
               any_value(w.waiting_t) AS waiting_t, any_value(w.waiting_t_low) AS waiting_t_low,
               any_value(w.waiting_t_high) AS waiting_t_high,
               avg(c.cleared::INTEGER) AS cleared_share
        FROM an_calls c {_join("c")}
        LEFT JOIN waiting w ON w.window_id = wv.window_id AND w.variant = wv.variant
                           AND w.main_port_id = c.main_port_id
        GROUP BY ALL""",
    "agg_an_port_classes": f"""
        SELECT wv.window_id, wv.variant, c.main_port_id, c.vessel_class,
               count(*) AS calls, count(DISTINCT c.mmsi) AS ships
        FROM an_calls c {_join("c")} GROUP BY ALL""",
    "agg_an_terminals": f"""
        SELECT wv.window_id, wv.variant, c.main_port_id, c.port_id,
               count(*) AS calls, count(DISTINCT c.mmsi) AS ships
        FROM an_calls c {_join("c")} WHERE c.port_id <> c.main_port_id GROUP BY ALL""",
    "agg_an_fleet": f"""
        WITH seen AS (
            SELECT DISTINCT wv.window_id, wv.variant, c.mmsi, c.vessel_class, c.length_band,
                   c.flag_iso2
            FROM an_calls c {_join("c")}
            UNION
            SELECT DISTINCT wv.window_id, wv.variant, l.mmsi, l.vessel_class,
                   {LENGTH_BAND_SQL}, v.flag_iso2
            FROM an_legs l {_join("l")} LEFT JOIN vessels v ON v.mmsi = l.mmsi
        )
        SELECT window_id, variant, 'class' AS dimension, vessel_class AS key,
               count(DISTINCT mmsi) AS ships FROM seen GROUP BY ALL
        UNION ALL
        SELECT window_id, variant, 'length_band', length_band, count(DISTINCT mmsi)
        FROM seen GROUP BY ALL
        UNION ALL
        SELECT window_id, variant, 'flag', coalesce(flag_iso2, 'unknown'), count(DISTINCT mmsi)
        FROM seen GROUP BY ALL""",
    "agg_an_emissions_class": f"""
        WITH parts AS (
            SELECT wv.window_id, wv.variant, l.vessel_class, l.mmsi,
                   l.sea_t AS sea_t, l.sea_t * l.t_low / nullif(l.t_co2, 0) AS sea_t_low,
                   l.sea_t * l.t_high / nullif(l.t_co2, 0) AS sea_t_high,
                   l.anchored_t AS anchored_t,
                   l.anchored_t * l.t_low / nullif(l.t_co2, 0) AS anchored_t_low,
                   l.anchored_t * l.t_high / nullif(l.t_co2, 0) AS anchored_t_high,
                   l.berthed_t AS berth_t,
                   l.berthed_t * l.t_low / nullif(l.t_co2, 0) AS berth_t_low,
                   l.berthed_t * l.t_high / nullif(l.t_co2, 0) AS berth_t_high,
                   0.0 AS port_other_t, 0.0 AS port_other_t_low, 0.0 AS port_other_t_high,
                   (l.intensity_source = 'EU_THETIS_MRV')::INTEGER AS mrv, 1 AS leg
            FROM an_legs l {_join("l")}
            UNION ALL
            SELECT wv.window_id, wv.variant, c.vessel_class, c.mmsi,
                   0.0, 0.0, 0.0,
                   c.anchored_kg_central / 1000, c.anchored_kg_low / 1000,
                   c.anchored_kg_high / 1000,
                   c.berth_kg_central / 1000, c.berth_kg_low / 1000, c.berth_kg_high / 1000,
                   c.other_kg_central / 1000, c.other_kg_low / 1000, c.other_kg_high / 1000,
                   0, 0
            FROM an_calls c {_join("c")}
        )
        SELECT window_id, variant, vessel_class, count(DISTINCT mmsi) AS ships,
               sum(sea_t) AS sea_t, sum(sea_t_low) AS sea_t_low, sum(sea_t_high) AS sea_t_high,
               sum(anchored_t) AS anchored_t, sum(anchored_t_low) AS anchored_t_low,
               sum(anchored_t_high) AS anchored_t_high,
               sum(berth_t) AS berth_t, sum(berth_t_low) AS berth_t_low,
               sum(berth_t_high) AS berth_t_high,
               sum(port_other_t) AS port_other_t, sum(port_other_t_low) AS port_other_t_low,
               sum(port_other_t_high) AS port_other_t_high,
               sum(mrv) / nullif(sum(leg), 0) AS mrv_share
        FROM parts GROUP BY ALL""",
    "agg_an_intensity": f"""
        SELECT wv.window_id, wv.variant, l.vessel_class, count(*) AS legs,
               count(DISTINCT l.mmsi) AS ships,
               quantile_cont(l.ttw_kg_co2_per_nm, 0.1) AS kg_nm_p10,
               median(l.ttw_kg_co2_per_nm) AS kg_nm_p50,
               quantile_cont(l.ttw_kg_co2_per_nm, 0.9) AS kg_nm_p90
        FROM an_legs l {_join("l")}
        WHERE l.kind = 'voyage' AND l.actual_sailed_nm >= 1
        GROUP BY ALL""",
    # Annual CO2 per transport work as reported to EMSA, for ships seen in the window.
    "agg_an_mrv_transport_work": f"""
        WITH seen AS (
            SELECT DISTINCT wv.window_id, wv.variant, c.mmsi FROM an_calls c {_join("c")}
            UNION
            SELECT DISTINCT wv.window_id, wv.variant, l.mmsi FROM an_legs l {_join("l")}
        ), reports AS (
            SELECT s.window_id, s.variant, m.mrv_ship_type, m.imo,
                   m.ttw_g_co2_per_transport_work AS g
            FROM seen s JOIN vessels v ON v.mmsi = s.mmsi
            JOIN vessel_emissions_mrv m ON m.imo = v.imo
            WHERE m.transport_work_unit = 'g_co2_per_m_tonnes_nm'
              AND m.ttw_g_co2_per_transport_work > 0 AND isfinite(m.ttw_g_co2_per_transport_work)
            QUALIFY row_number() OVER (PARTITION BY s.window_id, s.variant, m.imo
                                       ORDER BY m.reporting_year DESC) = 1
        )
        SELECT window_id, variant, mrv_ship_type, count(DISTINCT imo) AS ships,
               quantile_cont(g, 0.1) AS g_p10, median(g) AS g_p50, quantile_cont(g, 0.9) AS g_p90,
               max(m_year) AS reporting_year
        FROM reports, (SELECT max(reporting_year) AS m_year FROM vessel_emissions_mrv)
        GROUP BY ALL""",
}
# Cells under MIN_SHIPS: folded into "other" (key column) or dropped. table -> (key, mode).
SMALL_CELLS = {
    "agg_an_summary": (None, "drop"),
    "agg_an_lane_day": (None, "drop"),
    "agg_an_port_day": (None, "drop"),
    "agg_an_lanes": (None, "drop"),
    "agg_an_ports": (None, "drop"),
    "agg_an_port_classes": ("vessel_class", "fold"),
    "agg_an_terminals": (None, "drop"),
    "agg_an_fleet": ("key", "fold"),
    "agg_an_emissions_class": ("vessel_class", "fold"),
    "agg_an_intensity": (None, "drop"),
    "agg_an_mrv_transport_work": (None, "drop"),
}


def _apply_small_cells(db: duckdb.DuckDBPyConnection, table: str) -> int:
    """Fold or drop cells with fewer than MIN_SHIPS ships; returns the cells hidden."""
    key, mode = SMALL_CELLS[table]
    small = db.execute(f"SELECT count(*) FROM {table} WHERE ships < $k", {"k": MIN_SHIPS})
    hidden = small.fetchone()[0]
    if mode == "fold" and hidden:
        columns = [
            (name, kind) for name, kind in db.execute(
                f"SELECT column_name, column_type FROM (DESCRIBE {table})"
            ).fetchall()
        ]  # fmt: skip
        group = {"window_id", "variant", "main_port_id", "dimension"} & {n for n, _ in columns}
        numeric = [n for n, kind in columns if n not in group and n != key
                   and kind not in ("VARCHAR", "BOOLEAN", "DATE", "TIMESTAMP")]
        # Every table folded here has one key per ship (its class, flag or length band), so the
        # distinct ships of the folded cells add up.
        sums = ", ".join(
            f"sum({n} * coalesce(ships, 1)) / nullif(sum(coalesce(ships, 1)), 0) AS {n}"
            if n.endswith("_share") else f"sum({n}) AS {n}"
            for n in numeric
        )
        keep = ", ".join(sorted(group))
        db.execute(
            f"""CREATE OR REPLACE TEMP TABLE folded AS
                SELECT {keep}, 'other' AS {key}, {sums}
                FROM {table} WHERE ships < $k OR {key} = 'other' GROUP BY {keep}""",
            {"k": MIN_SHIPS},
        )
        db.execute(f"DELETE FROM {table} WHERE ships < $k OR {key} = 'other'", {"k": MIN_SHIPS})
        db.execute(f"INSERT INTO {table} BY NAME SELECT * FROM folded")
        db.execute("DROP TABLE folded")
    db.execute(f"DELETE FROM {table} WHERE ships < $k", {"k": MIN_SHIPS})
    return hidden


def _protect_remainders(
    db: duckdb.DuckDBPyConnection, table: str, scope: str = "window_id",
    is_total: str = "{a}.window_id NOT LIKE '%:%'",
    total_id: str = "split_part({a}.window_id, ':', 1)",
) -> int:
    """Withhold class rows whose published total leaves 1 to 4 ships unaccounted for.

    Every ship has one class, so a total row minus its published class rows gives the figures
    of the ships in the remaining classes. When those are fewer than MIN_SHIPS, the smallest
    published class row of that total is withheld too, until the remainder is zero or at least
    MIN_SHIPS. ``scope`` is the column telling class rows apart; ``is_total`` (true for total
    rows) and ``total_id`` (the total a row belongs to) are SQL with ``{a}`` for the table alias.
    The defaults fit the window tables, whose class rows have window ids like ``30d:roro``.
    Returns the rows withheld.
    """
    keys = [
        name for name, kind in db.execute(
            f"SELECT column_name, column_type FROM (DESCRIBE {table})"
        ).fetchall()
        if name != scope and kind in ("VARCHAR", "DATE", "BOOLEAN")
    ]  # fmt: skip
    same = "".join(f" AND p.{key} IS NOT DISTINCT FROM t.{key}" for key in keys)
    total_keys = "".join(f", t.{key}" for key in keys)
    withheld = 0
    while True:
        db.execute(
            f"""CREATE OR REPLACE TEMP TABLE remainder_rows AS
                WITH totals AS (
                    SELECT {total_id.format(a="t")} AS total_id, t.* FROM {table} t
                    WHERE {is_total.format(a="t")}
                ), parts AS (
                    SELECT {total_id.format(a="p")} AS total_id, p.* FROM {table} p
                    WHERE NOT ({is_total.format(a="p")})
                ), rest AS (
                    SELECT t.total_id{total_keys}, any_value(t.ships) - sum(p.ships) AS ships
                    FROM totals t JOIN parts p ON p.total_id = t.total_id{same}
                    GROUP BY ALL
                )
                SELECT p.* EXCLUDE (total_id)
                FROM parts p JOIN rest t ON p.total_id = t.total_id{same}
                WHERE t.ships > 0 AND t.ships < $k
                QUALIFY row_number() OVER (PARTITION BY t.total_id{total_keys}
                                           ORDER BY p.ships, p.{scope}) = 1""",
            {"k": MIN_SHIPS},
        )
        found = db.execute("SELECT count(*) FROM remainder_rows").fetchone()[0]
        if not found:
            break
        match = " AND ".join(f"{table}.{key} IS NOT DISTINCT FROM r.{key}"
                             for key in (scope, *keys))  # fmt: skip
        db.execute(f"DELETE FROM {table} WHERE EXISTS (SELECT 1 FROM remainder_rows r"
                   f" WHERE {match})")  # fmt: skip
        withheld += found
    db.execute("DROP TABLE remainder_rows")
    return withheld


def build_aggregates(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> dict:
    """Rebuild every window aggregate; returns rows kept and cells hidden per table."""
    now = _midnight(now or _now())
    _base_tables(db, now)
    _windows_table(db, now)
    result = {}
    db.execute("CREATE OR REPLACE TABLE agg_an_suppressed (table_name VARCHAR, cells BIGINT)")
    for table, sql in AGGREGATES.items():
        db.execute(f"CREATE OR REPLACE TABLE {table} AS {sql}")
        hidden = _apply_small_cells(db, table) if table in SMALL_CELLS else 0
        hidden += _protect_remainders(db, table)
        db.execute("INSERT INTO agg_an_suppressed VALUES (?, ?)", [table, hidden])
        result[table] = {
            "rows": db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], "hidden": hidden,
        }
    db.execute(
        """CREATE OR REPLACE TABLE agg_an_daily AS
            WITH days AS (
                SELECT c.arrival_ts::DATE AS day, v.variant, c.mmsi, c.vessel_class,
                       1 AS call, 0 AS leg,
                       0.0 AS t_co2
                FROM an_calls c, (SELECT unnest(['all', 'cleared']) AS variant) v
                WHERE v.variant = 'all' OR c.cleared
                UNION ALL
                SELECT l.arrival_ts::DATE, v.variant, l.mmsi, l.vessel_class, 0,
                       (l.kind = 'voyage')::INTEGER,
                       l.t_co2
                FROM an_legs l, (SELECT unnest(['all', 'cleared']) AS variant) v
                WHERE v.variant = 'all' OR l.cleared
            )
            SELECT day, variant, vessel_class, sum(call) AS calls, sum(leg) AS legs,
                   count(DISTINCT mmsi) AS ships, sum(t_co2) AS legs_t
            FROM days WHERE day < $today
            GROUP BY GROUPING SETS ((day, variant), (day, variant, vessel_class))
            HAVING count(DISTINCT mmsi) >= $k""",
        {"today": now.date(), "k": MIN_SHIPS},
    )
    withheld = _protect_remainders(db, "agg_an_daily", "vessel_class",
                                   "{a}.vessel_class IS NULL", "''")  # fmt: skip
    db.execute("INSERT INTO agg_an_suppressed VALUES ('agg_an_daily', ?)", [withheld])
    result["agg_an_daily"] = {
        "rows": db.execute("SELECT count(*) FROM agg_an_daily").fetchone()[0], "hidden": withheld,
    }
    return result


# --- 5. heat map, speeds and coverage from the cleaned track --------------------------------------


def _vessel_params(db: duckdb.DuckDBPyConnection) -> None:
    """Per vessel: the version 2 physics inputs, for CO2 per cleaned segment in SQL."""
    rows = db.execute(
        "SELECT mmsi, glec_vessel_class, vessel_category, length_m FROM vessels"
    ).fetchall()
    params = []
    for mmsi, glec, category, length in rows:
        vessel = VesselStatic.model_construct(mmsi=mmsi, glec_vessel_class=glec,
                                              vessel_category=category, length_m=length)
        factors = factors_for(vessel)
        size, _ = factors.size_bin(length)
        scale = length / factors.length_m if length and length > 0 else 1
        cf = CO2_PER_FUEL["VLSFO"]
        params.append({
            "mmsi": mmsi, "vessel_class": class_key(vessel),
            "main_kg_h": factors.main_kw * scale * factors.sfoc_g_kwh / 1000 * cf,
            "service_knots": factors.service_knots,
            **{f"stationary_kg_h_{i}": (size.auxiliary_kw[i] * SFC_AUXILIARY["VLSFO"]
                                        + size.boiler_kw[i] * SFC_BOILER["VLSFO"]) / 1000 * cf
               for i in range(4)},
        })  # fmt: skip
    db.execute(
        "CREATE OR REPLACE TEMP TABLE an_vessel_params (mmsi BIGINT, vessel_class VARCHAR,"
        " main_kg_h DOUBLE, service_knots DOUBLE, stationary_kg_h_0 DOUBLE,"
        " stationary_kg_h_1 DOUBLE, stationary_kg_h_2 DOUBLE, stationary_kg_h_3 DOUBLE)"
    )
    if params:
        db.execute("INSERT INTO an_vessel_params BY NAME SELECT unnest(?, recursive := true)",
                   [params])  # fmt: skip


SEGMENT_KG_H = """(CASE WHEN s.sog > 1
                        THEN p.main_kg_h * greatest(0.02, least(pow(s.sog / p.service_knots, 3), 1))
                        ELSE 0 END
                   + CASE WHEN s.sog <= 1 AND s.nav_status = 5 THEN p.stationary_kg_h_0
                          WHEN s.sog <= 3 THEN p.stationary_kg_h_1
                          WHEN s.sog <= 5 THEN p.stationary_kg_h_2
                          ELSE p.stationary_kg_h_3 END)"""


def _segments_sql(day_start: str, day_end: str) -> str:
    """Moving fixes of a span with the seconds to the ship's next fix (capped), its source and
    its modelled CO2; stationary stays come from Gold separately."""
    return f"""
        WITH fixes AS (
            SELECT mmsi, ts, latitude, longitude, coalesce(sog_knots, 0) AS sog, nav_status,
                   record_kind,
                   source,
                   least(coalesce(epoch(lead(ts) OVER (
                       PARTITION BY mmsi ORDER BY ts, record_kind DESC) - ts), 0),
                         {HEAT_GAP_S}, epoch({day_end} - ts)) AS dt
            FROM silver_ais_positions
            WHERE ts >= {day_start} - INTERVAL {HEAT_GAP_S} SECOND
              AND ts < {day_end} + INTERVAL {HEAT_GAP_S} SECOND
              AND record_kind IN ('underway', 'arrival')
              AND mmsi NOT IN (SELECT mmsi FROM suppression)
        )
        SELECT s.*, coalesce(s.dt, 0) / 3600.0 AS hours,
               coalesce(s.dt, 0) / 3600.0 * coalesce({SEGMENT_KG_H}, 0) AS co2_kg,
               coalesce(p.vessel_class, 'other') AS vessel_class
        FROM fixes s LEFT JOIN an_vessel_params p USING (mmsi)
        WHERE s.ts >= {day_start} AND s.ts < {day_end} AND s.record_kind = 'underway'"""


def _stays_sql(day_start: str, day_end: str) -> str:
    """Gold stays clipped to a span, at their centroid, with their source and CO2."""
    return f"""
        SELECT g.mmsi, g.centroid_lat AS latitude, g.centroid_lon AS longitude,
               coalesce(a.source, 'unknown') AS source,
               epoch(least(g.departed_at, {day_end}) - greatest(g.entered_at, {day_start}))
                   / 3600.0 AS hours,
               epoch(least(g.departed_at, {day_end}) - greatest(g.entered_at, {day_start}))
                   / 3600.0 * coalesce(CASE g.stay_type WHEN 'berth' THEN p.stationary_kg_h_0
                                                        ELSE p.stationary_kg_h_1 END, 0) AS co2_kg
        FROM gold_stationary_stays g
        LEFT JOIN an_vessel_params p USING (mmsi)
        LEFT JOIN silver_ais_positions a
          ON a.mmsi = g.mmsi AND a.stay_entered_at = g.entered_at AND a.record_kind = 'arrival'
        WHERE g.entered_at < {day_end} AND g.departed_at > {day_start}
          AND g.mmsi NOT IN (SELECT mmsi FROM suppression)"""


def _closed_days(db: duckdb.DuckDBPyConnection, table: str, now: datetime) -> list[date]:
    if not table_exists(db, "silver_ais_positions"):
        return []
    first, last = db.execute("SELECT min(ts), max(ts) FROM silver_ais_positions").fetchone()
    if first is None:
        return []
    done = {row[0] for row in db.execute(f"SELECT DISTINCT day FROM {table}").fetchall()}
    # A day is closed once the cleaned track has passed its end; the first day is partial.
    day, days = first.date() + timedelta(days=1), []
    while datetime.combine(day + timedelta(days=1), datetime.min.time()) <= min(last, now):
        if day not in done:
            days.append(day)
        day += timedelta(days=1)
    return days


def build_heat_days(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> int:
    """Add heat-map, speed and coverage rows for every closed day not built yet."""
    now = now or _now()
    suppression.materialize(db)
    _vessel_params(db)
    days = _closed_days(db, "agg_an_heat_day", now)
    for day in days:
        start, end = "$start", "$end"
        params = {"start": datetime.combine(day, datetime.min.time()),
                  "end": datetime.combine(day + timedelta(days=1), datetime.min.time())}
        db.execute(
            f"""INSERT INTO agg_an_heat_day
                WITH points AS (
                    SELECT latitude, longitude, source, hours, co2_kg, 1 AS positions
                    FROM ({_segments_sql(start, end)})
                    UNION ALL
                    SELECT latitude, longitude, source, hours, co2_kg, 0
                    FROM ({_stays_sql(start, end)})
                )
                SELECT $start::DATE, v.variant,
                       floor(latitude / {HEAT_CELL_DEG[0]})::INTEGER,
                       floor(longitude / {HEAT_CELL_DEG[0]})::INTEGER,
                       sum(hours), sum(positions), sum(co2_kg)
                FROM points, (SELECT unnest(['all', 'cleared']) AS variant) v
                WHERE v.variant = 'all' OR points.source IN {CLEARED}
                GROUP BY ALL""",
            params,
        )
        nordic = "('digitraffic', 'barentswatch')"
        db.execute(
            f"""INSERT INTO agg_an_speed_day
                WITH s AS (SELECT * FROM ({_segments_sql(start, end)})
                           WHERE source IN {nordic} AND sog > 1)
                SELECT $start::DATE, s.vessel_class, least(floor(s.sog), 25)::INTEGER,
                       sum(s.hours), count(DISTINCT s.mmsi)
                FROM s
                GROUP BY ALL""",
            params,
        )
        db.execute(
            """INSERT INTO agg_an_coverage_day
                SELECT $start::DATE, source, floor(latitude / 5)::INTEGER,
                       floor(longitude / 5)::INTEGER, count(*), count(DISTINCT mmsi)
                FROM silver_ais_positions
                WHERE ts >= $start AND ts < $end AND mmsi NOT IN (SELECT mmsi FROM suppression)
                GROUP BY ALL""",
            params,
        )
    return len(days)


def build_heat_windows(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> dict:
    """Window cells with distinct ships per cell, recomputed while the cleaned track covers the
    window; cells with fewer than MIN_SHIPS ships are left out."""
    now = _midnight(now or _now())
    if not table_exists(db, "silver_ais_positions"):
        return {}
    first, last = db.execute("SELECT min(ts), max(ts) FROM silver_ais_positions").fetchone()
    if first is None:
        return {}
    suppression.materialize(db)
    built = {}
    for window_id, kind, start, end in windows(db, now):
        if kind == "all":
            continue
        days_start = max(start.date(), first.date() + timedelta(days=1))
        if kind == "month" and end < now and db.execute(
            "SELECT 1 FROM agg_an_heat_windows WHERE window_id = ? AND end_ts >= ?",
            [window_id, end],
        ).fetchone():
            continue  # freeze only after the final day of the month was incorporated
        day_end = min(end.date(), last.date())
        if day_end <= days_start:
            continue
        span = {"d0": datetime.combine(days_start, datetime.min.time()),
                "d1": datetime.combine(day_end, datetime.min.time())}
        # Ships per fine cell; coarse cells take their ships from the same fine indices, so
        # values (summed from fine day rows) and ships always agree on the cell.
        db.execute(
            f"""CREATE OR REPLACE TEMP TABLE heat_points AS
                SELECT DISTINCT v.variant, s.mmsi,
                       floor(s.latitude / {HEAT_CELL_DEG[0]})::INTEGER AS lat_i,
                       floor(s.longitude / {HEAT_CELL_DEG[0]})::INTEGER AS lon_i
                FROM (
                    SELECT mmsi, latitude, longitude, source FROM silver_ais_positions
                    WHERE ts >= $d0 AND ts < $d1 AND record_kind = 'underway'
                      AND mmsi NOT IN (SELECT mmsi FROM suppression)
                    UNION ALL
                    SELECT mmsi, latitude, longitude, source
                    FROM ({_stays_sql("$d0", "$d1")})
                ) s, (SELECT unnest(['all', 'cleared']) AS variant) v
                WHERE v.variant = 'all' OR s.source IN {CLEARED}""",
            span,
        )
        candidates = {}
        for cell in HEAT_CELL_DEG:
            factor = round(cell / HEAT_CELL_DEG[0])
            db.execute(
                "DELETE FROM agg_an_heat WHERE window_id = $w AND cell_deg = $c",
                {"w": window_id, "c": cell},
            )
            db.execute(
                f"""CREATE OR REPLACE TEMP TABLE heat_cells AS
                    WITH days AS (
                        SELECT variant, floor(lat_i / {factor})::INTEGER AS lat_i,
                               floor(lon_i / {factor})::INTEGER AS lon_i,
                               sum(ship_hours) AS ship_hours, sum(positions) AS positions,
                               sum(co2_kg) AS co2_kg
                        FROM agg_an_heat_day WHERE day >= $d0 AND day < $d1 GROUP BY ALL
                    ), ships AS (
                        SELECT variant, floor(lat_i / {factor})::INTEGER AS lat_i,
                               floor(lon_i / {factor})::INTEGER AS lon_i,
                               count(DISTINCT mmsi) AS ships
                        FROM heat_points GROUP BY ALL
                    )
                    SELECT d.*, coalesce(s.ships, 0) AS ships
                    FROM days d LEFT JOIN ships s USING (variant, lat_i, lon_i)""",
                span,
            )
            candidates[cell] = dict(db.execute(
                "SELECT variant, count(*) FROM heat_cells GROUP BY variant"
            ).fetchall())  # fmt: skip
            db.execute(
                f"""INSERT INTO agg_an_heat
                    SELECT $w, variant, {cell}, lat_i, lon_i, ship_hours, positions, co2_kg, ships
                    FROM heat_cells WHERE ships >= $k""",
                {"w": window_id, "k": MIN_SHIPS},
            )
            if factor > 1:
                # A coarse cell minus its published fine cells gives the hidden fine cells
                # together: withhold the coarse cell when they hold one to four ships.
                db.execute(
                    f"""DELETE FROM agg_an_heat h USING (
                            SELECT p.variant, floor(p.lat_i / {factor})::INTEGER AS lat_i,
                                   floor(p.lon_i / {factor})::INTEGER AS lon_i
                            FROM heat_points p
                            WHERE NOT EXISTS (
                                SELECT 1 FROM agg_an_heat f
                                WHERE f.window_id = $w AND f.cell_deg = {HEAT_CELL_DEG[0]}
                                  AND f.variant = p.variant AND f.lat_i = p.lat_i
                                  AND f.lon_i = p.lon_i)
                            GROUP BY ALL HAVING count(DISTINCT p.mmsi) < $k
                        ) r
                        WHERE h.window_id = $w AND h.cell_deg = {cell} AND h.variant = r.variant
                          AND h.lat_i = r.lat_i AND h.lon_i = r.lon_i""",
                    {"w": window_id, "k": MIN_SHIPS},
                )
        for cell in HEAT_CELL_DEG:
            for variant in VARIANTS:
                published = db.execute(
                    "SELECT count(*) FROM agg_an_heat WHERE window_id = ? AND cell_deg = ?"
                    " AND variant = ?", [window_id, cell, variant],
                ).fetchone()[0]
                db.execute(
                    "INSERT OR REPLACE INTO agg_an_heat_windows VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [window_id, variant, cell, span["d0"], span["d1"], published,
                     candidates[cell].get(variant, 0) - published, now],
                )  # fmt: skip
        built[window_id] = True
    db.execute("DROP TABLE IF EXISTS heat_cells")
    db.execute("DROP TABLE IF EXISTS heat_points")
    return built


# --- the run --------------------------------------------------------------------------------------


def method_state(db) -> dict:
    """When the current emission method run finished, and how many legs it left on the version
    before (positions unreadable, or refused by the limits); a finished run means a new build."""
    row = db.execute(
        "SELECT finished_at, summary FROM emission_method_runs WHERE version = ?",
        [METHOD_VERSION],
    ).fetchone() if db.execute(
        "SELECT count(*) FROM duckdb_tables() WHERE table_name = 'emission_method_runs'"
    ).fetchone()[0] else None
    summary = json.loads(row[1]) if row and row[1] else {}
    # Abandoned (positions unreadable) and refused (failed the limits) legs both keep the
    # values of the version before.
    kept = set(summary.get("abandoned", [])) | set(summary.get("refused", {}))
    return {"method_run": str(row[0]) if row and row[0] else None,
            "legs_on_previous_method": len(kept)}


def run_analysis(serialized: Serialized, now: datetime | None = None) -> dict:
    """Publish at most once per UTC day, except for privacy corrections."""
    built = now or _now()
    if built.tzinfo is not None:
        built = built.astimezone(UTC).replace(tzinfo=None)
    cutoff = _midnight(built)

    def prepare(db):
        ensure_schema(db)
        revision = suppression.revision(db)
        prior = db.execute(
            "SELECT p.revision, r.data_through, r.method_version, r.summary, p.valid "
            "FROM analysis_publication p JOIN analysis_runs r USING (built_at)"
        ).fetchone()
        method = method_state(db)
        if (prior and prior[4] and prior[:3] == (revision, cutoff, METHOD_VERSION)
                and json.loads(prior[3]).get("method_run") == method["method_run"]):  # fmt: skip
            return revision, json.loads(prior[3])
        db.execute("UPDATE analysis_publication SET valid = FALSE WHERE singleton")
        # A routine purge marks the publication stale (rebuild, keep history); a change of the
        # suppression register withdraws history that cannot be rebuilt.
        if not prior or prior[0] not in (revision, f"{revision}:stale"):
            # Anonymous totals cannot be adjusted by ship. Invalidate past days
            # and their windows, including months outside Silver retention.
            for table in ("agg_an_heat_day", "agg_an_speed_day", "agg_an_coverage_day"):
                db.execute(f"DELETE FROM {table} WHERE day < ?", [cutoff.date()])
            db.execute("DELETE FROM agg_an_heat WHERE window_id IN "
                       "(SELECT window_id FROM agg_an_heat_windows WHERE start_ts < ?)", [cutoff])
            db.execute("DELETE FROM agg_an_heat_windows WHERE start_ts < ?", [cutoff])
        return revision, None

    revision, previous = serialized(prepare)
    method = serialized(method_state)
    if previous is not None:
        return {**previous, "reused": True}
    timings, summary = {}, {}
    steps = (
        ("stays", attribute_stays),
        ("call_sources", decide_call_sources),
        ("call_emissions", compute_call_emissions),
        ("aggregates", build_aggregates),
        ("heat_days", build_heat_days),
        ("heat_windows", build_heat_windows),
    )
    for name, step in steps:
        started = time.monotonic()
        summary[name] = serialized(lambda db, fn=step: fn(db, cutoff))
        timings[name] = round(time.monotonic() - started, 2)

    def record(db):
        if suppression.revision(db) != revision:
            raise RuntimeError("Suppression changed during the analysis build")
        db.execute(
            "INSERT OR REPLACE INTO analysis_runs VALUES (?, ?, ?, ?)",
            [built, cutoff, METHOD_VERSION,
             json.dumps({"timings_s": timings, **summary, **method}, default=str)],
        )
        db.execute("INSERT OR REPLACE INTO analysis_publication VALUES (TRUE, ?, ?, TRUE)",
                   [built, revision])

    serialized(record)
    return {"timings_s": timings, **summary, **method}


def main() -> None:
    """Measure a run on a copy of the hot buffer (it is changed in place)."""
    import argparse
    from pathlib import Path

    from app.db.connection import migrate

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    db = duckdb.connect(str(args.database), config={"threads": args.threads})
    migrate(db)
    print(json.dumps(run_analysis(lambda operation: operation(db)), indent=2, default=str))


if __name__ == "__main__":
    main()
