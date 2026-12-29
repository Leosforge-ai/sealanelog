"""Gold: versioned vessel dimension, immutable event facts, anonymous aggregates, snapshots, job.

Every dimension and fact has one surrogate key of the same kind: the first 16 hex characters of a
SHA-256 (``vessel_key``, ``port_key``, ``source_key``, ``port_call_key``, ``stay_key``,
``voyage_key``). Hashes do not shift when rows are deleted and say nothing about the vessel.

Facts hold no MMSI or IMO; they point at a ``vessel_key``, a version row of ``vessel_history``
(``dim_vessel``). Only closed events enter the facts, and a published row never changes. A
granted removal request erases: the vessel's facts that overlap the request period are deleted,
and for a whole-vessel request its versions too (see ``app/db/suppression.py`` for the rules and
``app/db/removal.py`` for the flow). Nothing is blanked or kept as an unlinked row; removals also
recompute the anonymous weekly aggregates in ``agg_port_activity``, whose cells hold at
least ``AGG_MIN_VESSELS`` distinct vessels.

Each week the dimensions, facts and aggregates are written as a dated Parquet snapshot
(``gold/snapshot=YYYY-MM-DD/``), which is also the Gold backup. Snapshots are immutable except for
recorded removals: a removal rewrites the stored files and records the outcome of every file.

One exception to "a published row never changes": when a release changes the stay rules
(``STAY_RULES``), ``apply_stay_rules`` rebuilds the stays once and replaces ``fact_stay``. Earlier
snapshots keep the old stays; the release notes name the change.
"""

import json
import logging
from datetime import UTC, date, datetime, timedelta

import duckdb

from app.config import Settings
from app.db import bronze, suppression
from app.db.analytics import attribute_stays, run_analysis
from app.db.drift_pipeline import DriftPipeline, ensure_schema
from app.db.emission_method import apply_emission_method
from app.db.lake_flusher import HEAVY_JOBS, _copy
from app.db.legs import classify_pending
from app.db.writer import BatchWriter, prune_silver, silver_needs_snapshot, table_exists
from app.engines.drift import STAY_RULES
from app.engines.emissions import METHOD_VERSION
from app.ingestion.source_licenses import AIS_SOURCE_REGISTRY

logger = logging.getLogger(__name__)

DIMENSIONS = ("dim_vessel", "dim_port", "dim_source")
FACTS = ("fact_port_call", "fact_stay", "fact_voyage")
FACT_KEY = {"fact_port_call": "port_call_key", "fact_stay": "stay_key",
            "fact_voyage": "voyage_key"}
DIMENSION_ORDER = {"dim_vessel": "vessel_key", "dim_port": "port_key", "dim_source": "source_key"}
EVENT_SOURCES = "('LOCAL_GEOFENCE', 'DIGITRAFFIC')"


def hkey(expression: str) -> str:
    """The surrogate key of a natural key expression."""
    return f"substr(sha256({expression}), 1, 16)"


SCHEMA_SQL = """
-- Append-only: a new row only when the name, flag, call sign, category or MMSI of a vessel
-- changes. identity_key is 'imo:N' when the IMO is known, else 'mmsi:N'. The size columns are
-- refreshed in place on the latest version (they are corrections, not new versions). A stub is a
-- version with an MMSI only, made for an event whose vessel we know nothing else about. A
-- whole-vessel removal deletes the vessel's rows; a removal with a period leaves them alone.
CREATE TABLE IF NOT EXISTS vessel_history (
    vessel_key        VARCHAR PRIMARY KEY,
    identity_key      VARCHAR NOT NULL,
    imo               BIGINT,
    mmsi              BIGINT,
    name              VARCHAR,
    callsign          VARCHAR,
    flag_iso2         VARCHAR,
    vessel_category   VARCHAR,
    glec_vessel_class VARCHAR,
    length_m          DOUBLE,
    beam_m            DOUBLE,
    gross_tonnage     INTEGER,
    draught_m         DOUBLE,
    is_stub           BOOLEAN NOT NULL DEFAULT FALSE,
    observed_at       TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_port_call (
    port_call_key    VARCHAR PRIMARY KEY,
    vessel_key       VARCHAR NOT NULL,
    vessel_match     VARCHAR NOT NULL,
    port_key         VARCHAR NOT NULL,
    source_key       VARCHAR,
    arrival_ts       TIMESTAMP NOT NULL,
    departure_ts     TIMESTAMP NOT NULL,
    dwell_hours      DOUBLE,
    detection_source VARCHAR,
    confidence       DOUBLE,
    published_at     TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_stay (
    stay_key     VARCHAR PRIMARY KEY,
    vessel_key   VARCHAR NOT NULL,
    vessel_match VARCHAR NOT NULL,
    port_key     VARCHAR,
    entered_at   TIMESTAMP NOT NULL,
    departed_at  TIMESTAMP NOT NULL,
    duration_s   DOUBLE,
    stay_type    VARCHAR,
    published_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_voyage (
    voyage_key                 VARCHAR PRIMARY KEY,
    vessel_key                 VARCHAR NOT NULL,
    vessel_match               VARCHAR NOT NULL,
    origin_port_key            VARCHAR NOT NULL,
    dest_port_key              VARCHAR NOT NULL,
    departure_ts               TIMESTAMP NOT NULL,
    arrival_ts                 TIMESTAMP NOT NULL,
    actual_sailed_km           DOUBLE,
    actual_sailed_nm           DOUBLE,
    avg_sog_knots              DOUBLE,
    ais_coverage_pct           DOUBLE,
    estimated_voyage_ttw_t_co2 DOUBLE,
    ttw_kg_co2_per_nm          DOUBLE,
    intensity_source           VARCHAR,
    mrv_reporting_year         INTEGER,
    boundary                   VARCHAR,
    commercial_safe            BOOLEAN,
    published_at               TIMESTAMP NOT NULL
);

-- One row per weekly snapshot folder; data_through is what Silver pruning may rely on.
CREATE TABLE IF NOT EXISTS gold_snapshot (
    snapshot_date DATE PRIMARY KEY,
    built_at      TIMESTAMP NOT NULL,
    data_through  TIMESTAMP NOT NULL,
    row_counts    VARCHAR NOT NULL
);

-- Append-only register of removal requests; see app/db/removal.py. The period says which data
-- the request covers: since empty = from the beginning, until empty = ongoing. redaction_run is
-- set only when the database and every stored snapshot file are done (see removal_actions).
CREATE TABLE IF NOT EXISTS removal_requests (
    request_id             VARCHAR PRIMARY KEY,
    mmsi                   BIGINT,
    imo                    BIGINT,
    resolved_mmsis         VARCHAR NOT NULL,
    received_at            TIMESTAMP NOT NULL,
    decided_at             TIMESTAMP,
    period_start           TIMESTAMP,
    period_end             TIMESTAMP,
    decision               VARCHAR NOT NULL,
    justification_category VARCHAR NOT NULL,
    verification_method    VARCHAR,
    justification_text     VARCHAR,
    requester_contact      VARCHAR,
    redaction_run          VARCHAR
);

-- What a removal did, one row per database table and per snapshot file: the accountability
-- record. status: done | unchanged | failed. A request with a failed row stays incomplete.
CREATE TABLE IF NOT EXISTS removal_actions (
    request_id   VARCHAR NOT NULL,
    attempt      INTEGER NOT NULL,
    target       VARCHAR NOT NULL,
    rows_deleted BIGINT,
    status       VARCHAR NOT NULL,
    detail       VARCHAR,
    recorded_at  TIMESTAMP NOT NULL
);

-- Anonymous weekly port activity: one row per ISO week, port, vessel category and length band,
-- only for cells with at least AGG_MIN_VESSELS distinct vessels. Weeks close after
-- AGG_GRACE_DAYS and are corrected on removal.
CREATE TABLE IF NOT EXISTS agg_port_activity (
    week_start      DATE NOT NULL,
    port_key        VARCHAR NOT NULL,
    vessel_category VARCHAR NOT NULL,
    length_band     VARCHAR NOT NULL,
    vessels         INTEGER NOT NULL,
    port_calls      INTEGER NOT NULL,
    dwell_hours     DOUBLE NOT NULL,
    PRIMARY KEY (week_start, port_key, vessel_category, length_band)
);

-- Weeks already aggregated, with the number of cells kept and suppressed.
CREATE TABLE IF NOT EXISTS agg_weeks (
    week_start       DATE PRIMARY KEY,
    built_at         TIMESTAMP NOT NULL,
    cells            INTEGER NOT NULL,
    suppressed_cells INTEGER NOT NULL
);
"""


