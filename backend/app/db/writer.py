import asyncio
import json
import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from threading import RLock

import duckdb

from app.config import Settings
from app.db import suppression
from app.db.connection import connect, migrate
from app.engines.recognition import infer_glec_vessel_class
from app.engines.voyages import LegEmissions, assemble_leg
from app.ingestion.source_licenses import COMMERCIAL_SAFE_SOURCES
from app.schemas import (
    AISPosition,
    Port,
    PortCall,
    VesselAnomaly,
    VesselEmissionsMRV,
    VesselLatestState,
    VesselStatic,
    Voyage,
    as_utc,
)

logger = logging.getLogger(__name__)
POSITION_COLUMNS = (
    "mmsi",
    "ts",
    "latitude",
    "longitude",
    "sog_knots",
    "cog_deg",
    "heading_deg",
    "nav_status",
    "destination",
    "eta_raw",
    "source",
)
STATIC_COLUMNS = (
    "mmsi",
    "imo",
    "name",
    "callsign",
    "flag_iso2",
    "ais_ship_type",
    "vessel_category",
    "glec_vessel_class",
    "length_m",
    "beam_m",
    "draught_m",
    "gross_tonnage",
    "owner_name",
    "sanctioned",
    "sanction_datasets",
    "data_sources",
    "first_seen_at",
    "last_updated_at",
)
LATEST_COLUMNS = tuple(column for column in POSITION_COLUMNS if column != "eta_raw") + (
    "current_port_id",
    "port_state",
    "live_ttw_kg_co2_hr",
    "live_ttw_kg_co2_nm",
    "emissions_basis",
)
PORT_COLUMNS = tuple(name for name in Port.model_fields if name != "updated_at")
CALL_COLUMNS = tuple(PortCall.model_fields)
ANOMALY_COLUMNS = tuple(VesselAnomaly.model_fields)
BATCH_COLUMNS = {
    "positions": POSITION_COLUMNS,
    "latest": LATEST_COLUMNS,
    "vessels": STATIC_COLUMNS,
    "calls": CALL_COLUMNS,
    "arrivals": CALL_COLUMNS,
    "anomalies": ANOMALY_COLUMNS,
}
MRV_COLUMNS = tuple(name for name in VesselEmissionsMRV.model_fields if name != "ingested_at")
VOYAGE_COLUMNS = tuple(name for name in Voyage.model_fields if name != "created_at")


def _records(models, columns: tuple[str, ...]) -> list[dict]:
    return [
        {
            key: as_utc(value).replace(tzinfo=None) if isinstance(value, datetime) else value
            for key, value in model.model_dump(include=set(columns)).items()
        }
        for model in models
    ]


def _insert_sql(table: str, columns: tuple[str, ...]) -> str:
    fields = ", ".join(columns)
    values = ", ".join(f"row_data.{column}" for column in columns)
    return f"INSERT INTO {table} ({fields}) SELECT {values} FROM (SELECT unnest(?) AS row_data)"


