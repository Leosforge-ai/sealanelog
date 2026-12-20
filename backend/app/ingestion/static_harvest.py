"""Static vessel data from the historic AIS files that the port-call backfill already reads.

Vessels that appear only in backfilled port calls had no ``vessels`` row, so Gold knew them as
stubs (MMSI only). The DMA daily files carry name, call sign, IMO, ship type, width, length and
draught on every Class A row, and the BarentsWatch historic tracks carry name and ship type. The
backfill counts these values per MMSI (``staged_static``); this module takes the most frequent
value per field over all rows of a vessel and writes a ``vessels`` row only where none exists. No
external API is called, the licence is the source file's own, and the provenance is recorded in
``vessels.data_sources``.

Rules: 'Unknown', 'Undefined', empty and 0 are ignored; a tie goes to the smallest value, so the
result is deterministic; a vessel the privacy filter excludes (Class B, leisure, military,
non-vessel) is never written; ``first_seen_at`` is the first file day the MMSI appears.

``python -m app.ingestion.static_harvest --database DB --from-day D --to-day D --work-dir DIR``
harvests the DMA days already backfilled (re-downloading each public day file to a temporary
folder, never adding port calls). ``--dry-run`` reads a copy of the database and prints counts.
"""

import argparse
import json
import shutil
import urllib.request
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path

import duckdb

from app.db.bulk import bulk_temp_table
from app.db.connection import duckdb_config
from app.engines.recognition import ais_category, flag_iso2, infer_glec_vessel_class
from app.ingestion.historical_backfill import (
    DMA_STATIC_SQL,
    _all_columns,
    dma_chunks,
    exclusion_reason,
)

# DMA "Ship type" texts and the AIS type code of the same class (first digit groups of ITU-R
# M.1371: 30 fishing, 52 tug, 60 passenger, 70 cargo, 80 tanker and so on).
DMA_SHIP_TYPES = {
    "WIG": 20, "Fishing": 30, "Towing": 31, "Towing long/wide": 32, "Dredging": 33,
    "Diving": 34, "Military": 35, "Sailing": 36, "Pleasure": 37, "HSC": 40, "Pilot": 50,
    "SAR": 51, "Tug": 52, "Port tender": 53, "Anti-pollution": 54, "Law enforcement": 55,
    "Medical": 58, "Not party to conflict": 59, "Passenger": 60, "Cargo": 70, "Tanker": 80,
    "Other": 90,
}
PROVENANCE = {"dma_ais": "DMA_AIS", "barentswatch_historic": "BARENTSWATCH_HISTORIC"}
Count = tuple[int, str, str, int, date]  # mmsi, field, value, rows, first day


def harvest_dma_zip(zip_path: Path, tmp_dir: Path, day: date,
                    chunk_lines: int = 1_000_000) -> list[Count]:
    """Static value counts of one DMA day file."""
    scratch = duckdb.connect(config=duckdb_config())
    try:
        scratch.execute(
            "CREATE TABLE day_static (mmsi BIGINT, field VARCHAR, value VARCHAR, n BIGINT)"
        )
        columns = ", ".join(f"'{c}': 'VARCHAR'" for c in _all_columns())
        for chunk in dma_chunks(zip_path, chunk_lines, tmp_dir):
            scratch.execute(
                f"""
                CREATE OR REPLACE TEMP TABLE raw AS
                SELECT "Type of mobile" AS mobile, TRY_CAST(MMSI AS BIGINT) AS mmsi,
                       "Ship type" AS ship_type, "IMO" AS imo_txt, "Callsign" AS callsign_txt,
                       "Name" AS name_txt, "Width" AS width_txt, "Length" AS length_txt,
                       "Draught" AS draught_txt
                FROM read_csv(?, header = true, all_varchar = true, ignore_errors = true,
                              columns = {{{columns}}})
                """,
                [str(chunk)],
            )
            scratch.execute(DMA_STATIC_SQL)
        return [
            (mmsi, field, value, n, day)
            for mmsi, field, value, n in scratch.execute(
                "SELECT mmsi, field, value, sum(n) FROM day_static GROUP BY ALL"
            ).fetchall()
        ]
    finally:
        scratch.close()


def majority(counts: Iterable[Count]) -> dict[int, dict]:
    """Per MMSI: the most frequent value of every field (ties: smallest value), first day."""
    totals: dict[tuple[int, str, str], int] = {}
    first: dict[int, date] = {}
    for mmsi, field, value, n, day in counts:
        totals[(mmsi, field, value)] = totals.get((mmsi, field, value), 0) + n
        first[mmsi] = min(first.get(mmsi, day), day)
    best: dict[int, dict] = {}
    for (mmsi, field, value), n in totals.items():
        current = best.setdefault(mmsi, {"first_day": first[mmsi]}).get(field)
        if current is None or n > current[1] or (n == current[1] and value < current[0]):
            best[mmsi][field] = (value, n)
    return {mmsi: {k: v[0] if isinstance(v, tuple) else v for k, v in fields.items()}
            for mmsi, fields in best.items()}


