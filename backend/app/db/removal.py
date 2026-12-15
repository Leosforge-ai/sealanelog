"""Removal requests: the register, Gold tombstones or hard deletes, and requester-data retention.

A granted request always deletes the vessel's Bronze and Silver positions and its operational rows
(the existing purge). For Gold there are two modes:

* ``tombstone`` (default): the identity columns of the vessel's dimension rows are emptied and
  marked with the request id. Facts carry no identity, so every key, timing and port stays.
* ``delete``: the vessel's dimension and fact rows are removed as well.

Stored snapshot files are rewritten the same way. The register keeps the request, the decision and
the justification category without end; the requester's contact data and free-text justification
are cleared after ``CONTACT_RETENTION_DAYS`` (three years) by ``prune_requester_data``.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

import duckdb

from app.db.gold import (
    FACTS,
    ensure_gold_schema,
    ensure_gold_views,
    publish_events,
    record_vessel_changes,
    redact_snapshots,
)

logger = logging.getLogger(__name__)
MODES = ("tombstone", "delete")
JUSTIFICATION_CATEGORIES = ("owner_request", "personal_data", "legal_obligation", "other")
CONTACT_RETENTION_DAYS = 3 * 365


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def validate_removal(removal: dict) -> dict:
    mode = removal.get("mode", "tombstone")
    category = removal.get("justification_category")
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if category not in JUSTIFICATION_CATEGORIES:
        raise ValueError(f"justification category must be one of {JUSTIFICATION_CATEGORIES}")
    return {**removal, "mode": mode}


def vessel_keys(db: duckdb.DuckDBPyConnection, mmsi: int, imo: int | None) -> list[int]:
    rows = db.execute(
        "SELECT vessel_key FROM vessel_history WHERE mmsi = ? OR (? IS NOT NULL AND imo = ?)",
        [mmsi, imo, imo],
    ).fetchall()
    return [row[0] for row in rows]


def prepare_removal(db: duckdb.DuckDBPyConnection, entry: dict) -> None:
    """Before the purge: bring the vessel's history and closed events into Gold (tombstone mode)."""
    removal = validate_removal(entry["removal"])
    if removal["mode"] != "tombstone":
        return
    ensure_gold_views(db)  # the views resolve the vessel key valid at each event
    record_vessel_changes(db)
    publish_events(db, mmsi=entry["mmsi"])


def apply_removal(
    db: duckdb.DuckDBPyConnection, base: str, entry: dict, now: datetime | None = None
) -> dict:
    """After the purge: tombstone or delete in Gold, rewrite snapshots, write the register row."""
    removal = validate_removal(entry["removal"])
    ensure_gold_schema(db)
    decided = now or _now()
    request_id = removal.get("request_id") or (
        f"R-{decided:%Y%m%d}-{uuid.uuid4().hex[:8]}"
    )
    mmsi, imo = entry["mmsi"], removal.get("imo")
    keys = vessel_keys(db, mmsi, imo)
    mode = removal["mode"]
    db.begin()
    try:
        if mode == "tombstone":
            db.execute(
                "UPDATE vessel_history SET imo = NULL, mmsi = NULL, name = NULL, callsign = NULL, "
                "identity_key = 'redacted:' || ?, redaction_id = ? "
                "WHERE vessel_key IN (SELECT unnest(?))",
                [request_id, request_id, keys],
            )
        else:
            for fact in FACTS:
                db.execute(
                    f"DELETE FROM {fact} WHERE vessel_key IN (SELECT unnest(?))", [keys]
                )
            db.execute("DELETE FROM vessel_history WHERE vessel_key IN (SELECT unnest(?))", [keys])
        db.execute(
            "INSERT INTO removal_requests (request_id, mmsi, imo, received_at, decided_at, "
            "decision, justification_category, verification_method, justification_text, "
            "requester_contact, redaction_run) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                request_id, mmsi, imo, entry.get("requested_at") or decided, decided,
                f"granted_{mode}", removal["justification_category"],
                removal.get("verification_method"), removal.get("justification_text"),
                removal.get("requester_contact"), f"{mode}:{decided.isoformat()}",
            ],
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    files = redact_snapshots(db, base, keys, mode, request_id)
    return {"request_id": request_id, "mode": mode, "vessel_versions": len(keys),
            "snapshot_files_rewritten": files}


def prune_requester_data(
    db: duckdb.DuckDBPyConnection, now: datetime | None = None, days: int = CONTACT_RETENTION_DAYS
) -> int:
    """Clear contact data and free-text justifications older than the retention.

    The request, the decision and the justification category stay. Not scheduled: run it by hand
    (``SELECT`` the register first) or add it to a maintenance job once the period is confirmed.
    """
    cutoff = (now or _now()) - timedelta(days=days)
    return db.execute(
        "UPDATE removal_requests SET requester_contact = NULL, justification_text = NULL "
        "WHERE decided_at < ? "
        "AND (requester_contact IS NOT NULL OR justification_text IS NOT NULL)",
        [cutoff],
    ).fetchone()[0]