def _write(
    db: duckdb.DuckDBPyConnection, batch: dict[str, list], lake: str | None,
) -> None:
    db.begin()
    try:
        if positions := batch["positions"]:
            db.execute(
                _insert_sql("ais_positions", POSITION_COLUMNS)
                + """ WHERE NOT EXISTS (
                    SELECT 1 FROM ais_positions AS existing
                    WHERE existing.mmsi = row_data.mmsi
                      AND existing.ts = row_data.ts
                      AND existing.source = row_data.source
                )""",
                [positions],
            )
            unsafe = [row for row in positions if row["source"] not in COMMERCIAL_SAFE_SOURCES]
            if unsafe:
                changed = db.execute(
                    """
                    UPDATE voyages AS v SET commercial_safe = false
                    FROM (SELECT unnest(?) AS fix)
                    WHERE v.commercial_safe IS TRUE AND v.mmsi = fix.mmsi
                      AND fix.ts BETWEEN v.departure_ts AND v.arrival_ts
                    RETURNING v.voyage_id
                    """,
                    [unsafe],
                ).fetchone()
                if changed:
                    db.execute("DELETE FROM lake_watermarks WHERE dataset = 'voyages'")
        if latest := batch["latest"]:
            updates = ", ".join(
                f"{column} = EXCLUDED.{column}" for column in LATEST_COLUMNS if column != "mmsi"
            )
            db.execute(
                _insert_sql("vessel_latest_state", LATEST_COLUMNS)
                + f" ON CONFLICT (mmsi) DO UPDATE SET {updates}"
                + " WHERE EXCLUDED.ts >= vessel_latest_state.ts",
                [latest],
            )
        if vessels := batch["vessels"]:
            updates = ", ".join(
                f"{column} = COALESCE(EXCLUDED.{column}, vessels.{column})"
                for column in STATIC_COLUMNS
                if column not in {"mmsi", "data_sources", "first_seen_at", "sanctioned"}
            )
            db.execute(
                _insert_sql("vessels", STATIC_COLUMNS)
                + f" ON CONFLICT (mmsi) DO UPDATE SET {updates}, "
                "sanctioned = COALESCE(vessels.sanctioned, false) OR EXCLUDED.sanctioned, "
                "first_seen_at = LEAST(vessels.first_seen_at, EXCLUDED.first_seen_at), "
                "data_sources = COALESCE(EXCLUDED.data_sources, vessels.data_sources) "
                "WHERE vessels.last_updated_at IS NULL "
                "OR EXCLUDED.last_updated_at >= vessels.last_updated_at",
                [vessels],
            )
        if calls := batch["calls"]:
            db.execute(
                _insert_sql("port_calls", CALL_COLUMNS)
                + """ ON CONFLICT (call_id) DO UPDATE SET
                    imo = COALESCE(port_calls.imo, EXCLUDED.imo),
                    departure_ts = COALESCE(port_calls.departure_ts, EXCLUDED.departure_ts),
                    dwell_hours = COALESCE(port_calls.dwell_hours, EXCLUDED.dwell_hours)""",
                [calls],
            )
            fill_call_parents(db, [call["call_id"] for call in calls])
        if anomalies := batch["anomalies"]:
            db.execute(
                _insert_sql("vessel_anomalies", ANOMALY_COLUMNS) + " ON CONFLICT DO NOTHING",
                [anomalies],
            )
        voyages, phases, repairs = [], [], {}
        for arrival in batch["arrivals"]:
            assembled = assemble_leg(db, PortCall.model_validate(arrival), lake)
            if assembled:
                voyages.append(assembled[0])
                repairs[assembled[0].voyage_id] = assembled[1]
                phases.append(phase_row(assembled[0].voyage_id, assembled[1], "assembled"))
        if voyages:
            inserted = {row[0] for row in db.execute(
                _insert_sql("voyages", VOYAGE_COLUMNS) + " ON CONFLICT DO NOTHING"
                " RETURNING voyage_id",
                [_records(voyages, VOYAGE_COLUMNS)],
            ).fetchall()}  # fmt: skip
            # A leg already stored keeps its CO2 and its method version: marking it with the
            # current version would exempt an older value from the method change.
            phases = [row for row in phases if row["voyage_id"] in inserted]
            for key in inserted:
                store_repair(db, key, repairs[key], repairs[key].nm)
            if phases:
                db.execute(
                    "INSERT INTO voyage_emissions BY NAME SELECT unnest(?, recursive := true)"
                    " ON CONFLICT DO NOTHING",
                    [phases],
                )
        db.commit()
    except Exception:
        db.rollback()
        raise


def phase_row(
    voyage_id: str, emissions: LegEmissions, basis: str, *, scale: float = 1.0,
    previous_t_co2: float | None = None,
) -> dict:
    """A ``voyage_emissions`` row; ``scale`` rescales the phase kg to a stored total."""
    kg, hours = emissions.phase_kg, emissions.phase_h
    return {
        "voyage_id": voyage_id, "method_version": emissions.method_version, "basis": basis,
        "sea_kg": kg.get("UNDERWAY", 0.0) * scale,
        "manoeuvring_kg": kg.get("MANEUVERING", 0.0) * scale,
        "anchored_kg": kg.get("ANCHORED", 0.0) * scale,
        "berthed_kg": kg.get("BERTHED", 0.0) * scale,
        "anchored_h": hours.get("ANCHORED", 0.0), "berthed_h": hours.get("BERTHED", 0.0),
        "previous_t_co2": previous_t_co2,
        "computed_at": datetime.now(UTC).replace(tzinfo=None),
    }  # fmt: skip


def fill_call_parents(db: duckdb.DuckDBPyConnection, call_ids: list[str] | None = None) -> int:
    """Store the terminal and main port (``port_parents``) of calls that have none yet, all or
    only ``call_ids``, in the caller's transaction. A call at a port without a parent is its own
    parent. See app/ingestion/port_parents.py."""
    only = "AND c.call_id IN (SELECT unnest(?::VARCHAR[]))" if call_ids is not None else ""
    return db.execute(
        f"""INSERT INTO port_call_parents (call_id, port_id, parent_port_id, link)
            SELECT c.call_id, c.port_id, coalesce(p.parent_port_id, c.port_id), p.link
            FROM port_calls c LEFT JOIN port_parents p USING (port_id)
            WHERE NOT EXISTS (SELECT 1 FROM port_call_parents x WHERE x.call_id = c.call_id)
            {only}""",
        [call_ids] if call_ids is not None else None,
    ).fetchone()[0]


