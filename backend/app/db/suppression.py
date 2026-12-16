"""Suppression windows: the one source of what granted removal requests cover.

Every step that could publish or keep data of a removed vessel asks this module: the purge, the
Gold publication of events, stub creation, vessel history recording, snapshot builds and snapshot
rewrites. That way a late-arriving event, a new MMSI learned for the same IMO or a rerun cannot
bring the vessel back.

A window is the half-open period ``[since, until)`` in UTC of one MMSI; an empty ``since`` means
from the beginning, an empty ``until`` means ongoing. A request names a vessel by MMSI and/or IMO
and is resolved to every MMSI known for it now (by IMO through ``vessel_history`` and ``vessels``),
plus the MMSIs recorded when it was granted. An MMSI on ``mmsi_blocklist`` without any request in
the register is suppressed without limit (a plain block).

Rules built on the windows:

* a point in time (a position) is suppressed when ``since <= ts < until``;
* an event interval (a port call, stay or voyage) is suppressed when it overlaps the window,
  ``start < until AND end > since``; an event ending exactly at ``since`` or starting exactly at
  ``until`` stays, and an open event (no end yet) counts as ongoing;
* a window with neither ``since`` nor ``until`` covers the whole vessel: its registry rows go too.
"""

from datetime import datetime

import duckdb

from app.db.bulk import bulk_temp_table

Window = tuple[datetime | None, datetime | None]
TABLE = "suppression"
FAR_FUTURE = "TIMESTAMP '9999-12-31'"


def _exists(db: duckdb.DuckDBPyConnection, name: str) -> bool:
    return db.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]
    ).fetchone()[0] > 0


def _mmsis_of_imos(db: duckdb.DuckDBPyConnection, imos: list[int]) -> set[int]:
    if not imos:
        return set()
    parts = ["SELECT mmsi FROM vessels WHERE imo IN (SELECT unnest($imos)) AND mmsi IS NOT NULL"]
    if _exists(db, "vessel_history"):
        parts.append(
            "SELECT mmsi FROM vessel_history WHERE imo IN (SELECT unnest($imos)) "
            "AND mmsi IS NOT NULL"
        )
    return {row[0] for row in db.execute(" UNION ".join(parts), {"imos": imos}).fetchall()}


def suppression_rows(db: duckdb.DuckDBPyConnection) -> list[tuple[int, datetime | None,
                                                                datetime | None]]:
    """(mmsi, since, until) for every granted request and every plain block."""
    rows: set[tuple[int, datetime | None, datetime | None]] = set()
    if _exists(db, "removal_requests"):
        for resolved, mmsi, imo, start, end in db.execute(
            "SELECT resolved_mmsis, mmsi, imo, period_start, period_end FROM removal_requests "
            "WHERE decision LIKE 'granted%'"
        ).fetchall():
            mmsis = {int(part) for part in (resolved or "").split(",") if part}
            if mmsi:
                mmsis.add(mmsi)
            mmsis |= _mmsis_of_imos(db, [imo] if imo else [])
            rows |= {(m, start, end) for m in mmsis}
    covered = {mmsi for mmsi, _, _ in rows}
    if _exists(db, "mmsi_blocklist"):
        for (mmsi,) in db.execute("SELECT mmsi FROM mmsi_blocklist").fetchall():
            if mmsi not in covered:
                rows.add((mmsi, None, None))
    return sorted(rows, key=lambda row: (row[0], str(row[1]), str(row[2])))


def windows_by_mmsi(db: duckdb.DuckDBPyConnection) -> dict[int, list[Window]]:
    windows: dict[int, list[Window]] = {}
    for mmsi, start, end in suppression_rows(db):
        windows.setdefault(mmsi, []).append((start, end))
    return windows


def materialize(db: duckdb.DuckDBPyConnection) -> int:
    """(Re)create the temporary ``suppression`` table the SQL helpers below read."""
    rows = suppression_rows(db)
    bulk_temp_table(db, TABLE, {"mmsi": "BIGINT", "w_start": "TIMESTAMP", "w_end": "TIMESTAMP"},
                    rows)
    return len(rows)


def whole_vessel_mmsis(db: duckdb.DuckDBPyConnection) -> set[int]:
    return {mmsi for mmsi, start, end in suppression_rows(db) if start is None and end is None}


def point_suppressed(mmsi: str, ts: str) -> str:
    """SQL: the position of ``mmsi`` at ``ts`` lies in a window (needs ``materialize``)."""
    return (
        f"EXISTS (SELECT 1 FROM {TABLE} s WHERE s.mmsi = {mmsi} "
        f"AND (s.w_start IS NULL OR {ts} >= s.w_start) AND (s.w_end IS NULL OR {ts} < s.w_end))"
    )


def interval_suppressed(mmsi: str, start: str, end: str) -> str:
    """SQL: the event ``[start, end)`` of ``mmsi`` overlaps a window; an empty end is ongoing."""
    return (
        f"EXISTS (SELECT 1 FROM {TABLE} s WHERE s.mmsi = {mmsi} "
        f"AND (s.w_end IS NULL OR {start} < s.w_end) "
        f"AND (s.w_start IS NULL OR coalesce({end}, {FAR_FUTURE}) > s.w_start))"
    )


def whole_suppressed(mmsi: str) -> str:
    """SQL: ``mmsi`` is removed as a whole vessel."""
    return (
        f"EXISTS (SELECT 1 FROM {TABLE} s WHERE s.mmsi = {mmsi} "
        "AND s.w_start IS NULL AND s.w_end IS NULL)"
    )
