"""Removal requests: the register, scoped purges, Gold tombstones or hard deletes, retention.

A request names a vessel by MMSI and/or IMO and a period (``since`` empty = from the beginning,
``until`` empty = ongoing). The vessel is resolved to every MMSI known for it: by IMO through the
vessel history, by MMSI to its IMO when we know it and then to the whole vessel. When the IMO is
unknown only the MMSI given is covered; a version under another MMSI of the same ship stays until
the IMO is known, which is why the request asks for the IMO when there is one.

A granted request deletes the vessel's Bronze and Silver positions and operational rows inside the
period (all of them when the period is unbounded). For Gold there are two modes:

* ``tombstone`` (default): the identity columns (imo, mmsi, name, call sign) of the vessel's
  dimension versions that overlap the period are emptied and marked with the request id. Facts carry
  no identity, so every key, timing and port stays, and so do flag, type and size.
* ``delete``: the facts inside the period are removed, versions that lie wholly inside the period
  are removed, and a version that only overlaps it is tombstoned.

A version is the smallest unit Gold can empty: a version that overlaps the period also loses its
identity for the part outside it. Stored snapshot files are rewritten the same way. The register
keeps the request, the period, the decision and the justification category without end; the
requester's contact data and free-text justification are cleared after ``CONTACT_RETENTION_DAYS``
(three years) by ``prune_requester_data``.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

import duckdb

from app.db.gold import (
    FACT_TIME,
    FACTS,
    ensure_gold_schema,
    ensure_gold_views,
    ensure_stub_vessels,
    publish_events,
    record_vessel_changes,
    redact_snapshots,
)
from app.db.writer import purge_mmsis

logger = logging.getLogger(__name__)
MODES = ("tombstone", "delete")
JUSTIFICATION_CATEGORIES = ("owner_request", "personal_data", "legal_obligation", "other")
CONTACT_RETENTION_DAYS = 3 * 365


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _naive_utc(value: datetime | str | None) -> datetime | None:
    if value is None or value == "":
        return None
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def validate_removal(removal: dict) -> dict:
    """Check a removal block and return it with ``since`` and ``until`` as naive UTC datetimes."""
    mode = removal.get("mode", "tombstone")
    category = removal.get("justification_category")
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if category not in JUSTIFICATION_CATEGORIES:
        raise ValueError(f"justification category must be one of {JUSTIFICATION_CATEGORIES}")
    since, until = _naive_utc(removal.get("since")), _naive_utc(removal.get("until"))
    if since and until and since >= until:
        raise ValueError("--since must be before --until")
    return {**removal, "mode": mode, "since": since, "until": until}


def covers_now(until: datetime | None, now: datetime | None = None) -> bool:
    """An ongoing period, or one that ends in the future, still applies to what arrives now."""
    return until is None or until > (now or _now())


def resolve_targets(
    db: duckdb.DuckDBPyConnection, mmsi: int | None, imo: int | None
) -> tuple[list[int], int | None]:
    """Every MMSI known for the vessel, and its IMO when known."""
    if mmsi is None and imo is None:
        raise ValueError("A removal needs an MMSI or an IMO")
    mmsis = {mmsi} if mmsi else set()
    imos = {imo} if imo else set()
    if mmsis:
        rows = db.execute(
            "SELECT imo FROM vessel_history WHERE mmsi IN (SELECT unnest(?)) AND imo IS NOT NULL "
            "UNION SELECT imo FROM vessels WHERE mmsi IN (SELECT unnest(?)) AND imo IS NOT NULL",
            [sorted(mmsis), sorted(mmsis)],
        ).fetchall()
        imos |= {row[0] for row in rows}
    if imos:
        rows = db.execute(
            "SELECT mmsi FROM vessel_history WHERE imo IN (SELECT unnest(?)) AND mmsi IS NOT NULL "
            "UNION SELECT mmsi FROM vessels WHERE imo IN (SELECT unnest(?))",
            [sorted(imos), sorted(imos)],
        ).fetchall()
        mmsis |= {row[0] for row in rows}
    return sorted(mmsis), imo or (min(imos) if imos else None)


def vessel_keys(db: duckdb.DuckDBPyConnection, mmsis: list[int], imo: int | None) -> list[str]:
    rows = db.execute(
        "SELECT vessel_key FROM vessel_history "
        "WHERE mmsi IN (SELECT unnest(?)) OR (? IS NOT NULL AND imo = ?)",
        [mmsis, imo, imo],
    ).fetchall()
    return [row[0] for row in rows]


def prepare_removal(
    db: duckdb.DuckDBPyConnection, entry: dict, now: datetime | None = None
) -> dict:
    """Before the purge: resolve the vessel, bring its events into Gold (tombstone) and register.

    Returns what the later steps need: the request id, the MMSIs, the IMO and the period.
    """
    removal = validate_removal(entry["removal"])
    ensure_gold_views(db)
    decided = now or _now()
    mmsis, imo = resolve_targets(db, entry.get("mmsi"), removal.get("imo"))
    if removal["mode"] == "tombstone":
        record_vessel_changes(db)  # the views resolve the vessel version valid at each event
        ensure_stub_vessels(db)
        for mmsi in mmsis:
            publish_events(db, mmsi=mmsi)
    request_id = removal.get("request_id") or f"R-{decided:%Y%m%d}-{uuid.uuid4().hex[:8]}"
    db.execute(
        "INSERT INTO removal_requests (request_id, mmsi, imo, resolved_mmsis, received_at, "
        "decided_at, period_start, period_end, decision, justification_category, "
        "verification_method, justification_text, requester_contact) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            request_id, entry.get("mmsi"), imo, ",".join(map(str, mmsis)),
            entry.get("requested_at") or decided, decided, removal["since"], removal["until"],
            f"granted_{removal['mode']}", removal["justification_category"],
            removal.get("verification_method"), removal.get("justification_text"),
            removal.get("requester_contact"),
        ],
    )
    return {"request_id": request_id, "mmsis": mmsis, "imo": imo, "mode": removal["mode"],
            "since": removal["since"], "until": removal["until"]}


def blocklist_rows(entry: dict, prep: dict, now: datetime | None = None) -> list[dict]:
    """Rows for ``mmsi_blocklist``: only while the period still applies to new data."""
    if not covers_now(prep["until"], now):
        return []
    return [{"mmsi": mmsi, "reason": entry["reason"], "source": entry["source"],
             "requested_at": entry["requested_at"]} for mmsi in prep["mmsis"]]


def purge_request(db: duckdb.DuckDBPyConnection, prep: dict, now: datetime | None = None) -> dict:
    """Delete the vessel's positions and operational rows inside the period."""
    window = (prep["since"], prep["until"])
    return purge_mmsis(db, prep["mmsis"], {mmsi: [window] for mmsi in prep["mmsis"]}, now)