def _number(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def vessel_rows(best: dict[int, dict], source: str) -> tuple[list[tuple], dict[int, str]]:
    """``vessels`` rows for the majority values, and the MMSIs left out with the reason."""
    rows, excluded = [], {}
    for mmsi, fields in sorted(best.items()):
        text_type = fields.get("ship_type")
        code = DMA_SHIP_TYPES.get(text_type) if text_type else None
        if code is None and fields.get("ais_ship_type"):
            code = int(fields["ais_ship_type"])
        reason = exclusion_reason(mmsi=mmsi) or exclusion_reason(ship_type=text_type) or (
            exclusion_reason(ship_type=code) if code is not None else None)
        if reason:
            excluded[mmsi] = reason
            continue
        length, beam = _number(fields.get("length")), _number(fields.get("width"))
        imo = int(fields["imo"]) if fields.get("imo") else None
        rows.append((
            mmsi, imo, fields.get("name"), fields.get("callsign"), flag_iso2(mmsi), code,
            ais_category(code) if code is not None else None,
            infer_glec_vessel_class(code, length, beam) if code is not None else None,
            length, beam, _number(fields.get("draught")), PROVENANCE[source],
            datetime.combine(fields["first_day"], datetime.min.time()),
        ))
    return rows, excluded


VESSEL_COLUMNS = {
    "mmsi": "BIGINT", "imo": "BIGINT", "name": "VARCHAR", "callsign": "VARCHAR",
    "flag_iso2": "VARCHAR", "ais_ship_type": "INTEGER", "vessel_category": "VARCHAR",
    "glec_vessel_class": "VARCHAR", "length_m": "DOUBLE", "beam_m": "DOUBLE",
    "draught_m": "DOUBLE", "data_sources": "VARCHAR", "first_seen_at": "TIMESTAMP",
}


def insert_missing_vessels(db: duckdb.DuckDBPyConnection, rows: list[tuple]) -> int:
    """Write the rows of MMSIs that have no ``vessels`` row (and are not blocklisted)."""
    bulk_temp_table(db, "harvested", VESSEL_COLUMNS, rows)
    names = ", ".join(VESSEL_COLUMNS)
    try:
        return db.execute(
            f"INSERT INTO vessels ({names}) SELECT {names} FROM harvested h "
            "WHERE h.mmsi NOT IN (SELECT mmsi FROM vessels) "
            "AND h.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)"
        ).fetchone()[0]
    finally:
        db.execute("DROP TABLE IF EXISTS harvested")


def counts_from_staging(stage: duckdb.DuckDBPyConnection, source: str) -> list[Count]:
    """The static counts a backfill staging database collected."""
    return [
        (mmsi, field, value, n, day)
        for mmsi, field, value, n, day in stage.execute(
            "SELECT mmsi, field, value, sum(n), min(day) FROM staged_static WHERE source = ? "
            "GROUP BY mmsi, field, value", [source],
        ).fetchall()
    ]


def backfilled_days(db: duckdb.DuckDBPyConnection, source: str, start: date,
                    end: date) -> list[date]:
    return [row[0] for row in db.execute(
        "SELECT day FROM port_call_backfill_days WHERE source = ? AND day BETWEEN ? AND ? "
        "ORDER BY day", [source, start, end],
    ).fetchall()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path,
                        help="the hot buffer (a copy with --dry-run; the API must be stopped "
                             "otherwise)")
    parser.add_argument("--from-day", required=True, type=date.fromisoformat)
    parser.add_argument("--to-day", required=True, type=date.fromisoformat)
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--dry-run", action="store_true", help="count only, write nothing")
    args = parser.parse_args()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(args.database), read_only=True, config=duckdb_config()) as db:
        days = backfilled_days(db, "dma_ais", args.from_day, args.to_day)
        known = {row[0] for row in db.execute("SELECT mmsi FROM vessels").fetchall()}
    counts: list[Count] = []
    for day in days:
        zip_path = args.work_dir / f"aisdk-{day}.zip"
        try:
            with urllib.request.urlopen(f"http://aisdata.ais.dk/aisdk-{day}.zip",
                                        timeout=60) as src, open(zip_path, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            counts += harvest_dma_zip(zip_path, args.work_dir, day)
        finally:
            zip_path.unlink(missing_ok=True)
    rows, excluded = vessel_rows(majority(counts), "dma_ais")
    new = [row for row in rows if row[0] not in known]
    result = {"days": len(days), "vessels_harvested": len(rows), "excluded": len(excluded),
              "new_vessel_rows": len(new), "with_name": sum(1 for r in new if r[2]),
              "with_imo": sum(1 for r in new if r[1]), "with_type": sum(1 for r in new if r[5])}
    if not args.dry_run:
        from app.config import Settings
        from app.db.writer import BatchWriter

        settings = Settings().model_copy(update={"duckdb_path": args.database})
        writer = BatchWriter.open(settings)
        try:
            result["inserted"] = writer.serialized(lambda db: insert_missing_vessels(db, new))
        finally:
            writer.db.close()
    print(json.dumps(result))


if __name__ == "__main__":
    main()