PURGE_STATEMENTS = (
    "DELETE FROM port_call_provenance WHERE call_id IN "
    "(SELECT call_id FROM port_calls WHERE mmsi IN (SELECT unnest(?)))",
    "DELETE FROM port_call_parents WHERE call_id IN "
    "(SELECT call_id FROM port_calls WHERE mmsi IN (SELECT unnest(?)))",
    "DELETE FROM port_calls WHERE mmsi IN (SELECT unnest(?))",
    "DELETE FROM voyages WHERE mmsi IN (SELECT unnest(?))",
    "DELETE FROM vessel_anomalies WHERE mmsi IN (SELECT unnest(?))",
    "DELETE FROM vessel_latest_state WHERE mmsi IN (SELECT unnest(?))",
    "DELETE FROM vessels WHERE mmsi IN (SELECT unnest(?))",
    "DELETE FROM ais_positions WHERE mmsi IN (SELECT unnest(?))",
)


# Silver and Gold tables are created by the cleaning job, so they may not exist yet.
SILVER_GOLD_TABLES = ("silver_ais_positions", "silver_stay_state", "gold_stationary_stays")


def table_exists(db: duckdb.DuckDBPyConnection, name: str) -> bool:
    return db.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]
    ).fetchone()[0] > 0


# The privacy notice promises that cleaned positions are kept for at most this many days.
SILVER_MAX_RETENTION_DAYS = 90


def silver_snapshot_through(db: duckdb.DuckDBPyConnection) -> datetime | None:
    """How far the newest recorded Gold snapshot covers Silver; None without a snapshot."""
    if not table_exists(db, "gold_snapshot"):
        return None
    return db.execute("SELECT max(data_through) FROM gold_snapshot").fetchone()[0]


def silver_cutoff(
    retention_days: int, now: datetime | None = None, margin: timedelta = timedelta(0)
) -> datetime:
    """Rows before this go. ``margin`` is the time to the next prune, so none outlives the cap."""
    days = min(retention_days, SILVER_MAX_RETENTION_DAYS)
    return (now or datetime.now(UTC).replace(tzinfo=None)) - timedelta(days=days) + margin


def silver_needs_snapshot(
    db: duckdb.DuckDBPyConnection, retention_days: int, now: datetime | None = None,
    margin: timedelta = timedelta(0),
) -> bool:
    """True when Silver rows past the cutoff are not covered by a recorded Gold snapshot yet."""
    if not table_exists(db, "silver_ais_positions"):
        return False
    through = silver_snapshot_through(db)
    cutoff = silver_cutoff(retention_days, now, margin)
    if through is not None and through >= cutoff:
        return False
    return db.execute(
        "SELECT count(*) > 0 FROM silver_ais_positions WHERE ts < ? AND ts >= ?",
        [cutoff, through or datetime.min],
    ).fetchone()[0]


def prune_silver(
    db: duckdb.DuckDBPyConnection, retention_days: int, now: datetime | None = None,
    margin: timedelta = timedelta(0),
) -> int:
    """Delete Silver positions older than the retention, at most 90 days. A hard cap.

    The job writes a Gold snapshot before this when rows past the cutoff are not covered by one
    (``silver_needs_snapshot``), so the Gold derived from them is on record first. If that did
    not happen the rows are deleted anyway and an aggregate warning is logged: counts and the
    date range only, never a vessel. Gold has no fixed end and is never touched.
    """
    if not table_exists(db, "silver_ais_positions"):
        return 0
    cutoff = silver_cutoff(retention_days, now, margin)
    through = silver_snapshot_through(db)
    db.begin()
    try:
        uncovered, first, last = db.execute(
            "SELECT count(*), min(ts), max(ts) FROM silver_ais_positions WHERE ts < ? AND ts >= ?",
            [cutoff, through or datetime.min],
        ).fetchone()
        deleted = db.execute(
            "DELETE FROM silver_ais_positions WHERE ts < ?", [cutoff]
        ).fetchone()[0]
        db.commit()
    except Exception:
        db.rollback()
        raise
    if uncovered:
        logger.warning(
            "Silver retention cap: deleted %s positions from %s to %s that no Gold snapshot "
            "covers (newest snapshot through %s)", uncovered, first, last, through,
        )
    return deleted


# Table and the time a removal period is compared with: one column is a point in time (the row
# goes when ``since <= t < until``), two columns are an event interval (it goes when it overlaps
# the period; an open end is ongoing). None: the row describes the vessel as it is now, so it goes
# only when the period covers the present. See app/db/suppression.py.
PURGE_TIME = (
    ("port_call_provenance", ("arrival_ts", "departure_ts")),
    ("port_call_parents", ("arrival_ts", "departure_ts")),
    ("port_calls", ("arrival_ts", "departure_ts")),
    ("voyages", ("departure_ts", "arrival_ts")),
    ("vessel_anomalies", "detected_ts"),
    ("vessel_latest_state", None),
    ("vessels", None),
    ("ais_positions", "ts"),
)
SILVER_GOLD_TIME = (
    ("silver_ais_positions", "ts"),
    ("silver_stay_state", "as_of"),
    ("gold_stationary_stays", ("entered_at", "departed_at")),
)

