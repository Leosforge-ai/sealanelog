"""Gold: versioned vessel dimension, immutable event facts, dated snapshots and the optional job.

Every dimension and fact has one surrogate key of the same kind: the first 16 hex characters of a
SHA-256 (``vessel_key``, ``port_key``, ``source_key``, ``port_call_key``, ``stay_key``,
``voyage_key``). Hashes do not shift when rows are deleted and say nothing about the vessel.

Facts hold no MMSI or IMO. They point at a ``vessel_key``, a version row of ``vessel_history``
(``dim_vessel``), and a removal can therefore keep the index: the identity columns of the dimension
are emptied (type, size and flag stay) and every key, timing and port stays. Only closed events
enter the facts, and a published row never changes except through a removal. Each week the
dimensions and facts are written as a dated, immutable Parquet snapshot
(``gold/snapshot=YYYY-MM-DD/``), which is also the Gold backup.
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
FACT_KEY = {"fact_port_call": "port_call_key", "fact_stay": "stay_key",
            "fact_voyage": "voyage_key"}
FACT_TIME = {"fact_port_call": "arrival_ts", "fact_stay": "entered_at",
             "fact_voyage": "departure_ts"}
DIMENSION_ORDER = {"dim_vessel": "vessel_key", "dim_port": "port_key", "dim_source": "source_key"}
EVENT_SOURCES = "('LOCAL_GEOFENCE', 'DIGITRAFFIC')"
VESSEL_MATCHES = ("exact", "earliest_known", "stub")


def hkey(expression: str) -> str:
    """The surrogate key of a natural key expression."""
    return f"substr(sha256({expression}), 1, 16)"


SCHEMA_SQL = """
-- Append-only: a new row only when the name, flag, call sign, category or MMSI of a vessel
-- changes. identity_key is 'imo:N' when the IMO is known, else 'mmsi:N'. The size columns are
-- refreshed in place on the latest version (they are corrections, not new versions). A stub is a
-- version with an MMSI only, made for an event whose vessel we know nothing else about. A removal
-- empties imo, mmsi, name and call sign and sets redaction_id; the row, its key and its type,
-- size and flag stay.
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
    observed_at       TIMESTAMP NOT NULL,
    redaction_id      VARCHAR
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
-- the request covers: since empty = from the beginning, until empty = ongoing.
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

