"""Removal requests: the register, scoped purges, erasure in Gold and snapshots, retention.

A request names a vessel by MMSI and/or IMO and a period, the half-open ``[since, until)`` in UTC
(``since`` empty = from the beginning, ``until`` empty = ongoing). The vessel is resolved to every
MMSI known for it: by IMO through the vessel history, by MMSI to its IMO when we know it and then
to the whole vessel. When the IMO is unknown only the MMSI given is covered; a version under
another MMSI of the same ship stays until the IMO is known, which is why the request asks for it.
The register is also resolved again every time it is read (``app/db/suppression.py``), so an MMSI
learned later for the same IMO is covered from then on.

A granted request erases; nothing is blanked or kept as an unlinked row (owner decision
2026-12-16, after an independent review):

* positions (Bronze in the hot buffer and the lake, Silver) inside the period are deleted;
* operational events and Gold facts whose interval overlaps the period are deleted;
* a whole-vessel request (no ``since`` and no ``until``) also deletes the vessel's versions; a
  request with a period leaves the registry (``vessel_history``) alone, it is not activity;
* every stored snapshot file is rewritten with the same rules;
* weekly cells are recomputed and suppressed again below five vessels.

What the removal did is recorded per database table and per snapshot file in
``removal_actions``. ``removal_requests.redaction_run`` is set only when everything succeeded; a
failed file leaves the request incomplete and ``complete_pending_removals`` finishes it on the next
run. Applying a finished request again deletes nothing. The register keeps the request, the
period, the decision and the justification category without end; the requester's contact data and
free-text justification are cleared after ``CONTACT_RETENTION_DAYS`` (three years) by
``prune_requester_data``.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

import duckdb

from app.db import suppression
from app.db.gold import FACT_INTERVAL, FACTS, ensure_gold_views, refresh_weeks, rewrite_snapshots
from app.db.writer import purge_mmsis

logger = logging.getLogger(__name__)
JUSTIFICATION_CATEGORIES = ("owner_request", "personal_data", "legal_obligation", "other")
CONTACT_RETENTION_DAYS = 3 * 365
DECISION = "granted"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _naive_utc(value: datetime | str | None) -> datetime | None:
    if value is None or value == "":
        return None
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def validate_removal(removal: dict) -> dict:
    """Check a removal block and return it with ``since`` and ``until`` as naive UTC datetimes."""
    category = removal.get("justification_category")
    if category not in JUSTIFICATION_CATEGORIES:
        raise ValueError(f"justification category must be one of {JUSTIFICATION_CATEGORIES}")
    since, until = _naive_utc(removal.get("since")), _naive_utc(removal.get("until"))
    if since and until and since >= until:
        raise ValueError("--since must be before --until")
    clean = {key: value for key, value in removal.items() if key != "mode"}
    return {**clean, "since": since, "until": until}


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


def prepare_removal(
    db: duckdb.DuckDBPyConnection, entry: dict, now: datetime | None = None
) -> dict:
    """Before the purge: resolve the vessel and put the request into the register.

    Returns what the later steps need: the request id, the MMSIs, the IMO and the period.
    """
    removal = validate_removal(entry["removal"])
    ensure_gold_views(db)
    decided = now or _now()
    mmsis, imo = resolve_targets(db, entry.get("mmsi"), removal.get("imo"))
    request_id = removal.get("request_id") or f"R-{decided:%Y%m%d}-{uuid.uuid4().hex[:8]}"
    db.execute(
        "INSERT INTO removal_requests (request_id, mmsi, imo, resolved_mmsis, received_at, "
        "decided_at, period_start, period_end, decision, justification_category, "
        "verification_method, justification_text, requester_contact) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            request_id, entry.get("mmsi"), imo, ",".join(map(str, mmsis)),
            entry.get("requested_at") or decided, decided, removal["since"], removal["until"],
            DECISION, removal["justification_category"], removal.get("verification_method"),
            removal.get("justification_text"), removal.get("requester_contact"),
        ],
    )
    return {"request_id": request_id, "mmsis": mmsis, "imo": imo,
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


def _record(db, request_id: str, attempt: int, target: str, rows: int | None, status: str,
            detail: str | None, when: datetime) -> None:
    db.execute(
        "INSERT INTO removal_actions VALUES (?, ?, ?, ?, ?, ?, ?)",
        [request_id, attempt, target, rows, status, detail, when],
    )


def erase_in_gold(db: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Delete every Gold fact and version that a suppression window covers. Idempotent."""
    suppression.materialize(db)
    deleted = {}
    db.begin()
    try:
        for fact in FACTS:
            start, end = FACT_INTERVAL[fact]
            hidden = suppression.interval_suppressed("h.mmsi", f"f.{start}", f"f.{end}")
            deleted[fact] = db.execute(
                f"DELETE FROM {fact} f WHERE EXISTS (SELECT 1 FROM vessel_history h "
                f"WHERE h.vessel_key = f.vessel_key AND {hidden})"
            ).fetchone()[0]
        deleted["vessel_history"] = db.execute(
            "DELETE FROM vessel_history h WHERE h.mmsi IS NOT NULL AND "
            f"{suppression.whole_suppressed('h.mmsi')}"
        ).fetchone()[0]
        refresh_weeks(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return deleted


def apply_removal(
    db: duckdb.DuckDBPyConnection, base: str, prep: dict, now: datetime | None = None
) -> dict:
    """After the purge: erase in Gold, rewrite every snapshot, record each outcome.

    ``redaction_run`` is set only when every snapshot file succeeded; otherwise the request stays
    incomplete and ``complete_pending_removals`` retries it.
    """
    ensure_gold_views(db)
    when = now or _now()
    rid = prep["request_id"]
    attempt = db.execute(
        "SELECT coalesce(max(attempt), 0) + 1 FROM removal_actions WHERE request_id = ?", [rid]
    ).fetchone()[0]
    deleted = erase_in_gold(db)
    for table, rows in deleted.items():
        _record(db, rid, attempt, f"db:{table}", rows, "done" if rows else "unchanged", None, when)
    outcomes = rewrite_snapshots(db, base)
    for outcome in outcomes:
        _record(db, rid, attempt, outcome["target"], outcome["rows_deleted"], outcome["status"],
                outcome["detail"], when)
    failed = [outcome["target"] for outcome in outcomes if outcome["status"] == "failed"]
    if not failed:
        db.execute(
            "UPDATE removal_requests SET redaction_run = ? WHERE request_id = ?",
            [f"erased:{when.isoformat()}", rid],
        )
    else:
        logger.error("Removal %s incomplete: %d snapshot file(s) failed", rid, len(failed))
    return {"request_id": rid, "mmsis": prep["mmsis"], "imo": prep["imo"], "attempt": attempt,
            "complete": not failed, "deleted": deleted,
            "snapshot_files_rewritten": sum(o["status"] == "done" for o in outcomes),
            "snapshot_files_failed": failed}


def pending_requests(db: duckdb.DuckDBPyConnection) -> list[dict]:
    """Granted requests whose erasure did not complete (a snapshot file failed)."""
    return [
        {"request_id": rid, "mmsis": [int(m) for m in (resolved or "").split(",") if m],
         "imo": imo, "since": start, "until": end}
        for rid, resolved, imo, start, end in db.execute(
            "SELECT request_id, resolved_mmsis, imo, period_start, period_end "
            "FROM removal_requests WHERE decision LIKE 'granted%' AND redaction_run IS NULL "
            "ORDER BY decided_at"
        ).fetchall()
    ]


def complete_pending_removals(
    db: duckdb.DuckDBPyConnection, base: str, now: datetime | None = None
) -> list[dict]:
    """Retry every incomplete request; already-erased rows are not touched again."""
    return [apply_removal(db, base, prep, now) for prep in pending_requests(db)]


def release_expired_blocks(db: duckdb.DuckDBPyConnection, now: datetime | None = None) -> int:
    """Lift the ingestion block of MMSIs whose requested periods have all ended.

    A plain block (an MMSI with no request in the register) is never lifted here.
    """
    moment = now or _now()
    windows: dict[int, list] = {}
    for resolved, own, imo, end in db.execute(
        "SELECT resolved_mmsis, mmsi, imo, period_end FROM removal_requests "
        "WHERE decision LIKE 'granted%'"
    ).fetchall():
        mmsis = {int(m) for m in (resolved or "").split(",") if m} | ({own} if own else set())
        mmsis |= suppression._mmsis_of_imos(db, [imo] if imo else [])
        for mmsi in mmsis:
            windows.setdefault(mmsi, []).append(end)
    expired = [mmsi for mmsi, ends in windows.items()
               if all(end is not None and end <= moment for end in ends)]
    if not expired:
        return 0
    return db.execute(
        "DELETE FROM mmsi_blocklist WHERE mmsi IN (SELECT unnest(?))", [expired]
    ).fetchone()[0]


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