Window = tuple[datetime | None, datetime | None]


def _in_window(alias: str, column: str | tuple[str, str] | None) -> str:
    """SQL: row ``alias`` of a purge is inside a window of ``purge_windows``."""
    if column is None:
        return "(w.w_end IS NULL OR w.w_end > $now)"
    if isinstance(column, tuple):
        start, end = (f"{alias}.{name}" for name in column)
        return (
            f"(w.w_end IS NULL OR {start} < w.w_end) "
            f"AND (w.w_start IS NULL OR coalesce({end}, TIMESTAMP '9999-12-31') > w.w_start)"
        )
    return (
        f"(w.w_start IS NULL OR {alias}.{column} >= w.w_start) "
        f"AND (w.w_end IS NULL OR {alias}.{column} < w.w_end)"
    )


def purge_mmsis(
    db: duckdb.DuckDBPyConnection, mmsis: list[int],
    windows: dict[int, list[Window]] | None = None, now: datetime | None = None,
) -> dict[str, int]:
    """Delete stored rows of these vessels. A privacy removal, not retention pruning.

    Without ``windows`` every row goes. With them, an MMSI's rows go only inside its periods
    ``(since, until)`` (None = unbounded); rows that describe the vessel as it is now (the vessel
    and its latest state) go only when a period covers the present. Runs inside the caller's
    single-writer context. Returns rows deleted per table.
    """
    deleted = {}
    if not mmsis:
        return deleted
    now = now or datetime.now(UTC).replace(tzinfo=None)
    db.begin()
    try:
        if windows is None:
            for statement in PURGE_STATEMENTS:
                table = statement.split("FROM ")[1].split(" ")[0]
                deleted[table] = db.execute(statement, [mmsis]).fetchone()[0]
            for table in SILVER_GOLD_TABLES:
                if table_exists(db, table):
                    deleted[table] = db.execute(
                        f"DELETE FROM {table} WHERE mmsi IN (SELECT unnest(?))", [mmsis]
                    ).fetchone()[0]
        else:
            db.execute(
                "CREATE OR REPLACE TEMP TABLE purge_windows "
                "(mmsi BIGINT, w_start TIMESTAMP, w_end TIMESTAMP)"
            )
            rows = [(mmsi, *window) for mmsi in mmsis
                    for window in windows.get(mmsi) or [(None, None)]]
            db.executemany("INSERT INTO purge_windows VALUES (?, ?, ?)", rows)
            for table, column in (*PURGE_TIME, *SILVER_GOLD_TIME):
                if not table_exists(db, table):
                    continue
                if table in ("port_call_provenance", "port_call_parents"):
                    condition = (
                        "call_id IN (SELECT t.call_id FROM port_calls t JOIN purge_windows w "
                        f"ON w.mmsi = t.mmsi WHERE {_in_window('t', column)})"
                    )
                    sql = f"DELETE FROM {table} WHERE {condition}"
                else:
                    sql = (
                        f"DELETE FROM {table} t WHERE EXISTS (SELECT 1 FROM purge_windows w "
                        f"WHERE w.mmsi = t.mmsi AND {_in_window('t', column)})"
                    )
                deleted[table] = db.execute(
                    sql, {"now": now} if "$now" in sql else None
                ).fetchone()[0]
            db.execute("DROP TABLE purge_windows")
        db.execute(
            "DELETE FROM voyage_repairs WHERE voyage_id NOT IN (SELECT voyage_id FROM voyages)"
        )
        deleted["voyage_emissions"] = db.execute(
            "DELETE FROM voyage_emissions WHERE voyage_id NOT IN (SELECT voyage_id FROM voyages)"
        ).fetchone()[0]
        # Analysis side tables keyed by call (app/db/analytics.py), rebuilt every run anyway.
        for table in ("call_sources", "call_emissions"):
            if table_exists(db, table):
                deleted[table] = db.execute(
                    f"DELETE FROM {table} WHERE call_id NOT IN (SELECT call_id FROM port_calls)"
                ).fetchone()[0]
        if table_exists(db, "stay_ports"):
            deleted["stay_ports"] = db.execute(
                "DELETE FROM stay_ports t WHERE call_id NOT IN (SELECT call_id FROM port_calls)"
                " OR NOT EXISTS (SELECT 1 FROM gold_stationary_stays s"
                " WHERE s.mmsi = t.mmsi AND s.entered_at = t.entered_at)"
            ).fetchone()[0]
        if table_exists(db, "analysis_publication"):
            current = suppression.revision(db)
            # A block or removal request can cover a frozen month even when no Silver rows
            # remain: withdraw the publication now and rebuild everything.
            db.execute("UPDATE analysis_publication SET valid = FALSE, revision = '' "
                       "WHERE revision NOT IN (?, ? || ':stale')", [current, current])
            # Routine purges (a ship found to be leisure or military, for example) run every
            # few minutes: keep serving, rebuild from the remaining rows at the next run.
            if any(deleted.values()):
                db.execute("UPDATE analysis_publication SET revision = ? || ':stale'"
                           " WHERE revision = ?", [current, current])
        db.execute("DELETE FROM lake_watermarks WHERE dataset = 'voyages'")
        db.commit()
    except Exception:
        db.rollback()
        raise
    return deleted