def _source_rows() -> str:
    return ", ".join(
        f"('{source}', {'TRUE' if safe else 'FALSE'})"
        for source, safe in sorted(AIS_SOURCE_REGISTRY.items())
    )


def views_sql() -> str:
    return f"""
CREATE OR REPLACE VIEW dim_vessel AS
WITH h AS (
    SELECT *, coalesce(imo, max(imo) OVER (PARTITION BY mmsi)) AS canon_imo FROM vessel_history
), k AS (
    SELECT *, CASE WHEN canon_imo IS NOT NULL THEN 'imo:' || canon_imo
                   WHEN mmsi IS NOT NULL THEN 'mmsi:' || mmsi
                   ELSE 'key:' || vessel_key END AS chain
    FROM h
)
SELECT vessel_key, imo, mmsi, name, callsign, flag_iso2, vessel_category, glec_vessel_class,
       length_m, beam_m, gross_tonnage, draught_m, is_stub,
       observed_at AS valid_from,
       lead(observed_at) OVER w AS valid_to,
       lead(observed_at) OVER w IS NULL AS is_current
FROM k WINDOW w AS (PARTITION BY chain ORDER BY observed_at, vessel_key);

CREATE OR REPLACE VIEW dim_port AS
SELECT {hkey('port_id')} AS port_key, port_id, unlocode, wpi_number, name, country_code,
       latitude, longitude, harbor_size, harbor_type, geofence_radius_m
FROM ports;

CREATE OR REPLACE VIEW dim_source AS
SELECT {hkey('source')} AS source_key, source, commercial_safe
FROM (VALUES {_source_rows()}) AS t(source, commercial_safe);
"""


def _drop_old_fact_views(db: duckdb.DuckDBPyConnection) -> None:
    """The first Gold iteration defined the facts as views; they are tables now."""
    for name in FACTS:
        kind = db.execute(
            "SELECT table_type FROM information_schema.tables WHERE table_name = ?", [name]
        ).fetchone()
        if kind and kind[0] == "VIEW":
            db.execute(f"DROP VIEW {name}")


def _drop_retired_parts(db: duckdb.DuckDBPyConnection) -> None:
    """Earlier iterations had tombstones (redaction_id) and an API backfill (enrichment_attempts).

    Both are gone (owner decision 2026-12-16: erase only; static data from the source files).
    """
    db.execute("DROP TABLE IF EXISTS enrichment_attempts")
    if db.execute(
        "SELECT count(*) FROM information_schema.columns "
        "WHERE table_name = 'vessel_history' AND column_name = 'redaction_id'"
    ).fetchone()[0]:
        db.execute("DROP VIEW IF EXISTS dim_vessel")
        db.execute("ALTER TABLE vessel_history DROP COLUMN redaction_id")


def ensure_gold_schema(db: duckdb.DuckDBPyConnection) -> None:
    """Tables only; also what the removal CLI needs (``removal_requests``)."""
    _drop_old_fact_views(db)
    db.execute(SCHEMA_SQL)
    _drop_retired_parts(db)


def ensure_gold_views(db: duckdb.DuckDBPyConnection) -> None:
    ensure_schema(db)  # Silver tables and the Gold stays table
    ensure_gold_schema(db)
    db.execute(views_sql())


# --- 1. vessel history ------------------------------------------------------------------------

