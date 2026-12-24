"""Load a public EU THETIS-MRV annual workbook into the local registry."""

import argparse
import logging
import re
import unicodedata
from math import isfinite
from pathlib import Path

from openpyxl import load_workbook

from app.config import Settings
from app.db.lake_flusher import MRV_QUERY, LakeFlusher
from app.db.writer import BatchWriter
from app.schemas import VesselEmissionsMRV

logger = logging.getLogger(__name__)
MISSING = {"", "n a", "na", "division by zero", "div 0", "not applicable"}
HEADERS = {
    "imo": r"^(?:ship )?imo number$",
    "year": r"^reporting (?:period|year)$",
    "mrv_ship_type": r"^ship type\b",
    "technical_efficiency_raw": r"^technical efficiency\b",
    "total_fuel_tonnes": r"^total (?:annual )?fuel (?:consumption|consumed)\b",
    "total_co2_tonnes": r"^total (?:annual )?co2 emissions?(?! eq| equivalent)\b",
    "berth": r"^co2 emissions? which occurred within ports .* at berth m tonnes$",
    "total_ch4_tonnes": r"^total (?:annual )?(?:ch4|methane) emissions?\b",
    "total_n2o_tonnes": r"^total (?:annual )?(?:n2o|nitrous oxide) emissions?\b",
    "total_co2eq_tonnes": r"^total (?:annual )?(?:co2\s*(?:eq|equivalent)|ghg) emissions?\b",
    "ets_scope_co2eq_tonnes": (
        r"^(?=.*\bets\b)(?=.*\b(?:co2\s*(?:eq|equivalent)|ghg)\b)"
        r"(?!.*\b(?:deduction|derogation|adjustment)\b)"
        r"|^co2\s*(?:eq|equivalent) emissions? to be reported under directive 2003 87 ec\b"
    ),
    "ttw_kg_co2_per_nm": r"^(?:annual average )?co2 emissions? per distance\b(?! on laden voyages)",
    "time_spent_at_sea_hours": r"^(?:annual |total )?time spent at sea\b(?! through ice)",
}


def normalize(value: object) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def clean(value: object) -> str | None:
    return str(value).strip() if normalize(value) not in MISSING else None


def number(value: object) -> float | None:
    try:
        result = float(value)
    except (ValueError, TypeError):
        return None
    return result if isfinite(result) and result >= 0 else None


def transport_unit(header: str) -> str:
    unit = header.split("transport work", 1)[-1]
    if re.search(r"\bteu\b", unit):
        return "g_co2_per_teu_nm"
    if re.search(r"\btonnes?\b", unit) and "passenger" not in unit:
        return "g_co2_per_m_tonnes_nm"
    return "other"


def read_mrv(
    path: Path, year: int, *, berth: dict[int, float | None] | None = None,
) -> list[VesselEmissionsMRV]:
    book = load_workbook(path, read_only=True, data_only=True)
    records = {}
    try:
        # EMSA also publishes summary sheets. Prefer the full emissions reports.
        sheets = sorted(book.worksheets, key=lambda sheet: "full er" not in sheet.title.casefold())
        for sheet in sheets:
            rows = sheet.values
            for row in rows:
                headers = list(map(normalize, row))
                columns = {
                    field: next(i for i, header in enumerate(headers) if re.search(pattern, header))
                    for field, pattern in HEADERS.items()
                    if any(re.search(pattern, header) for header in headers)
                }
                if {"imo", "mrv_ship_type"} <= columns.keys() and (
                    "total_co2_tonnes" in columns
                    or "ttw_kg_co2_per_nm" in columns
                    or "total_co2eq_tonnes" in columns
                ):
                    break
            else:
                continue

            transport = [
                (i, transport_unit(header))
                for i, header in enumerate(headers)
                if re.match(r"^(?:annual average )?co2 emissions? per transport work\b", header)
                and "on laden voyages" not in header
            ]
            for row in rows:
                values = {field: row[i] for field, i in columns.items()}
                imo = number(values.pop("imo"))
                if imo is None or not imo.is_integer() or not 1_000_000 <= imo <= 9_999_999:
                    continue
                declared_year = number(values.pop("year", None))
                if declared_year is not None and declared_year != year:
                    raise ValueError(f"{path.name} contains reporting year {declared_year:g}")
                at_berth = number(values.pop("berth", None))
                if berth is not None and "berth" in columns:
                    berth[int(imo)] = at_berth
                fields = {
                    field: clean(value)
                    if field in {"mrv_ship_type", "technical_efficiency_raw"}
                    else number(value)
                    for field, value in values.items()
                }
                for i, unit in transport:
                    if (value := number(row[i])) is not None:
                        fields.update(
                            ttw_g_co2_per_transport_work=value,
                            transport_work_unit=unit,
                        )
                        break
                records[int(imo)] = VesselEmissionsMRV(
                    imo=int(imo),
                    reporting_year=year,
                    source_file=path.name,
                    **fields,
                )
            if records:
                return list(records.values())
    finally:
        book.close()
    raise ValueError(f"No annual vessel emissions records with an IMO Number header in {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--year", type=int, required=True)
    args = parser.parse_args()
    settings = Settings()
    berth = {}
    records = read_mrv(args.file, args.year, berth=berth)
    writer = BatchWriter.open(settings)
    try:
        writer.write_mrv(records, berth=berth)
        LakeFlusher(writer, settings).export(
            "thetis_mrv", "reference/thetis_mrv.parquet", MRV_QUERY
        )
    finally:
        writer.db.close()
    print(f"Imported {len(records)} verified vessel records for {args.year}")


if __name__ == "__main__":
    main()
