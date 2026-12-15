"""Gold: versioned vessel dimension, immutable event facts, dated snapshots and the optional job.

Gold facts hold no MMSI or IMO. They point at a ``vessel_key``, a version row of ``vessel_history``
(`dim_vessel` view), and their ids are one-way hashes of the source ids, which contain the MMSI. A
removal can therefore keep the index: the identifying columns of the dimension are emptied and every
key, timing and port stays. Only closed events enter the facts, and a published row never changes
except through a removal. Each week the dimensions and facts are written as a dated, immutable
Parquet snapshot (``gold/snapshot=YYYY-MM-DD/``), which is also the Gold backup.
"""

import logging
from datetime import UTC, date, datetime, timedelta

import duckdb

from app.config import Settings
from app.db.drift_pipeline import DriftPipeline, ensure_schema
from app.db.lake_flusher import _copy
from app.db.writer import BatchWriter, prune_silver, table_exists
from app.ingestion.source_licenses import AIS_SOURCE_REGISTRY

logger = logging.getLogger(__name__)

DIMENSIONS = ("dim_vessel", "dim_port", "dim_source")
FACTS = ("fact_port_call", "fact_stay", "fact_voyage")
NOT_BLOCKED = "mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)"
LONG_AGO = "TIMESTAMP '1900-01-01'"
EVENT_SOURCES = "('LOCAL_GEOFENCE', 'DIGITRAFFIC')"

SCHEMA_SQL = """
CREATE SEQUENCE IF NOT EXISTS vessel_key_seq START 1;

-- Append-only: a new row only when the name, flag, call sign, category or MMSI of a vessel changes.
-- identity_key is 'imo:N' when the IMO is known, else 'mmsi:N'. A removal empties the identity
-- columns and sets redaction_id; the row, its key and its time stay.
CREATE TABLE IF NOT EXISTS vessel_history (
    vessel_key        BIGINT PRIMARY KEY DEFAULT nextval('vessel_key_seq'),
    identity_key      VARCHAR NOT NULL,
    imo               BIGINT,
    mmsi              BIGINT,
    name              VARCHAR,
    callsign          VARCHAR,
    flag_iso2         VARCHAR,
    vessel_category   VARCHAR,
    glec_vessel_class VARCHAR,
    observed_at       TIMESTAMP NOT NULL,
    redaction_id      VARCHAR
);

CREATE TABLE IF NOT EXISTS fact_port_call (
    call_id          VARCHAR PRIMARY KEY,
    vessel_key       BIGINT,
    port_id          VARCHAR NOT NULL,
    arrival_ts       TIMESTAMP NOT NULL,
    departure_ts     TIMESTAMP NOT NULL,
    dwell_hours      DOUBLE,
    detection_source VARCHAR,
    confidence       DOUBLE,
    backfill_source  VARCHAR,
    published_at     TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_stay (
    stay_id      VARCHAR PRIMARY KEY,
    vessel_key   BIGINT,
    port_id      VARCHAR,
    entered_at   TIMESTAMP NOT NULL,
    departed_at  TIMESTAMP NOT NULL,
    duration_s   DOUBLE,
    stay_type    VARCHAR,
    published_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_voyage (
    voyage_id                  VARCHAR PRIMARY KEY,
    vessel_key                 BIGINT,
    origin_port_id             VARCHAR NOT NULL,
    dest_port_id               VARCHAR NOT NULL,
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

-- Append-only register of removal requests; see app/db/removal.py.
CREATE TABLE IF NOT EXISTS removal_requests (
    request_id             VARCHAR PRIMARY KEY,
    mmsi                   BIGINT,
    imo                    BIGINT,
    received_at            TIMESTAMP NOT NULL,
    decided_at             TIMESTAMP,
    decision               VARCHAR NOT NULL,
    justification_category VARCHAR NOT NULL,
    verification_method    VARCHAR,
    justification_text     VARCHAR,
    requester_contact      VARCHAR,
    redaction_run          VARCHAR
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
    SELECT *, CASE WHEN redaction_id IS NOT NULL THEN 'redacted:' || redaction_id
                   WHEN canon_imo IS NOT NULL THEN 'imo:' || canon_imo
                   WHEN mmsi IS NOT NULL THEN 'mmsi:' || mmsi
                   ELSE 'key:' || vessel_key END AS chain
    FROM h
)
SELECT vessel_key, imo, mmsi, name, callsign, flag_iso2, vessel_category, glec_vessel_class,
       CASE WHEN row_number() OVER w = 1 THEN {LONG_AGO} ELSE observed_at END AS valid_from,
       lead(observed_at) OVER w AS valid_to,
       lead(observed_at) OVER w IS NULL AS is_current,
       redaction_id
FROM k WINDOW w AS (PARTITION BY chain ORDER BY observed_at, vessel_key);

CREATE OR REPLACE VIEW dim_port AS
SELECT port_id, unlocode, wpi_number, name, country_code, latitude, longitude, harbor_size,
       harbor_type, geofence_radius_m
FROM ports;

CREATE OR REPLACE VIEW dim_source AS
SELECT * FROM (VALUES {_source_rows()}) AS t(source, commercial_safe);
"""