def removal_windows(
    db: duckdb.DuckDBPyConnection, mmsis: list[int]
) -> dict[int, list[Window]] | None:
    """The suppression windows of these MMSIs; None when there is no register yet.

    Comes from the single source, ``app.db.suppression``, which also resolves an IMO to every MMSI
    known for it. A plain block (no request in the register) is the window ``(None, None)``.
    """
    if not table_exists(db, "removal_requests"):
        return None
    windows = suppression.windows_by_mmsi(db)
    return {mmsi: windows[mmsi] for mmsi in mmsis if mmsi in windows}


BACKFILL_NO_OVERLAP = """
    NOT EXISTS (
        SELECT 1 FROM port_calls e
        WHERE e.mmsi = s.mmsi AND e.port_id = s.port_id
          AND (e.call_id = s.call_id
               OR abs(epoch(e.arrival_ts) - epoch(s.arrival_ts)) <= 1800
               OR (s.arrival_ts < coalesce(e.departure_ts, TIMESTAMP '9999-12-31')
                   AND e.arrival_ts < s.departure_ts))
    )"""


def write_backfilled_calls(
    db: duckdb.DuckDBPyConnection, staged_parquet: str, run_id: str, days: list[tuple]
) -> dict[str, int]:
    """Insert staged historic port calls and their provenance in one transaction.

    Existing calls win: a staged call overlapping one for the same MMSI and port, or arriving
    within 30 minutes of it, is skipped. ``days`` holds (source, day, calls_added) tuples.
    """
    db.begin()
    try:
        staged = db.execute("SELECT count(*) FROM read_parquet(?)", [staged_parquet]).fetchone()[0]
        inserted = [row[0] for row in db.execute(
            f"""
            INSERT INTO port_calls (call_id, mmsi, imo, port_id, arrival_ts, departure_ts,
                                    dwell_hours, detection_source, confidence)
            SELECT call_id, mmsi, imo, port_id, arrival_ts, departure_ts, dwell_hours,
                   detection_source, confidence
            FROM read_parquet(?) s
            WHERE detection_source = 'LOCAL_GEOFENCE' AND {BACKFILL_NO_OVERLAP}
            ORDER BY arrival_ts
            RETURNING call_id
            """,
            [staged_parquet],
        ).fetchall()]
        if inserted:
            db.execute(
                """
                INSERT INTO port_call_provenance
                SELECT call_id, source, source_file, source_licence, now(), ?
                FROM read_parquet(?) WHERE call_id IN (SELECT unnest(?))
                ON CONFLICT DO NOTHING
                """,
                [run_id, staged_parquet, inserted],
            )
            fill_call_parents(db, inserted)
        if days:
            db.executemany(
                "INSERT INTO port_call_backfill_days (source, day, backfill_run_id, calls_added) "
                "VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                [(source, day, run_id, added) for source, day, added in days],
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"staged": staged, "inserted": len(inserted), "skipped": staged - len(inserted)}


IMPORT_NEARBY_M = 30_000
# Haversine metres between ports a and b; the imported port record and a detected call's port
# may be different entries for the same harbour (e.g. UN:HKHKG and UN:HKHKC).
_PORT_DISTANCE_M = """2 * 6371008.8 * asin(sqrt(
    pow(sin(radians(b.latitude - a.latitude) / 2), 2)
    + cos(radians(a.latitude)) * cos(radians(b.latitude))
      * pow(sin(radians(b.longitude - a.longitude) / 2), 2)))"""
_IMPORT_OVERLAP = """(abs(epoch(e.arrival_ts) - epoch(s.arrival_ts)) <= 1800
          OR (s.arrival_ts < coalesce(e.departure_ts, TIMESTAMP '9999-12-31')
              AND e.arrival_ts < coalesce(s.departure_ts, TIMESTAMP '9999-12-31')))"""