RECORD_CHANGES = f"""
INSERT INTO vessel_history (vessel_key, identity_key, imo, mmsi, name, callsign, flag_iso2,
                            vessel_category, glec_vessel_class, length_m, beam_m, gross_tonnage,
                            draught_m, observed_at)
WITH cur AS (
    SELECT coalesce('imo:' || imo, 'mmsi:' || mmsi) AS identity_key, imo, mmsi, name, callsign,
           flag_iso2, vessel_category, glec_vessel_class, length_m, beam_m, gross_tonnage,
           draught_m, first_seen_at
    FROM vessels v
    WHERE NOT {suppression.whole_suppressed('v.mmsi')}
    -- Two MMSIs can carry the same IMO (a reflag); the most recently updated row is current.
    QUALIFY row_number() OVER (PARTITION BY coalesce('imo:' || imo, 'mmsi:' || mmsi)
                               ORDER BY last_updated_at DESC NULLS LAST, mmsi DESC) = 1
), last AS (
    SELECT * FROM vessel_history
    QUALIFY row_number() OVER (PARTITION BY identity_key ORDER BY observed_at DESC, vessel_key DESC)
            = 1
), new AS (
    SELECT c.*,
           CASE WHEN l.identity_key IS NULL THEN coalesce(c.first_seen_at, $now) ELSE $now END
               AS observed_at
    FROM cur c LEFT JOIN last l USING (identity_key)
    WHERE l.identity_key IS NULL
       OR (l.mmsi, l.name, l.callsign, l.flag_iso2, l.vessel_category)
          IS DISTINCT FROM (c.mmsi, c.name, c.callsign, c.flag_iso2, c.vessel_category)
)
SELECT {hkey("identity_key || '|' || observed_at::VARCHAR || '|real'")},
       identity_key, imo, mmsi, name, callsign, flag_iso2, vessel_category, glec_vessel_class,
       length_m, beam_m, gross_tonnage, draught_m, observed_at
FROM new
"""

REFRESH_SIZES = """
UPDATE vessel_history h SET
    length_m = coalesce(v.length_m, h.length_m), beam_m = coalesce(v.beam_m, h.beam_m),
    gross_tonnage = coalesce(v.gross_tonnage, h.gross_tonnage),
    draught_m = coalesce(v.draught_m, h.draught_m)
FROM vessels v
WHERE h.mmsi = v.mmsi
  AND NOT EXISTS (
      SELECT 1 FROM vessel_history n
      WHERE n.identity_key = h.identity_key
        AND (n.observed_at, n.vessel_key) > (h.observed_at, h.vessel_key))
  AND (h.length_m, h.beam_m, h.gross_tonnage, h.draught_m)
      IS DISTINCT FROM (coalesce(v.length_m, h.length_m), coalesce(v.beam_m, h.beam_m),
                        coalesce(v.gross_tonnage, h.gross_tonnage),
                        coalesce(v.draught_m, h.draught_m))
"""