-- When the weekly static-data backfill last tried an MMSI, so it does not ask again too soon.
CREATE TABLE IF NOT EXISTS enrichment_attempts (
    mmsi         BIGINT NOT NULL,
    source       VARCHAR NOT NULL,
    attempted_at TIMESTAMP NOT NULL,
    outcome      VARCHAR NOT NULL,
    PRIMARY KEY (mmsi, source)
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
       length_m, beam_m, gross_tonnage, draught_m, is_stub,
       observed_at AS valid_from,
       lead(observed_at) OVER w AS valid_to,
       lead(observed_at) OVER w IS NULL AS is_current,
       redaction_id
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


def ensure_gold_schema(db: duckdb.DuckDBPyConnection) -> None:
    """Tables only; also what the removal CLI needs (``removal_requests``)."""
    _drop_old_fact_views(db)
    db.execute(SCHEMA_SQL)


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
    FROM vessels
    WHERE mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
), last AS (
    SELECT * FROM vessel_history WHERE redaction_id IS NULL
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
WHERE h.mmsi = v.mmsi AND h.redaction_id IS NULL
  AND NOT EXISTS (
      SELECT 1 FROM vessel_history n
      WHERE n.identity_key = h.identity_key AND n.redaction_id IS NULL
        AND (n.observed_at, n.vessel_key) > (h.observed_at, h.vessel_key))
  AND (h.length_m, h.beam_m, h.gross_tonnage, h.draught_m)
      IS DISTINCT FROM (coalesce(v.length_m, h.length_m), coalesce(v.beam_m, h.beam_m),
                        coalesce(v.gross_tonnage, h.gross_tonnage),
                        coalesce(v.draught_m, h.draught_m))
"""


def record_vessel_changes(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> int:
    """Append a version row for every new vessel and every change of a tracked attribute.

    A vessel's first version starts when we first saw it (``vessels.first_seen_at``), later
    versions when the change was detected.
    """
    before = db.execute("SELECT count(*) FROM vessel_history").fetchone()[0]
    db.execute(RECORD_CHANGES, {"now": now or datetime.now(UTC).replace(tzinfo=None)})
    added = db.execute("SELECT count(*) FROM vessel_history").fetchone()[0] - before
    db.execute(REFRESH_SIZES)
    return added


def _event_times() -> str:
    parts = [
        f"SELECT mmsi, arrival_ts AS ts FROM port_calls "
        f"WHERE departure_ts IS NOT NULL AND detection_source IN {EVENT_SOURCES}",
        "SELECT mmsi, departure_ts AS ts FROM voyages",
    ]
    return " UNION ALL ".join(parts)


def ensure_stub_vessels(db: duckdb.DuckDBPyConnection) -> int:
    """A stub version for every event vessel that has no version yet (MMSI only, name empty).

    It starts at the vessel's earliest event, so no Gold event is ever without a vessel key.
    """
    events = _event_times()
    if table_exists(db, "gold_stationary_stays"):
        events += " UNION ALL SELECT mmsi, entered_at FROM gold_stationary_stays WHERE NOT is_open"
    before = db.execute("SELECT count(*) FROM vessel_history").fetchone()[0]
    db.execute(f"""
        INSERT INTO vessel_history (vessel_key, identity_key, mmsi, is_stub, observed_at)
        SELECT {hkey("'mmsi:' || mmsi || '|' || observed_at::VARCHAR || '|stub'")},
               'mmsi:' || mmsi, mmsi, TRUE, observed_at
        FROM (SELECT mmsi, min(ts) AS observed_at FROM ({events}) e
              WHERE mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
                AND mmsi NOT IN (SELECT mmsi FROM vessel_history WHERE mmsi IS NOT NULL)
              GROUP BY mmsi)
    """)
    return db.execute("SELECT count(*) FROM vessel_history").fetchone()[0] - before


# --- 2. facts (closed events only, never rewritten) ------------------------------------------

FACT_SOURCES = {
    "fact_port_call": (
        "port_calls e LEFT JOIN port_call_provenance p USING (call_id)",
        "e.departure_ts IS NOT NULL AND e.detection_source IN " + EVENT_SOURCES,
        hkey("e.call_id"), "e.arrival_ts",
        f"""{hkey('e.port_id')}, {hkey('p.source')} , e.arrival_ts, e.departure_ts, e.dwell_hours,
            e.detection_source, e.confidence""",
    ),
    "fact_stay": (
        "gold_stationary_stays e",
        "NOT e.is_open",
        hkey("e.mmsi::VARCHAR || '|' || e.entered_at::VARCHAR"), "e.entered_at",
        f"{hkey('e.port_id')}, e.entered_at, e.departed_at, e.duration_s, e.stay_type",
    ),
    "fact_voyage": (
        "voyages e",
        "TRUE",
        hkey("e.voyage_id"), "e.departure_ts",
        f"""{hkey('e.origin_port_id')}, {hkey('e.dest_port_id')}, e.departure_ts, e.arrival_ts,
            e.actual_sailed_km, e.actual_sailed_nm, e.avg_sog_knots, e.ais_coverage_pct,
            e.estimated_voyage_ttw_t_co2, e.ttw_kg_co2_per_nm, e.intensity_source,
            e.mrv_reporting_year, coalesce(e.boundary, 'TTW'),
            coalesce(e.commercial_safe, FALSE)""",
    ),
}
# A NULL port gives a NULL key: sha256(NULL) is NULL, which fact_stay allows.


def _publish_sql(fact: str, only: str) -> str:
    source, where, key, when, values = FACT_SOURCES[fact]
    return f"""
    INSERT INTO {fact}
    WITH ev AS (
        SELECT e.mmsi, {key} AS fact_key, {when} AS t FROM {source}
        WHERE {where} AND e.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist) {only}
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
    version yet is skipped until it has one, never published with an empty key.
    """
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
        order = DIMENSION_ORDER.get(name) or FACT_KEY[name]
        uri = snapshot_uri(base, snapshot_date, name)
        counts[name] = _copy(db, uri, f"SELECT * FROM {name} ORDER BY {order}", [])
    db.execute(
        "INSERT INTO gold_snapshot (snapshot_date, built_at, data_through, row_counts) "
        "VALUES (?, ?, ?, ?)",
        [snapshot_date, built_at, through or built_at, repr(counts)],
    )
    return counts


def redact_snapshots(
    db: duckdb.DuckDBPyConnection, base: str, *, tombstone_keys: list[str],
    delete_keys: list[str], fact_keys: list[str], rid: str,
    since: datetime | None = None, until: datetime | None = None,
) -> int:
    """Rewrite the stored snapshot files of a removal. Returns the files rewritten.

    ``tombstone_keys`` empty imo, mmsi, name and call sign in the dimension (type, size and flag
    stay), ``delete_keys`` remove dimension rows, and the facts of ``fact_keys`` whose event time
    lies in the period are removed (only when ``delete_keys`` or a delete request asks for it).
    """
    if not (tombstone_keys or delete_keys or fact_keys):
        return 0
    rewritten = 0
    days = [row[0] for row in db.execute("SELECT snapshot_date FROM gold_snapshot").fetchall()]
    emptied = ", ".join(
        f"CASE WHEN vessel_key IN (SELECT unnest($tomb)) THEN NULL ELSE {column} END AS {column}"
        for column in ("imo", "mmsi", "name", "callsign")
    )
    for day in days:
        for name in ("dim_vessel", *FACTS):
            uri = snapshot_uri(base, day, name)
            if name == "dim_vessel":
                if not (tombstone_keys or delete_keys):
                    continue
                query = (
                    f"SELECT * REPLACE ({emptied}, CASE WHEN vessel_key IN "
                    "(SELECT unnest($tomb)) THEN $rid ELSE redaction_id END AS redaction_id) "
                    "FROM read_parquet($uri) WHERE vessel_key NOT IN (SELECT unnest($gone))"
                )
            elif fact_keys:
                query = (
                    f"SELECT * FROM read_parquet($uri) WHERE NOT (vessel_key IN "
                    f"(SELECT unnest($fact)) AND ($since IS NULL OR {FACT_TIME[name]} >= $since) "
                    f"AND ($until IS NULL OR {FACT_TIME[name]} < $until))"
                )
            else:
                continue
            parameters = {"uri": uri, "tomb": tombstone_keys, "gone": delete_keys,
                          "fact": fact_keys, "rid": rid, "since": since, "until": until}
            used = {key: value for key, value in parameters.items() if f"${key}" in query}
            try:
                db.execute(
                    f"CREATE OR REPLACE TEMP TABLE redact_rows AS {query}",
                    used,
                )
                _copy(db, uri, "SELECT * FROM redact_rows", [])
                rewritten += 1
            except (duckdb.IOException, OSError):
                logger.warning("Gold snapshot file missing, nothing to redact: %s", name)
            finally:
                db.execute("DROP TABLE IF EXISTS redact_rows")
    return rewritten


# --- the periodic job ---------------------------------------------------------------------------


def make_silver_gold_job(writer: BatchWriter, settings: Settings):
    """Clean new Bronze, record vessel changes and stubs, publish events, snapshot, prune Silver."""

    def silver_gold_job() -> None:
        try:
            try:
                stats = DriftPipeline(writer).run()
                logger.info("Silver/Gold cleaning: %s", stats)
            except ValueError as error:  # nothing to process yet
                logger.info("Silver/Gold cleaning skipped: %s", error)
            writer.serialized(ensure_gold_views)
            changed = writer.serialized(record_vessel_changes)
            stubs = writer.serialized(ensure_stub_vessels)
            published = writer.serialized(publish_events)
            logger.info("Gold: %s vessel versions, %s stubs, published %s", changed, stubs,
                        published)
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