def write_imported_calls(
    db: duckdb.DuckDBPyConnection,
    calls: list[PortCall],
    *,
    source: str,
    source_file: str | None,
    licence: str,
    run_id: str,
    ports: Iterable[Port] = (),
    dry_run: bool = False,
) -> dict[str, int]:
    """Write port calls imported from a port authority's records, idempotently.

    Calls detected from AIS win: an imported call is skipped when the same MMSI has another
    call within ``IMPORT_NEARBY_M`` of its port that overlaps it or arrives within 30 minutes,
    and an imported call that such a detected call overlaps later is removed. A call already
    imported (same ``call_id``) only gains a departure time or IMO it lacked. ``ports`` are
    added when missing and never overwrite an existing row. ``dry_run`` rolls everything back
    and only counts.
    """
    detection = {call.detection_source for call in calls}
    if len(detection) > 1 or detection & {"LOCAL_GEOFENCE", "DIGITRAFFIC"}:
        raise ValueError("Imported calls need one import detection_source")
    db.begin()
    try:
        added_ports = 0
        if ports := list(ports):
            added_ports = len(db.execute(
                _insert_sql("ports", PORT_COLUMNS)
                + " ON CONFLICT (port_id) DO NOTHING RETURNING port_id",
                [_records(ports, PORT_COLUMNS)],
            ).fetchall())
        db.execute(
            "CREATE OR REPLACE TEMP TABLE imported_calls AS SELECT * FROM port_calls WHERE false"
        )
        if calls:
            db.execute(_insert_sql("imported_calls", CALL_COLUMNS), [_records(calls, CALL_COLUMNS)])
        db.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE nearby_ports AS
            SELECT a.port_id AS imported, b.port_id AS existing
            FROM ports a, ports b
            WHERE a.port_id IN (SELECT port_id FROM imported_calls UNION
                                SELECT port_id FROM port_calls
                                WHERE detection_source IN (SELECT DISTINCT detection_source
                                                           FROM imported_calls))
              AND (a.port_id = b.port_id OR {_PORT_DISTANCE_M} <= ?)
            """,
            [IMPORT_NEARBY_M],
        )
        removed = [row[0] for row in db.execute(
            f"""
            DELETE FROM port_calls s
            WHERE s.detection_source IN (SELECT DISTINCT detection_source FROM imported_calls)
              AND EXISTS (
                SELECT 1 FROM port_calls e JOIN nearby_ports n
                  ON n.imported = s.port_id AND n.existing = e.port_id
                WHERE e.mmsi = s.mmsi AND e.detection_source IN ('LOCAL_GEOFENCE', 'DIGITRAFFIC')
                  AND {_IMPORT_OVERLAP})
            RETURNING s.call_id
            """
        ).fetchall()]
        if removed:
            for table in ("port_call_provenance", "port_call_parents"):
                db.execute(f"DELETE FROM {table} WHERE call_id IN (SELECT unnest(?))", [removed])
        updated = db.execute(
            """
            UPDATE port_calls c SET
                departure_ts = coalesce(c.departure_ts, s.departure_ts),
                dwell_hours = coalesce(c.dwell_hours, s.dwell_hours),
                imo = coalesce(c.imo, s.imo)
            FROM imported_calls s
            WHERE c.call_id = s.call_id
              AND ((c.departure_ts IS NULL AND s.departure_ts IS NOT NULL)
                   OR (c.imo IS NULL AND s.imo IS NOT NULL))
            RETURNING c.call_id
            """
        ).fetchall()
        inserted = [row[0] for row in db.execute(
            f"""
            INSERT INTO port_calls ({', '.join(CALL_COLUMNS)})
            SELECT {', '.join(f's.{c}' for c in CALL_COLUMNS)} FROM imported_calls s
            WHERE s.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
              AND s.port_id IN (SELECT port_id FROM ports)
              AND NOT EXISTS (SELECT 1 FROM port_calls e WHERE e.call_id = s.call_id)
              AND NOT EXISTS (
                SELECT 1 FROM port_calls e JOIN nearby_ports n
                  ON n.imported = s.port_id AND n.existing = e.port_id
                WHERE e.mmsi = s.mmsi AND {_IMPORT_OVERLAP})
            ORDER BY s.arrival_ts
            RETURNING call_id
            """
        ).fetchall()]
        if inserted:
            db.execute(
                """
                INSERT INTO port_call_provenance
                SELECT unnest(?), ?, ?, ?, now(), ?
                ON CONFLICT DO NOTHING
                """,
                [inserted, source, source_file, licence, run_id],
            )
            fill_call_parents(db, inserted)
        db.execute("DROP TABLE imported_calls")
        db.execute("DROP TABLE nearby_ports")
        if dry_run:
            db.rollback()
        else:
            db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "records": len(calls),
        "inserted": len(inserted),
        "updated": len(updated),
        "skipped": len(calls) - len(inserted) - len(updated),
        "removed_for_detected_call": len(removed),
        "ports_added": added_ports,
    }


class BatchWriter:
    def __init__(self, db: duckdb.DuckDBPyConnection, settings: Settings | None = None):
        self.db = db
        self._lock = RLock()
        self.settings = settings
        self._pending: dict[str, dict] = {name: {} for name in BATCH_COLUMNS}
        self._purge: set[int] = set()

    @classmethod
    def open(cls, settings: Settings) -> "BatchWriter":
        db = connect(settings)
        try:
            migrate(db)
        except BaseException:
            db.close()
            raise
        return cls(db, settings)

    def write_mrv(self, records: list[VesselEmissionsMRV], *, berth=None) -> None:
        if not records:
            return
        self.serialized(lambda _: self._write_mrv(records, berth))

    def _write_mrv(self, records: list[VesselEmissionsMRV], berth) -> None:
        self.db.begin()
        try:
            updates = ", ".join(
                f"{column} = EXCLUDED.{column}" for column in MRV_COLUMNS
                if column not in {"imo", "reporting_year"}
            )
            self.db.execute(
                _insert_sql("vessel_emissions_mrv", MRV_COLUMNS)
                + " ON CONFLICT (imo, reporting_year) DO UPDATE SET "
                + f"{updates}, ingested_at = now()",
                [_records(records, MRV_COLUMNS)],
            )
            if berth:
                if len({r.reporting_year for r in records}) != 1:
                    raise ValueError("Berth import requires one reporting year")
                self.db.execute(
                    "INSERT OR REPLACE INTO mrv_berth SELECT r.imo, r.year, r.tonnes "
                    "FROM (SELECT unnest(?) AS r)",
                    [[{"imo": r.imo, "year": r.reporting_year, "tonnes": berth[r.imo]}
                      for r in records if r.imo in berth]],
                )
            vessels = self.db.execute(
                """
                SELECT v.mmsi, v.ais_ship_type, v.length_m, v.beam_m, mrv.mrv_ship_type
                FROM vessels v
                JOIN (
                    SELECT imo, mrv_ship_type FROM vessel_emissions_mrv
                    WHERE mrv_ship_type IS NOT NULL AND imo IN (SELECT unnest(?))
                    QUALIFY row_number() OVER (PARTITION BY imo ORDER BY reporting_year DESC) = 1
                ) mrv ON mrv.imo = v.imo
                """,
                [list({record.imo for record in records})],
            ).fetchall()
            updates = [
                (infer_glec_vessel_class(ship_type, length, beam, mrv_ship_type=mrv_type), mmsi)
                for mmsi, ship_type, length, beam, mrv_type in vessels
            ]
            if updates:
                self.db.execute(
                    """
                    UPDATE vessels SET glec_vessel_class = row_data.vessel_class
                    FROM (SELECT unnest(?) AS row_data)
                    WHERE vessels.mmsi = row_data.mmsi
                    """,
                    [[{"vessel_class": vessel_class, "mmsi": mmsi}
                      for vessel_class, mmsi in updates]],
                )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def write_ports(self, ports: list[Port]) -> None:
        if ports:
            updates = ", ".join(
                f"{column} = EXCLUDED.{column}" for column in PORT_COLUMNS if column != "port_id"
            )
            self.serialized(
                lambda db: db.execute(
                    _insert_sql("ports", PORT_COLUMNS)
                    + f" ON CONFLICT (port_id) DO UPDATE SET {updates}, updated_at = now()",
                    [_records(ports, PORT_COLUMNS)],
                )
            )

    def serialized[T](self, operation: Callable[[duckdb.DuckDBPyConnection], T]) -> T:
        with self._lock:
            return operation(self.db)

    def position(self, position: AISPosition) -> None:
        key = (position.mmsi, position.ts, position.source)
        self._pending["positions"].setdefault(key, position)

    def snapshot(self, snapshot: VesselLatestState) -> None:
        latest = self._pending["latest"]
        previous = latest.get(snapshot.mmsi)
        if previous is None or snapshot.ts >= previous.ts:
            latest[snapshot.mmsi] = snapshot

    def vessel(self, vessel: VesselStatic) -> None:
        self._pending["vessels"][vessel.mmsi] = vessel

    def call(self, call: PortCall) -> None:
        self._pending["calls"][call.call_id] = call
        if call.detection_source == "LOCAL_GEOFENCE" and call.departure_ts is None:
            self._pending["arrivals"][call.call_id] = call

    def anomaly(self, anomaly: VesselAnomaly) -> None:
        self._pending["anomalies"].setdefault(anomaly.event_id, anomaly)

    def forget(self, mmsis: Iterable[int]) -> None:
        """Drop pending writes for these vessels and delete their stored rows on the next batch."""
        mmsis = set(mmsis)
        self._purge |= mmsis
        for rows in self._pending.values():
            for key in [k for k, row in rows.items() if row.mmsi in mmsis]:
                del rows[key]

    def add_blocklist(self, entries: list[dict]) -> None:
        """Record blocklist entries (mmsi, reason, requested_at, source)."""
        def write(db):
            db.execute(
                """INSERT INTO mmsi_blocklist (mmsi, reason, requested_at, source)
                   SELECT row_data.mmsi, row_data.reason, row_data.requested_at, row_data.source
                   FROM (SELECT unnest(?) AS row_data)
                   ON CONFLICT (mmsi) DO UPDATE SET reason = EXCLUDED.reason,
                       requested_at = EXCLUDED.requested_at, source = EXCLUDED.source""",
                [entries],
            )
        self.serialized(write)

    def blocklisted(self) -> list[int]:
        return [row[0] for row in self.serialized(
            lambda db: db.execute("SELECT mmsi FROM mmsi_blocklist ORDER BY mmsi").fetchall()
        )]

    def purge_blocklist(self) -> dict[str, int]:
        """Delete stored rows of every blocklisted MMSI from all tables."""
        def purge(db):
            blocked = self.blocklisted()
            return purge_mmsis(db, blocked, removal_windows(db, blocked) or None)

        return self.serialized(purge)

    async def _flush(self) -> None:
        if not any(self._pending.values()) and not self._purge:
            return
        pending = self._pending
        self._pending = {name: {} for name in pending}
        purge, self._purge = self._purge, set()

        def write(db):
            if purge:
                purge_mmsis(db, sorted(purge))
            _write(
                db,
                {
                    name: _records(rows.values(), BATCH_COLUMNS[name])
                    for name, rows in pending.items()
                },
                self.settings.lake_base_uri if self.settings else None,
            )

        try:
            await asyncio.to_thread(self.serialized, write)
        except Exception:
            self._purge |= purge
            for name, rows in pending.items():
                self._pending[name] = (
                    self._pending[name] | rows
                    if name == "positions"
                    else rows | self._pending[name]
                )
            raise

    async def run(self, stop: asyncio.Event) -> None:
        first_batch = True
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                if any(self._pending.values()) or self._purge:
                    try:
                        await self._flush()
                    except duckdb.Error:
                        logger.exception("DuckDB batch failed with pending writes retained")
                    else:
                        if first_batch:
                            logger.info("DuckDB committed first 5-second hot buffer batch")
                            first_batch = False
        await self._flush()


def store_repair(db, key, result, nm):
    if not result.repairs and not result.rejected:
        # A recompute can leave a leg with nothing to disclose: drop an older stamp.
        db.execute("DELETE FROM voyage_repairs WHERE voyage_id = ?", [key])
        return
    for gap in result.repairs:
        # The tonnes the estimate adds to the stored leg; a later method takes them back.
        gap.setdefault("extra_t", gap.get("extra_kg", 0.0) / 1000)
    filled = sum(g["filled_km"] for g in result.repairs)
    kind = "sea_route_shortest" if result.repairs else "not_repaired"
    if result.repairs and result.rejected:
        kind = "mixed"
    db.execute(
        "INSERT OR REPLACE INTO voyage_repairs VALUES (?, ?, ?, ?, ?, ?)",
        [
            key,
            bool(result.repairs),
            kind,
            filled,
            min(1.0, filled / (nm * 1.852)),
            json.dumps(result.repairs + result.rejected),
        ],
    )


def apply_repairs(db, changes):
    """Store recomputed legs: stamps, distance and CO2, and the method version of each leg.

    Every leg handled gets a ``voyage_emissions`` row of the current version, also when its
    values did not change, so it is not counted as migrated while still on the old version."""
    db.begin()
    try:
        for leg, result, nm, tonnes, *_ in changes:
            key = leg["voyage_id"]
            store_repair(db, key, result, nm)
            for table, where in [
                ("voyages", "voyage_id = ?"),
                ("fact_voyage", "voyage_key = substr(sha256(?),1,16)"),
            ]:
                if table_exists(db, table):
                    db.execute(
                        f"UPDATE {table} SET actual_sailed_nm=?, actual_sailed_km=?, "
                        f"estimated_voyage_ttw_t_co2=?, ttw_kg_co2_per_nm=? WHERE {where}",
                        [nm, nm * 1.852, tonnes, tonnes * 1000 / nm, key],
                    )
            if result.co2_kg:
                phase = phase_row(key, result, "positions", scale=tonnes * 1000 / result.co2_kg,
                                  previous_t_co2=leg["estimated_voyage_ttw_t_co2"])
                db.execute(
                    "INSERT OR REPLACE INTO voyage_emissions BY NAME "
                    "SELECT unnest(?, recursive := true)",
                    [[phase]],
                )
            else:
                # Rolled back without positions: the stored phase split, scaled to the new total.
                old = leg["estimated_voyage_ttw_t_co2"]
                ratio = tonnes / old if old else 1.0
                db.execute(
                    """UPDATE voyage_emissions SET method_version = ?, previous_t_co2 = ?,
                           sea_kg = sea_kg * ?, manoeuvring_kg = manoeuvring_kg * ?,
                           anchored_kg = anchored_kg * ?, berthed_kg = berthed_kg * ?,
                           computed_at = ?
                       WHERE voyage_id = ?""",
                    [result.method_version, old, ratio, ratio, ratio, ratio,
                     datetime.now(UTC).replace(tzinfo=None), key],
                )
        db.commit()
    except BaseException:
        db.rollback()
        raise