def record_vessel_changes(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> int:
    """Append a version row for every new vessel and every change of a tracked attribute.

    A vessel's first version starts when we first saw it (``vessels.first_seen_at``), later
    versions when the change was detected. A vessel removed as a whole is never recorded again.
    """
    suppression.materialize(db)
    before = db.execute("SELECT count(*) FROM vessel_history").fetchone()[0]
    db.execute(RECORD_CHANGES, {"now": now or datetime.now(UTC).replace(tzinfo=None)})
    added = db.execute("SELECT count(*) FROM vessel_history").fetchone()[0] - before
    db.execute(REFRESH_SIZES)
    return added


def _event_intervals(db: duckdb.DuckDBPyConnection) -> str:
    """Every closed event of the operational tables as (mmsi, start, end)."""
    parts = [
        f"SELECT mmsi, arrival_ts AS t_start, departure_ts AS t_end FROM port_calls "
        f"WHERE departure_ts IS NOT NULL AND detection_source IN {EVENT_SOURCES}",
        "SELECT mmsi, departure_ts, arrival_ts FROM voyages",
    ]
    if table_exists(db, "gold_stationary_stays"):
        parts.append(
            "SELECT mmsi, entered_at, departed_at FROM gold_stationary_stays WHERE NOT is_open"
        )
    return " UNION ALL ".join(parts)


def ensure_stub_vessels(db: duckdb.DuckDBPyConnection) -> int:
    """A stub version for every event vessel that has no version yet (MMSI only, name empty).

    It starts at the vessel's earliest event that is not suppressed, so no Gold event is ever
    without a vessel key and a suppressed event cannot leak through the stub's start time.
    """
    suppression.materialize(db)
    events = _event_intervals(db)
    suppressed = suppression.interval_suppressed("e.mmsi", "e.t_start", "e.t_end")
    before = db.execute("SELECT count(*) FROM vessel_history").fetchone()[0]
    db.execute(f"""
        INSERT INTO vessel_history (vessel_key, identity_key, mmsi, is_stub, observed_at)
        SELECT {hkey("'mmsi:' || mmsi || '|' || observed_at::VARCHAR || '|stub'")},
               'mmsi:' || mmsi, mmsi, TRUE, observed_at
        FROM (SELECT mmsi, min(t_start) AS observed_at FROM ({events}) e
              WHERE NOT {suppressed}
                AND mmsi NOT IN (SELECT mmsi FROM vessel_history WHERE mmsi IS NOT NULL)
              GROUP BY mmsi)
    """)
    return db.execute("SELECT count(*) FROM vessel_history").fetchone()[0] - before


# --- 2. facts (closed events only, never rewritten) ------------------------------------------

# Per fact: source, filter, key, anchor time, event interval (start, end) and the value columns.
FACT_SOURCES = {
    "fact_port_call": (
        "port_calls e LEFT JOIN port_call_provenance p USING (call_id)",
        "e.departure_ts IS NOT NULL AND e.detection_source IN " + EVENT_SOURCES,
        hkey("e.call_id"), "e.arrival_ts", ("e.arrival_ts", "e.departure_ts"),
        f"""{hkey('e.port_id')}, {hkey('p.source')} , e.arrival_ts, e.departure_ts, e.dwell_hours,
            e.detection_source, e.confidence""",
    ),
    "fact_stay": (
        "gold_stationary_stays e",
        "NOT e.is_open",
        hkey("e.mmsi::VARCHAR || '|' || e.entered_at::VARCHAR"), "e.entered_at",
        ("e.entered_at", "e.departed_at"),
        f"{hkey('e.port_id')}, e.entered_at, e.departed_at, e.duration_s, e.stay_type",
    ),
    "fact_voyage": (
        "voyages e",
        "TRUE",
        hkey("e.voyage_id"), "e.departure_ts", ("e.departure_ts", "e.arrival_ts"),
        f"""{hkey('e.origin_port_id')}, {hkey('e.dest_port_id')}, e.departure_ts, e.arrival_ts,
            e.actual_sailed_km, e.actual_sailed_nm, e.avg_sog_knots, e.ais_coverage_pct,
            e.estimated_voyage_ttw_t_co2, e.ttw_kg_co2_per_nm, e.intensity_source,
            e.mrv_reporting_year, coalesce(e.boundary, 'TTW'),
            coalesce(e.commercial_safe, FALSE)""",
    ),
}
# A NULL port gives a NULL key: sha256(NULL) is NULL, which fact_stay allows.
# The event interval of each fact table's own columns, for removals and snapshot rewrites.
FACT_INTERVAL = {
    "fact_port_call": ("arrival_ts", "departure_ts"),
    "fact_stay": ("entered_at", "departed_at"),
    "fact_voyage": ("departure_ts", "arrival_ts"),
}


def _publish_sql(fact: str, only: str) -> str:
    source, where, key, when, (start, end), values = FACT_SOURCES[fact]
    suppressed = suppression.interval_suppressed("e.mmsi", start, end)
    return f"""
    INSERT INTO {fact}
    WITH ev AS (
        SELECT e.mmsi, {key} AS fact_key, {when} AS t FROM {source}
        WHERE {where} AND NOT {suppressed} {only}
          AND {key} NOT IN (SELECT {FACT_KEY[fact]} FROM {fact})
    ), picked AS (
        SELECT ev.fact_key, d.vessel_key, d.is_stub,
               (ev.t >= d.valid_from AND (d.valid_to IS NULL OR ev.t < d.valid_to)) AS is_exact
        FROM ev JOIN dim_vessel d ON d.mmsi = ev.mmsi
        QUALIFY row_number() OVER (
            PARTITION BY ev.fact_key
            ORDER BY (ev.t >= d.valid_from AND (d.valid_to IS NULL OR ev.t < d.valid_to)) DESC,
                     CASE WHEN ev.t >= d.valid_from AND (d.valid_to IS NULL OR ev.t < d.valid_to)
                          THEN -epoch(d.valid_from) ELSE epoch(d.valid_from) END,
                     d.vessel_key) = 1
    )
    SELECT {key}, k.vessel_key,
           CASE WHEN k.is_stub THEN 'stub' WHEN k.is_exact THEN 'exact'
                ELSE 'earliest_known' END,
           {values}, $published
    FROM {source}
    JOIN picked k ON k.fact_key = {key}
    WHERE {where}
    """


def publish_events(
    db: duckdb.DuckDBPyConnection, now: datetime | None = None, *, mmsi: int | None = None
) -> dict[str, int]:
    """Add closed events that are not yet in Gold. ``mmsi`` limits it to one vessel.

    Run after ``record_vessel_changes`` and ``ensure_stub_vessels``: an event whose vessel has no
    version yet is skipped until it has one, never published with an empty key. An event that
    overlaps a suppression window is never published, however late it arrives.
    """
    suppression.materialize(db)
    published_at = now or datetime.now(UTC).replace(tzinfo=None)
    only = "AND e.mmsi = $mmsi" if mmsi is not None else ""
    parameters = {"published": published_at} | ({"mmsi": mmsi} if mmsi is not None else {})
    added = {}
    for fact in FACTS:
        if fact == "fact_stay" and not table_exists(db, "gold_stationary_stays"):
            continue
        before = db.execute(f"SELECT count(*) FROM {fact}").fetchone()[0]
        db.execute(_publish_sql(fact, only), parameters)
        added[fact] = db.execute(f"SELECT count(*) FROM {fact}").fetchone()[0] - before
    return added


# --- 3. anonymous aggregates ------------------------------------------------------------------

AGG_MIN_VESSELS = 5  # a cell with fewer distinct vessels is not stored
AGG_GRACE_DAYS = 14  # a week is aggregated once it has been closed this long (late closing calls)
LENGTH_BAND = """CASE WHEN d.length_m IS NULL OR d.length_m <= 0 THEN 'unknown'
                      WHEN d.length_m < 50 THEN '<50 m' WHEN d.length_m < 100 THEN '50-100 m'
                      WHEN d.length_m < 200 THEN '100-200 m' ELSE '>=200 m' END"""


def _week_query(facts: str, dimension: str, predicate: str) -> str:
    hidden = suppression.interval_suppressed("d.mmsi", "f.arrival_ts", "f.departure_ts")
    return f"""
        SELECT date_trunc('week', f.arrival_ts)::DATE AS week_start, f.port_key,
               coalesce(d.vessel_category, 'unknown') AS vessel_category,
               {LENGTH_BAND} AS length_band,
               count(DISTINCT coalesce('imo:' || d.imo, 'mmsi:' || d.mmsi, f.vessel_key))
                   AS vessels,
               count(*) AS port_calls,
               sum(epoch(f.departure_ts) - epoch(f.arrival_ts)) / 3600.0 AS dwell_hours
        FROM {facts} f LEFT JOIN {dimension} d USING (vessel_key)
        WHERE ({predicate}) AND NOT {hidden}
        GROUP BY ALL
    """


def refresh_weeks(db: duckdb.DuckDBPyConnection) -> None:
    """Recount previously closed weeks inside the caller's removal transaction."""
    cells = _week_query(
        "fact_port_call", "dim_vessel",
        "date_trunc('week', f.arrival_ts)::DATE IN (SELECT week_start FROM agg_weeks)",
    )
    db.execute(f"CREATE OR REPLACE TEMP TABLE refreshed_weeks AS {cells}")
    db.execute("DELETE FROM agg_port_activity WHERE week_start IN "
               "(SELECT week_start FROM agg_weeks)")
    db.execute("INSERT INTO agg_port_activity SELECT * FROM refreshed_weeks WHERE vessels >= ?",
               [AGG_MIN_VESSELS])
    db.execute(
        """UPDATE agg_weeks w SET cells = c.kept, suppressed_cells = c.hidden
           FROM (SELECT a.week_start, count(*) FILTER (vessels >= $k) AS kept,
                        count(*) FILTER (vessels < $k) AS hidden
                 FROM agg_weeks a LEFT JOIN refreshed_weeks USING (week_start)
                 GROUP BY a.week_start) c WHERE w.week_start = c.week_start""",
        {"k": AGG_MIN_VESSELS},
    )


def aggregate_weeks(
    db: duckdb.DuckDBPyConnection, today: date | None = None, now: datetime | None = None
) -> dict[str, int]:
    """Aggregate every closed week not aggregated yet; removals refresh closed weeks.

    One cell is an ISO week (Monday), a port, a vessel category and a length band. Distinct
    vessels are counted by IMO, else MMSI, else version key. Cells under ``AGG_MIN_VESSELS`` are
    dropped and only counted in ``agg_weeks``.
    """
    today = today or datetime.now(UTC).date()
    built_at = now or datetime.now(UTC).replace(tzinfo=None)
    cutoff = date.fromordinal(today.toordinal() - today.weekday()) - timedelta(days=AGG_GRACE_DAYS)
    suppression.materialize(db)
    cells = _week_query(
        "fact_port_call", "dim_vessel",
        "date_trunc('week', f.arrival_ts)::DATE + INTERVAL 7 DAY <= $cutoff "
        "AND date_trunc('week', f.arrival_ts)::DATE NOT IN (SELECT week_start FROM agg_weeks)",
    )
    db.execute(f"CREATE OR REPLACE TEMP TABLE agg_cells AS {cells}", {"cutoff": cutoff})
    try:
        db.begin()
        db.execute(
            "INSERT INTO agg_port_activity SELECT week_start, port_key, vessel_category, "
            "length_band, vessels, port_calls, dwell_hours FROM agg_cells WHERE vessels >= $k",
            {"k": AGG_MIN_VESSELS},
        )
        db.execute(
            "INSERT INTO agg_weeks SELECT week_start, $built, count(*) FILTER (vessels >= $k), "
            "count(*) FILTER (vessels < $k) FROM agg_cells GROUP BY week_start",
            {"built": built_at, "k": AGG_MIN_VESSELS},
        )
        db.commit()
        weeks, kept, dropped = db.execute(
            "SELECT count(DISTINCT week_start), count(*) FILTER (vessels >= $k), "
            "count(*) FILTER (vessels < $k) FROM agg_cells", {"k": AGG_MIN_VESSELS}
        ).fetchone()
    except Exception:
        db.rollback()
        raise
    finally:
        db.execute("DROP TABLE IF EXISTS agg_cells")
    return {"weeks": weeks, "cells": kept, "suppressed_cells": dropped}


# --- 4. dated snapshots ----------------------------------------------------------------------

AGGREGATES = {"agg_port_activity": "week_start, port_key, vessel_category, length_band"}


def snapshot_due(db: duckdb.DuckDBPyConnection, today: date, interval_days: int) -> bool:
    last = db.execute("SELECT max(snapshot_date) FROM gold_snapshot").fetchone()[0]
    return last is None or today >= last + timedelta(days=interval_days)


def snapshot_uri(base: str, snapshot_date: date, name: str) -> str:
    return f"{base}/gold/snapshot={snapshot_date:%Y-%m-%d}/{name}.parquet"


def _published_query(name: str) -> str:
    """What a snapshot holds of one table: everything that no suppression window covers."""
    if name in AGGREGATES:
        return f"SELECT * FROM {name} ORDER BY {AGGREGATES[name]}"
    if name == "dim_vessel":
        return (
            "SELECT * FROM dim_vessel d WHERE d.mmsi IS NULL OR NOT "
            f"{suppression.whole_suppressed('d.mmsi')} ORDER BY vessel_key"
        )
    if name in FACTS:
        start, end = FACT_INTERVAL[name]
        hidden = suppression.interval_suppressed("d.mmsi", f"f.{start}", f"f.{end}")
        return (
            f"SELECT f.* FROM {name} f LEFT JOIN dim_vessel d USING (vessel_key) "
            f"WHERE d.mmsi IS NULL OR NOT {hidden} ORDER BY f.{FACT_KEY[name]}"
        )
    return f"SELECT * FROM {name} ORDER BY {DIMENSION_ORDER[name]}"


def build_snapshot(
    db: duckdb.DuckDBPyConnection, base: str, snapshot_date: date, now: datetime | None = None
) -> dict[str, int]:
    """Write every dimension, fact and aggregate once under a new date.

    An existing date is never rewritten by a build; only a recorded removal rewrites files.
    """
    if db.execute(
        "SELECT 1 FROM gold_snapshot WHERE snapshot_date = ?", [snapshot_date]
    ).fetchone():
        raise ValueError(f"Snapshot {snapshot_date} already exists; a correction needs a new date")
    suppression.materialize(db)
    built_at = now or datetime.now(UTC).replace(tzinfo=None)
    through = (
        db.execute("SELECT max(as_of) FROM silver_checkpoints").fetchone()[0]
        if table_exists(db, "silver_checkpoints") else None
    )
    counts = {}
    for name in (*DIMENSIONS, *FACTS, *AGGREGATES):
        counts[name] = _copy(db, snapshot_uri(base, snapshot_date, name), _published_query(name),
                             [])
    db.execute(
        "INSERT INTO gold_snapshot (snapshot_date, built_at, data_through, row_counts) "
        "VALUES (?, ?, ?, ?)",
        [snapshot_date, built_at, through or built_at, repr(counts)],
    )
    return counts


def rewrite_snapshots(
    db: duckdb.DuckDBPyConnection, base: str, *, aggregates_only: bool = False,
) -> list[dict]:
    """Apply every suppression window to every stored snapshot file; one outcome per file.

    Facts are mapped to vessels through the snapshot's own ``dim_vessel`` file, so a removal also
    reaches versions that are no longer in the database. That file is rewritten last, and only
    when every fact file of the snapshot succeeded, so a retry can still map the facts. A file
    without anything to remove is not rewritten (``unchanged``); a missing or failing file is
    ``failed`` and the caller keeps the request incomplete.
    Weekly cells use the snapshot’s own facts and dimension.
    """
    suppression.materialize(db)
    outcomes = []
    days = [row[0] for row in db.execute(
        "SELECT snapshot_date FROM gold_snapshot ORDER BY snapshot_date").fetchall()]
    for day in days:
        dim_uri = snapshot_uri(base, day, "dim_vessel")
        try:
            db.execute(
                "CREATE OR REPLACE TEMP TABLE snap_dim AS SELECT "
                "vessel_key, mmsi, imo, vessel_category, length_m "
                "FROM read_parquet($uri)", {"uri": dim_uri},
            )
        except (duckdb.Error, OSError) as error:
            for name in (AGGREGATES if aggregates_only else ("dim_vessel", *FACTS, *AGGREGATES)):
                outcomes.append({"target": snapshot_uri(base, day, name), "status": "failed",
                                 "rows_deleted": None, "detail": type(error).__name__})
            continue
        targets = {}
        for fact in FACTS:
            start, end = FACT_INTERVAL[fact]
            hidden = suppression.interval_suppressed("m.mmsi", f"f.{start}", f"f.{end}")
            targets[fact] = (
                snapshot_uri(base, day, fact),
                f"SELECT f.* FROM read_parquet($uri) f LEFT JOIN snap_dim m USING (vessel_key) "
                f"WHERE m.mmsi IS NULL OR NOT {hidden}",
            )
        weekly = _week_query("read_parquet($calls)", "snap_dim", "TRUE")
        # Only republish keys already in this snapshot. A retry may see an
        # already-corrected fact file, so compare totals as well as row counts.
        targets["agg_port_activity"] = (
            snapshot_uri(base, day, "agg_port_activity"),
            f"SELECT c.* FROM ({weekly}) c SEMI JOIN read_parquet($uri) a "
            f"USING ({AGGREGATES['agg_port_activity']}) WHERE c.vessels >= {AGG_MIN_VESSELS}",
        )
        targets["dim_vessel"] = (
            dim_uri,
            "SELECT * FROM read_parquet($uri) d WHERE d.mmsi IS NULL OR NOT "
            f"{suppression.whole_suppressed('d.mmsi')}",
        )
        day_failed = False
        for name, (uri, query) in targets.items():
            if aggregates_only and name not in AGGREGATES:
                continue
            if name in AGGREGATES and day_failed:
                continue  # retain the dimension and retry after the failed fact
            if name == "dim_vessel" and day_failed:
                outcomes.append({"target": uri, "status": "failed", "rows_deleted": None,
                                 "detail": "deferred until the snapshot's fact files are done"})
                continue
            try:
                before = db.execute(
                    "SELECT count(*) FROM read_parquet($uri)", {"uri": uri}).fetchone()[0]
                params = {"uri": uri}
                if name in AGGREGATES:
                    params["calls"] = snapshot_uri(base, day, "fact_port_call")
                db.execute(f"CREATE OR REPLACE TEMP TABLE kept_rows AS {query}", params)
                kept = db.execute("SELECT count(*) FROM kept_rows").fetchone()[0]
                if kept == before and (name not in AGGREGATES or not db.execute(
                    "SELECT * FROM kept_rows EXCEPT SELECT * FROM "
                    "read_parquet(?, hive_partitioning=false) LIMIT 1", [uri]
                ).fetchone()):
                    outcomes.append({"target": uri, "status": "unchanged", "rows_deleted": 0,
                                     "detail": None})
                    continue
                order = DIMENSION_ORDER.get(name) or AGGREGATES.get(name) or FACT_KEY[name]
                written = _copy(db, uri, f"SELECT * FROM kept_rows ORDER BY {order}", [])
                check = db.execute(
                    "SELECT count(*) FROM read_parquet($uri)", {"uri": uri}).fetchone()[0]
                if written != kept or check != kept:
                    raise OSError(f"wrote {written}, read back {check}, expected {kept}")
                outcomes.append({"target": uri, "status": "done", "rows_deleted": before - kept,
                                 "detail": None})
            except (duckdb.Error, OSError) as error:
                day_failed = True
                outcomes.append({"target": uri, "status": "failed", "rows_deleted": None,
                                 "detail": type(error).__name__})
            finally:
                db.execute("DROP TABLE IF EXISTS kept_rows")
        db.execute("DROP TABLE IF EXISTS snap_dim")
    return outcomes


def refresh_blocked_aggregates(db: duckdb.DuckDBPyConnection, base: str) -> None:
    """Plain blocks have no removal_actions retry queue. Retry at the next Gold run."""
    if not table_exists(db, "agg_weeks") or not db.execute(
        "SELECT 1 FROM mmsi_blocklist LIMIT 1"
    ).fetchone():
        return
    db.execute("CREATE TABLE IF NOT EXISTS gold_aggregate_revision "
               "(singleton BOOLEAN PRIMARY KEY CHECK (singleton), revision VARCHAR)")
    revision = suppression.revision(db)
    if db.execute("SELECT revision FROM gold_aggregate_revision").fetchone() == (revision,):
        return
    ensure_gold_views(db)
    suppression.materialize(db)
    db.begin()
    try:
        refresh_weeks(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    results = rewrite_snapshots(db, base, aggregates_only=True)
    if any(row["status"] == "failed" for row in results):
        raise OSError("Weekly snapshot correction incomplete")
    db.execute("INSERT OR REPLACE INTO gold_aggregate_revision VALUES (TRUE, ?)", [revision])


# --- stay rule corrections ----------------------------------------------------------------------

DRIFT_TABLES = ("silver_ais_positions", "gold_stationary_stays", "silver_checkpoints",
                "silver_stay_state")  # fmt: skip
REBUILD_LAKE = "stay_rebuild_lake"
REBUILD_BRONZE = "stay_rebuild_bronze"
BRONZE_COLUMNS = (
    "mmsi, ts, latitude, longitude, sog_knots, cog_deg, heading_deg, nav_status, source"
)
# Lake hours this far past the oldest hot-buffer row are staged too, so a hot-buffer prune
# during the rebuild cannot take rows away from it.
HOT_MARGIN = timedelta(hours=6)


def _stage_bronze(db: duckdb.DuckDBPyConnection, start: datetime) -> int:
    """Bronze from ``start``: lake hours that left the hot buffer, plus the hot buffer.

    Fails before anything changes if an hour that holds Silver rows is in neither.
    """
    hot_start = db.execute("SELECT min(ts) FROM ais_positions").fetchone()[0]
    until = hot_start + HOT_MARGIN if hot_start else datetime.max
    lake = bronze.lake_hours(db)
    lake = {hour: uri for hour, uri in lake.items() if start - timedelta(hours=1) <= hour < until}
    needed = {
        hour for (hour,) in db.execute(
            "SELECT DISTINCT date_trunc('hour', ts) FROM silver_ais_positions WHERE ts < ?",
            [hot_start or datetime.max],
        ).fetchall()
    }  # fmt: skip
    if missing := sorted(needed - lake.keys()):
        raise RuntimeError(f"Stay rebuild stopped: {len(missing)} hours of Bronze are in neither"
                           f" the hot buffer nor the lake, from {missing[0]}")  # fmt: skip
    if lake:
        db.execute(
            f"CREATE OR REPLACE TABLE {REBUILD_LAKE} AS SELECT {BRONZE_COLUMNS}"
            " FROM read_parquet(?) WHERE ts >= ?",
            [list(dict.fromkeys(lake[hour] for hour in sorted(lake))), start - timedelta(hours=1)],
        )
    else:
        db.execute(f"CREATE OR REPLACE TABLE {REBUILD_LAKE} AS"
                   f" SELECT {BRONZE_COLUMNS} FROM ais_positions WHERE FALSE")  # fmt: skip
    db.execute(
        f"CREATE OR REPLACE VIEW {REBUILD_BRONZE} AS"
        f" SELECT {BRONZE_COLUMNS} FROM {REBUILD_LAKE}"
        f" UNION ALL SELECT {BRONZE_COLUMNS} FROM ais_positions"
    )
    return len(lake)


def apply_stay_rules(writer: BatchWriter, now: datetime | None = None) -> dict | None:
    """Rebuild Silver, the stays and ``fact_stay`` once when ``STAY_RULES`` is newer than the
    version that built them. Returns a summary when it rebuilt, otherwise None.

    Silver is rebuilt from the first window it ever covered, reading hours that have left the
    hot buffer back from the lake. ``fact_stay`` is then deleted and published again from the
    rebuilt stays under the usual suppression rules, so removed vessels stay removed. An
    interrupted rebuild starts again on the next run.
    """
    now = now or datetime.now(UTC).replace(tzinfo=None)

    def plan(db) -> datetime | None:
        ensure_schema(db)
        row = db.execute(
            "SELECT rebuild_from, finished_at FROM silver_rules WHERE version = ?", [STAY_RULES]
        ).fetchone()
        if row:
            return row[0] if row[1] is None else None
        start = db.execute("SELECT min(window_start) FROM silver_checkpoints").fetchone()[0]
        db.execute(
            "INSERT INTO silver_rules VALUES (?, ?, ?, ?, ?)",
            [STAY_RULES, start, now, None if start else now,
             None if start else "nothing to rebuild"],
        )  # fmt: skip
        return start

    start = writer.serialized(plan)
    if start is None:
        return None
    end = now.replace(minute=0, second=0, microsecond=0)
    stays_before = writer.serialized(lambda db: _count(db, "gold_stationary_stays"))
    facts_before = writer.serialized(lambda db: _count(db, "fact_stay"))
    lake_hours = writer.serialized(lambda db: _stage_bronze(db, start))
    try:

        def drop(db):
            for table in DRIFT_TABLES:
                db.execute(f"DROP TABLE IF EXISTS {table}")

        writer.serialized(drop)
        stats = DriftPipeline(writer, bronze=REBUILD_BRONZE).run(start, end)
    finally:

        def unstage(db):
            db.execute(f"DROP VIEW IF EXISTS {REBUILD_BRONZE}")
            db.execute(f"DROP TABLE IF EXISTS {REBUILD_LAKE}")

        writer.serialized(unstage)

    def republish(db):
        db.begin()
        try:
            db.execute("DELETE FROM fact_stay")
            ensure_stub_vessels(db)
            publish_events(db, now)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return _count(db, "gold_stationary_stays"), _count(db, "fact_stay")

    stays_after, facts_after = writer.serialized(republish)
    summary = {
        "rules": STAY_RULES, "rebuilt_from": start.isoformat(), "rebuilt_to": end.isoformat(),
        "lake_hours": lake_hours, "bronze_rows": stats.bronze_rows,
        "stays_before": stays_before, "stays_after": stays_after,
        "fact_stay_before": facts_before, "fact_stay_after": facts_after,
    }  # fmt: skip
    writer.serialized(lambda db: db.execute(
        "UPDATE silver_rules SET finished_at = ?, summary = ? WHERE version = ?",
        [datetime.now(UTC).replace(tzinfo=None), json.dumps(summary), STAY_RULES],
    ))  # fmt: skip
    return summary


def _count(db: duckdb.DuckDBPyConnection, table: str) -> int:
    if not table_exists(db, table):
        return 0
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


# --- the periodic job ---------------------------------------------------------------------------


def make_silver_gold_job(writer: BatchWriter, settings: Settings, halt=None):
    """Clean new Bronze, record vessel changes and stubs, publish events, aggregate, snapshot,
    prune Silver. ``halt`` (a ``threading.Event``) stops an emission method run between legs at
    shutdown; the run resumes next time. Pruning also runs on its own schedule
    (``make_silver_prune_job``), so it never waits for this job."""

    def silver_gold_job() -> None:
        with HEAVY_JOBS:
            _silver_gold_run()

    def _silver_gold_run() -> None:
        try:
            # A failed correction is retried next run; the regular cleaning still runs, so
            # Bronze never leaves the hot buffer unprocessed.
            if corrected := apply_stay_rules(writer):
                logger.info("Stay rules %s applied: %s", STAY_RULES, corrected)
        except Exception:
            logger.exception("Applying stay rules %s failed; retrying next run", STAY_RULES)
        try:
            try:
                stats = DriftPipeline(writer).run()
                logger.info("Silver/Gold cleaning: %s", stats)
            except ValueError as error:  # nothing to process yet
                logger.info("Silver/Gold cleaning skipped: %s", error)
            writer.serialized(ensure_gold_views)
            changed = writer.serialized(record_vessel_changes)
            stubs = writer.serialized(ensure_stub_vessels)
            # Stays get their port before they are published.
            stays = writer.serialized(attribute_stays)
            logger.info("Stays linked to port calls: %s", stays)
            published = writer.serialized(publish_events)
            aggregated = writer.serialized(aggregate_weeks)
            try:
                writer.serialized(lambda db: refresh_blocked_aggregates(db, settings.lake_base_uri))
            except (duckdb.Error, OSError):
                logger.exception("Weekly aggregate correction failed; retrying next run")
            logger.info("Gold: %s vessel versions, %s stubs, published %s, aggregates %s",
                        changed, stubs, published, aggregated)
            classified = writer.serialized(classify_pending)
            logger.info("Legs checked against their port areas: %s", classified)
            try:
                lake = settings.lake_base_uri
                rescaled = apply_emission_method(writer.serialized, lake=lake, stop=halt)
                if rescaled:
                    logger.info("Stored legs moved to emission method %s: %s",
                                METHOD_VERSION, rescaled)
                # Legs still waiting for their positions keep the run open: publishing now
                # would mix two method versions.
                method_done = not (rescaled and (rescaled.get("retry")
                                                 or rescaled.get("interrupted")))
            except Exception:
                method_done = False
                logger.exception("Emission method %s not applied; retrying next run",
                                 METHOD_VERSION)
            if method_done:
                try:  # a failed rebuild must not cost the snapshot below
                    analysis = run_analysis(writer.serialized)
                    logger.info("Analysis aggregates rebuilt: %s", analysis["timings_s"])
                except Exception:
                    logger.exception("Analysis aggregates not rebuilt; retrying next run")
            else:
                # Legs under two method versions would be summed as one; the last complete
                # build (if any) stays published.
                logger.warning("Analysis aggregates not rebuilt until method %s is applied",
                               METHOD_VERSION)
            if halt is not None and halt.is_set():
                raise _Halted
            today = datetime.now(UTC).date()
            # A Gold snapshot waits for a complete method run, also when Silver rows near the
            # retention cap: it would record legs under two method versions. The Gold tables
            # stay in the database (they are never pruned), the 90-day Silver cap still holds,
            # and the first run after the method completes writes the snapshot.
            if not method_done:
                logger.warning("Gold snapshot deferred until method %s is applied",
                               METHOD_VERSION)
            elif writer.serialized(lambda db: snapshot_wanted(db, today, settings)):
                counts = writer.serialized(
                    lambda db: build_snapshot(db, settings.lake_base_uri, today)
                )
                logger.info("Gold snapshot %s written: %s", today, counts)
        except _Halted:
            logger.info("Silver/Gold run stopped for shutdown; it resumes next time")
        except Exception:
            logger.exception("Silver/Gold run failed")
        # The 90-day cap holds even when the run above failed.
        make_silver_prune_job(writer, settings)()

    return silver_gold_job


class _Halted(Exception):
    """Shutdown asked the job to stop."""


def snapshot_wanted(db: duckdb.DuckDBPyConnection, today: date, settings: Settings) -> bool:
    """A snapshot is due, or Silver rows that the prune may delete before the next job are not
    in one yet."""
    if snapshot_due(db, today, settings.gold_snapshot_interval_days):
        return True
    ahead = timedelta(minutes=settings.silver_gold_interval_min) + prune_margin(settings)
    if not silver_needs_snapshot(db, settings.silver_retention_days, margin=ahead):
        return False
    # One snapshot per date: if today's exists already, the prune deletes and warns.
    return not db.execute(
        "SELECT 1 FROM gold_snapshot WHERE snapshot_date = ?", [today]
    ).fetchone()


# The Silver prune runs on its own every this many minutes, never waiting for the Silver/Gold job
# (an emission method run can take most of an hour).
PRUNE_INTERVAL_MIN = 15


def prune_margin(settings: Settings) -> timedelta:
    """Prune this much early so that no row outlives 90 days: the next prune is one interval away,
    and it may wait up to as long again for the writer (a method run on the production copy held
    it for at most 3.7 s at a time)."""
    return timedelta(minutes=2 * PRUNE_INTERVAL_MIN)


def make_silver_prune_job(writer: BatchWriter, settings: Settings):
    """Delete Silver positions past the retention cap, every ``PRUNE_INTERVAL_MIN`` on its own.

    It does not take ``HEAVY_JOBS``: that lock keeps the Silver/Gold job and the lake compaction
    apart for the whole of a job, which can take most of an hour during an emission method run,
    and the 90-day delete may not wait that long. The prune is one DELETE under the writer lock."""

    def silver_prune_job() -> None:
        try:
            pruned = writer.serialized(lambda db: prune_silver(
                db, settings.silver_retention_days, margin=prune_margin(settings)
            ))
            logger.info("Silver rows pruned: %s", pruned)
        except Exception:
            logger.exception("Silver retention prune failed")

    return silver_prune_job