def _drop_old_fact_views(db: duckdb.DuckDBPyConnection) -> None:
    """The first Gold iteration defined the facts as views; they are tables now."""
    for name in FACTS:
        kind = db.execute(
            "SELECT table_type FROM information_schema.tables WHERE table_name = ?", [name]
        ).fetchone()
        if kind and kind[0] == "VIEW":
            db.execute(f"DROP VIEW {name}")


def ensure_gold_schema(db: duckdb.DuckDBPyConnection) -> None:
    """Tables only; also what the removal CLI needs (``removal_requests``)."""
    _drop_old_fact_views(db)
    db.execute(SCHEMA_SQL)


def ensure_gold_views(db: duckdb.DuckDBPyConnection) -> None:
    ensure_schema(db)  # Silver tables and the Gold stays table
    ensure_gold_schema(db)
    db.execute(views_sql())


# --- 1. vessel history ------------------------------------------------------------------------

RECORD_CHANGES = """
INSERT INTO vessel_history (identity_key, imo, mmsi, name, callsign, flag_iso2, vessel_category,
                            glec_vessel_class, observed_at)
WITH cur AS (
    SELECT coalesce('imo:' || imo, 'mmsi:' || mmsi) AS identity_key, imo, mmsi, name, callsign,
           flag_iso2, vessel_category, glec_vessel_class
    FROM vessels
    WHERE mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
), last AS (
    SELECT * FROM vessel_history WHERE redaction_id IS NULL
    QUALIFY row_number() OVER (PARTITION BY identity_key ORDER BY observed_at DESC, vessel_key DESC)
            = 1
)
SELECT c.identity_key, c.imo, c.mmsi, c.name, c.callsign, c.flag_iso2, c.vessel_category,
       c.glec_vessel_class, ?
FROM cur c LEFT JOIN last l USING (identity_key)
WHERE l.identity_key IS NULL
   OR (l.mmsi, l.name, l.callsign, l.flag_iso2, l.vessel_category)
      IS DISTINCT FROM (c.mmsi, c.name, c.callsign, c.flag_iso2, c.vessel_category)
"""