def _overlap(start, end, valid_from, valid_to) -> bool:
    return (end is None or valid_from < end) and (start is None or valid_to is None
                                                   or valid_to > start)


def _inside(start, end, valid_from, valid_to) -> bool:
    return (start is None or valid_from >= start) and (
        end is None or (valid_to is not None and valid_to <= end)
    )


def apply_removal(
    db: duckdb.DuckDBPyConnection, base: str, prep: dict, now: datetime | None = None
) -> dict:
    """After the purge: tombstone or delete in Gold, rewrite snapshots, complete the register."""
    ensure_gold_schema(db)
    decided = now or _now()
    keys = vessel_keys(db, prep["mmsis"], prep["imo"])
    start, end, mode, rid = prep["since"], prep["until"], prep["mode"], prep["request_id"]
    versions = db.execute(
        "SELECT vessel_key, valid_from, valid_to FROM dim_vessel "
        "WHERE vessel_key IN (SELECT unnest(?))", [keys],
    ).fetchall()
    overlapping = [k for k, f, t in versions if _overlap(start, end, f, t)]
    inside = [k for k, f, t in versions if _inside(start, end, f, t)]
    delete_keys = inside if mode == "delete" else []
    tombstone_keys = [k for k in overlapping if k not in delete_keys]
    fact_keys = keys if mode == "delete" else []
    db.begin()
    try:
        if tombstone_keys:
            db.execute(
                "UPDATE vessel_history SET imo = NULL, mmsi = NULL, name = NULL, callsign = NULL, "
                "identity_key = 'redacted:' || ?, redaction_id = ? "
                "WHERE vessel_key IN (SELECT unnest(?))",
                [rid, rid, tombstone_keys],
            )
        if fact_keys:
            for fact in FACTS:
                db.execute(
                    f"DELETE FROM {fact} WHERE vessel_key IN (SELECT unnest(?)) "
                    f"AND (? IS NULL OR {FACT_TIME[fact]} >= ?) "
                    f"AND (? IS NULL OR {FACT_TIME[fact]} < ?)",
                    [fact_keys, start, start, end, end],
                )
        if delete_keys:
            db.execute(
                "DELETE FROM vessel_history WHERE vessel_key IN (SELECT unnest(?))", [delete_keys]
            )
        db.execute(
            "UPDATE removal_requests SET redaction_run = ? WHERE request_id = ?",
            [f"{mode}:{decided.isoformat()}", rid],
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    files = redact_snapshots(
        db, base, tombstone_keys=tombstone_keys, delete_keys=delete_keys, fact_keys=fact_keys,
        rid=rid, since=start, until=end,
    )
    return {"request_id": rid, "mode": mode, "mmsis": prep["mmsis"], "imo": prep["imo"],
            "vessel_versions": len(overlapping),
            "snapshot_files_rewritten": files}


def prune_requester_data(
    db: duckdb.DuckDBPyConnection, now: datetime | None = None, days: int = CONTACT_RETENTION_DAYS
) -> int:
    """Clear contact data and free-text justifications older than the retention.

    The request, the period, the decision and the justification category stay. Not scheduled: run
    it by hand (``SELECT`` the register first) or add it to a maintenance job once the period is
    confirmed.
    """
    cutoff = (now or _now()) - timedelta(days=days)
    return db.execute(
        "UPDATE removal_requests SET requester_contact = NULL, justification_text = NULL "
        "WHERE decided_at < ? "
        "AND (requester_contact IS NOT NULL OR justification_text IS NOT NULL)",
        [cutoff],
    ).fetchone()[0]