def record_vessel_changes(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> int:
    """Append a version row for every new vessel and every change of a tracked attribute."""
    before = db.execute("SELECT count(*) FROM vessel_history").fetchone()[0]
    db.execute(RECORD_CHANGES, [now or datetime.now(UTC).replace(tzinfo=None)])
    return db.execute("SELECT count(*) FROM vessel_history").fetchone()[0] - before


# --- 2. facts (closed events only, never rewritten) ------------------------------------------

VESSEL_AT = """
LEFT JOIN dim_vessel d ON d.mmsi = e.mmsi
    AND {when} >= d.valid_from AND (d.valid_to IS NULL OR {when} < d.valid_to)
"""

PUBLISH = {
    "fact_port_call": """
        INSERT INTO fact_port_call
        SELECT substr(sha256(e.call_id), 1, 16), d.vessel_key, e.port_id, e.arrival_ts,
               e.departure_ts, e.dwell_hours, e.detection_source, e.confidence,
               p.source, ?
        FROM port_calls e
        LEFT JOIN port_call_provenance p USING (call_id)
        {vessel_at}
        WHERE e.departure_ts IS NOT NULL AND e.detection_source IN {sources}
          AND e.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist) {only}
          AND substr(sha256(e.call_id), 1, 16) NOT IN (SELECT call_id FROM fact_port_call)
    """,
    "fact_stay": """
        INSERT INTO fact_stay
        SELECT substr(sha256(e.mmsi::VARCHAR || '|' || e.entered_at::VARCHAR), 1, 16),
               d.vessel_key, e.port_id, e.entered_at, e.departed_at, e.duration_s, e.stay_type, ?
        FROM gold_stationary_stays e
        {vessel_at}
        WHERE NOT e.is_open AND e.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist) {only}
          AND substr(sha256(e.mmsi::VARCHAR || '|' || e.entered_at::VARCHAR), 1, 16)
              NOT IN (SELECT stay_id FROM fact_stay)
    """,
    "fact_voyage": """
        INSERT INTO fact_voyage
        SELECT substr(sha256(e.voyage_id), 1, 16), d.vessel_key, e.origin_port_id, e.dest_port_id,
               e.departure_ts, e.arrival_ts, e.actual_sailed_km, e.actual_sailed_nm,
               e.avg_sog_knots, e.ais_coverage_pct, e.estimated_voyage_ttw_t_co2,
               e.ttw_kg_co2_per_nm, e.intensity_source, e.mrv_reporting_year,
               coalesce(e.boundary, 'TTW'), coalesce(e.commercial_safe, FALSE), ?
        FROM voyages e
        {vessel_at}
        WHERE e.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist) {only}
          AND substr(sha256(e.voyage_id), 1, 16) NOT IN (SELECT voyage_id FROM fact_voyage)
    """,
}
EVENT_TIME = {"fact_port_call": "e.arrival_ts", "fact_stay": "e.entered_at",
              "fact_voyage": "e.departure_ts"}


def publish_events(
    db: duckdb.DuckDBPyConnection, now: datetime | None = None, *, mmsi: int | None = None
) -> dict[str, int]:
    """Add closed events that are not yet in Gold. ``mmsi`` limits it to one vessel."""
    published_at = now or datetime.now(UTC).replace(tzinfo=None)
    only = "AND e.mmsi = ?" if mmsi is not None else ""
    added = {}
    for fact, statement in PUBLISH.items():
        if fact == "fact_stay" and not table_exists(db, "gold_stationary_stays"):
            continue
        sql = statement.format(
            vessel_at=VESSEL_AT.format(when=EVENT_TIME[fact]), sources=EVENT_SOURCES, only=only
        )
        before = db.execute(f"SELECT count(*) FROM {fact}").fetchone()[0]
        db.execute(sql, [published_at] + ([mmsi] if mmsi is not None else []))
        added[fact] = db.execute(f"SELECT count(*) FROM {fact}").fetchone()[0] - before
    return added


# --- 3. dated snapshots ----------------------------------------------------------------------


def snapshot_due(db: duckdb.DuckDBPyConnection, today: date, interval_days: int) -> bool:
    last = db.execute("SELECT max(snapshot_date) FROM gold_snapshot").fetchone()[0]
    return last is None or today >= last + timedelta(days=interval_days)


def snapshot_uri(base: str, snapshot_date: date, name: str) -> str:
    return f"{base}/gold/snapshot={snapshot_date:%Y-%m-%d}/{name}.parquet"


def build_snapshot(
    db: duckdb.DuckDBPyConnection, base: str, snapshot_date: date, now: datetime | None = None
) -> dict[str, int]:
    """Write every dimension and fact once under a new date. An existing date is never touched."""
    if db.execute(
        "SELECT 1 FROM gold_snapshot WHERE snapshot_date = ?", [snapshot_date]
    ).fetchone():
        raise ValueError(f"Snapshot {snapshot_date} already exists; a correction needs a new date")
    built_at = now or datetime.now(UTC).replace(tzinfo=None)
    through = (
        db.execute("SELECT max(as_of) FROM silver_checkpoints").fetchone()[0]
        if table_exists(db, "silver_checkpoints") else None
    )
    counts = {}
    for name in (*DIMENSIONS, *FACTS):
        order = {"dim_vessel": "vessel_key", "dim_port": "port_id", "dim_source": "source"}.get(
            name, "1"
        )
        uri = snapshot_uri(base, snapshot_date, name)
        counts[name] = _copy(db, uri, f"SELECT * FROM {name} ORDER BY {order}", [])
    db.execute(
        "INSERT INTO gold_snapshot (snapshot_date, built_at, data_through, row_counts) "
        "VALUES (?, ?, ?, ?)",
        [snapshot_date, built_at, through or built_at, repr(counts)],
    )
    return counts


def redact_snapshots(
    db: duckdb.DuckDBPyConnection, base: str, vessel_keys: list[int], mode: str, redaction_id: str
) -> int:
    """Rewrite the stored snapshot files. ``tombstone`` empties identity columns of the dimension;
    ``delete`` also removes the vessel's dimension and fact rows. Returns files rewritten."""
    if not vessel_keys:
        return 0
    rewritten = 0
    days = [row[0] for row in db.execute("SELECT snapshot_date FROM gold_snapshot").fetchall()]
    for day in days:
        for name in ("dim_vessel", *FACTS):
            uri = snapshot_uri(base, day, name)
            if mode == "tombstone" and name != "dim_vessel":
                continue  # facts carry no identity; the keys stay
            if mode == "tombstone":
                hit = "vessel_key IN (SELECT unnest($keys))"
                emptied = ", ".join(
                    f"CASE WHEN {hit} THEN NULL ELSE {column} END AS {column}"
                    for column in ("imo", "mmsi", "name", "callsign")
                )
                query = (
                    f"SELECT * REPLACE ({emptied}, "
                    f"CASE WHEN {hit} THEN $rid ELSE redaction_id END AS redaction_id) "
                    "FROM read_parquet($uri)"
                )
            else:
                query = (
                    "SELECT * FROM read_parquet($uri) "
                    "WHERE vessel_key IS NULL OR vessel_key NOT IN (SELECT unnest($keys))"
                )
            try:
                parameters = {"uri": uri, "keys": vessel_keys}
                if mode == "tombstone":
                    parameters["rid"] = redaction_id
                db.execute(f"CREATE OR REPLACE TEMP TABLE redact_rows AS {query}", parameters)
                _copy(db, uri, "SELECT * FROM redact_rows", [])
                rewritten += 1
            except (duckdb.IOException, OSError):
                logger.warning("Gold snapshot file missing, nothing to redact: %s", name)
            finally:
                db.execute("DROP TABLE IF EXISTS redact_rows")
    return rewritten


# --- the periodic job ---------------------------------------------------------------------------


def make_silver_gold_job(writer: BatchWriter, settings: Settings):
    """Clean new Bronze, record vessel changes, publish closed events, snapshot when due, prune."""

    def silver_gold_job() -> None:
        try:
            try:
                stats = DriftPipeline(writer).run()
                logger.info("Silver/Gold cleaning: %s", stats)
            except ValueError as error:  # nothing to process yet
                logger.info("Silver/Gold cleaning skipped: %s", error)
            writer.serialized(ensure_gold_views)
            changed = writer.serialized(record_vessel_changes)
            published = writer.serialized(publish_events)
            logger.info("Gold: %s vessel versions, published %s", changed, published)
            today = datetime.now(UTC).date()
            if writer.serialized(
                lambda db: snapshot_due(db, today, settings.gold_snapshot_interval_days)
            ):
                counts = writer.serialized(
                    lambda db: build_snapshot(db, settings.lake_base_uri, today)
                )
                logger.info("Gold snapshot %s written: %s", today, counts)
            pruned = writer.serialized(lambda db: prune_silver(db, settings.silver_retention_days))
            logger.info("Silver rows pruned: %s", pruned)
        except Exception:
            logger.exception("Silver/Gold run failed")

    return silver_gold_job
