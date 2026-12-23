"""Build the port registry from NGA WPI and the extracted UNECE code-list CSVs."""

import argparse
import csv
import logging
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from io import StringIO
from pathlib import Path
from time import sleep
from unicodedata import normalize

import httpx
from pydantic import TypeAdapter

from app.config import ROOT, Settings
from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.geo import distance_m
from app.ingestion.port_corrections import apply_corrections
from app.schemas import Port

logger = logging.getLogger(__name__)
WPI_URL = (
    "https://msi.nga.mil/api/publications/download"
    "?type=view&key=16920959/SFH00000/UpdatedPub150.csv"
)
WPI_FILE = ROOT / "data/UpdatedPub150.csv"
SAMPLE_DIR = ROOT / "backend/tests/fixtures/ports"
RADIUS_M = {"L": 8000, "M": 5000, "S": 3000, "V": 2000}
HARBOR_SIZES = {"LARGE": "L", "MEDIUM": "M", "SMALL": "S", "VERY SMALL": "V"}
LOCODE = re.compile(r"[A-Z]{2}[A-Z2-9]{3}")
COUNTRY = re.compile(r"[A-Z]{2}")
COORDINATES = re.compile(r"(\d{2})(\d{2})([NS])\s*(\d{3})(\d{2})([EW])")
LOCODE_COLUMNS = (
    "change",
    "country",
    "location",
    "name",
    "namewodiacritics",
    "subdiv",
    "function",
    "status",
    "date",
    "iata",
    "coordinates",
    "remarks",
)


def normalized_name(text: str) -> str:
    return "".join(char for char in normalize("NFKD", text).casefold() if char.isalnum())


def _decode(contents: bytes) -> str:
    try:
        return contents.decode("utf-8-sig")
    except UnicodeDecodeError:
        return contents.decode("latin-1")


def _wpi_number(value: str) -> int:
    """Parse a WPI number, accepting integral decimals such as "8225.0"."""
    try:
        number = Decimal((value or "").strip())
    except InvalidOperation:
        raise ValueError("invalid WPI number") from None
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError("non-integral WPI number")
    return int(number)


def _make_port(port_id: str, *, name: str, country_code: str, **fields) -> Port:
    if not name or not COUNTRY.fullmatch(country_code):
        raise ValueError("missing name or unresolved country code")
    return Port(port_id=port_id, name=name, country_code=country_code, **fields)


def _parse_wpi(text: str, country_names: dict[str, str]) -> list[Port]:
    reader = csv.DictReader(StringIO(text))
    aliases = {
        "wpinumber": "worldportindexnumber",
        "mainport": "mainportname",
        "harborsiz": "harborsize",
        "harbortyp": "harbortype",
        "maxvesseld": "maximumvesseldraftm",
    }
    reader.fieldnames = [
        aliases.get(key, key) for key in map(normalized_name, reader.fieldnames or [])
    ]
    required = {"worldportindexnumber", "countrycode", "mainportname", "latitude", "longitude"}
    if not required.issubset(reader.fieldnames):
        raise ValueError("WPI CSV is missing port number, country, name, or coordinate columns")
    rows = list(reader)
    countries = defaultdict(Counter)
    for row in rows:
        locode = "".join((row.get("unlocode") or "").upper().split())
        if LOCODE.fullmatch(locode):
            countries[normalized_name(row.get("countrycode") or "")][locode[:2]] += 1
    inferred = {}
    for name, codes in countries.items():
        (code, count), *rest = codes.most_common(2)
        # A stray mislabelled row must not hide a country; require a clear majority.
        if not rest or count > 2 * rest[0][1]:
            inferred[name] = code

    ports = {}
    for number, row in enumerate(rows, start=2):
        try:
            wpi_number = _wpi_number(row["worldportindexnumber"])
            if wpi_number <= 0 or wpi_number in ports:
                raise ValueError("invalid or duplicate WPI number")
            label = (row["countrycode"] or "").strip().upper()
            country_key = normalized_name(label)
            code = label if COUNTRY.fullmatch(label) else country_names.get(country_key)
            if code is None:
                code = inferred.get(country_key, "")
            label = (row.get("harborsize") or "").strip().upper()
            size = HARBOR_SIZES.get(label, label)
            draft = float((row.get("maximumvesseldraftm") or "").strip() or 0)
            if draft < 0:
                raise ValueError("negative maximum vessel draft")
            ports[wpi_number] = _make_port(
                f"WPI:{wpi_number}",
                wpi_number=wpi_number,
                name=(row["mainportname"] or "").strip(),
                country_code=code,
                latitude=row["latitude"],
                longitude=row["longitude"],
                harbor_size=size if size in RADIUS_M else None,
                harbor_type=(row.get("harbortype") or "").strip() or None,
                max_vessel_draft_m=draft or None,
                geofence_radius_m=RADIUS_M.get(size, 2000),
                source="WPI",
            )
        except ValueError as exc:
            logger.warning("WPI dead letter at CSV row %d: %s", number, exc)
    if not ports:
        raise ValueError("WPI CSV contains no valid ports")
    return list(ports.values())


def _parse_locode(path: Path, country_names: dict[str, str]) -> list[Port]:
    text = _decode(path.read_bytes())
    reader = csv.reader(StringIO(text))
    first = next(reader, ())
    if not first:
        raise ValueError(f"{path} is an empty UN/LOCODE CSV")
    columns = tuple(map(normalized_name, first))
    if "function" not in columns or "coordinates" not in columns:
        columns = LOCODE_COLUMNS
        reader = csv.reader(StringIO(text))
    if "code" in columns and "location" not in columns:
        columns = tuple("location" if column == "code" else column for column in columns)
    ports = []
    for values in reader:
        row = dict(zip(columns, map(str.strip, values)))
        label = row.get("name", "")
        country = row.get("country", "").upper()
        location = row.get("location", "").upper()
        if not location and COUNTRY.fullmatch(country) and label:
            country_names[normalized_name(label)] = country
        if "1" not in row.get("function", "") or not row.get("coordinates"):
            continue
        try:
            locode = country + location
            match = COORDINATES.fullmatch(row["coordinates"].upper())
            if not LOCODE.fullmatch(locode) or not match:
                raise ValueError("invalid UN/LOCODE or coordinates")
            lat, lat_min, ns, lon, lon_min, ew = match.groups()
            if int(lat_min) >= 60 or int(lon_min) >= 60:
                raise ValueError("coordinate minutes outside range")
            ports.append(
                _make_port(
                    f"UN:{locode}",
                    unlocode=locode,
                    name=label or row.get("namewodiacritics", ""),
                    country_code=country,
                    latitude=(int(lat) + int(lat_min) / 60) * (-1 if ns == "S" else 1),
                    longitude=(int(lon) + int(lon_min) / 60) * (-1 if ew == "W" else 1),
                    geofence_radius_m=2000,
                    source="UNLOCODE",
                )
            )
        except ValueError as exc:
            logger.warning(
                "UN/LOCODE dead letter in %s at CSV row %d: %s", path, reader.line_num, exc
            )
    return ports


def merge_ports(wpi: list[Port], locodes: list[Port]) -> list[Port]:
    by_country = defaultdict(list)
    by_code = {port.port_id: port for port in locodes}
    for port in by_code.values():
        by_country[port.country_code].append((port, normalized_name(port.name)))

    candidates = []
    for port in wpi:
        wpi_name = normalized_name(port.name)
        for locode, locode_name in by_country[port.country_code]:
            if abs(port.latitude - locode.latitude) > 0.135:
                continue
            meters = distance_m(port, locode)
            if meters < 15_000:
                similarity = SequenceMatcher(None, wpi_name, locode_name).ratio()
                if similarity > 0.75:
                    candidates.append((-similarity, meters, port.port_id, locode.port_id))

    merged = {port.port_id: port for port in wpi}
    for _, _, wpi_id, un_id in sorted(candidates):
        if wpi_id in merged and un_id in by_code:
            port = merged.pop(wpi_id)
            locode = by_code.pop(un_id)
            merged[un_id] = port.model_copy(
                update={"port_id": un_id, "unlocode": locode.unlocode, "source": "WPI+UNLOCODE"}
            )
    return sorted([*merged.values(), *by_code.values()], key=lambda port: port.port_id)


def _download_wpi(url: str, country_names: dict[str, str]) -> list[Port]:
    with httpx.Client(timeout=15, follow_redirects=True) as client:
        for attempt in range(3):
            try:
                response = client.get(url)
                response.raise_for_status()
                return _parse_wpi(_decode(response.content), country_names)
            except httpx.HTTPError:
                if attempt == 2:
                    raise
                sleep(2**attempt)
    raise AssertionError("unreachable")


def load_ports(
    locode_files: list[Path], *, wpi_file: Path | None = None, wpi_url: str = WPI_URL
) -> list[Port]:
    country_names: dict[str, str] = {}
    locodes = [port for path in locode_files for port in _parse_locode(path, country_names)]
    if not locodes:
        raise ValueError("UN/LOCODE inputs contain no valid seaports")
    if wpi_file is not None:
        wpi = _parse_wpi(_decode(wpi_file.read_bytes()), country_names)
    else:
        try:
            wpi = _download_wpi(wpi_url, country_names)
        except (httpx.HTTPError, ValueError, csv.Error) as exc:
            logger.warning("NGA WPI download unavailable: %s", exc)
            if WPI_FILE.is_file():
                logger.info("Using local WPI CSV %s", WPI_FILE)
                wpi = _parse_wpi(_decode(WPI_FILE.read_bytes()), country_names)
            else:
                logger.warning("Local WPI CSV absent at %s; using UN/LOCODE only", WPI_FILE)
                wpi = []
    return apply_corrections(merge_ports(wpi, locodes))


def seed_sample_if_empty(writer: BatchWriter) -> None:
    if read_rows(writer.db, "SELECT 1 FROM ports LIMIT 1"):
        return
    ports = load_ports([SAMPLE_DIR / "locode.csv"], wpi_file=SAMPLE_DIR / "wpi.csv")
    writer.write_ports([port.model_copy(update={"source": "SAMPLE"}) for port in ports])
    logger.info("Seeded %d offline sample ports into the empty registry", len(ports))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wpi-file", type=Path)
    parser.add_argument("--wpi-url", default=WPI_URL)
    parser.add_argument("--write", action="store_true", help="Upsert ports into the hot buffer")
    parser.add_argument(
        "--locode", type=Path, nargs="+", required=True, help="Extracted code lists"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        ports = load_ports(args.locode, wpi_file=args.wpi_file, wpi_url=args.wpi_url)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Port seed failed: {exc}\n")
    if args.write:
        writer = BatchWriter.open(Settings())
        try:
            writer.write_ports(ports)
        finally:
            writer.db.close()
        logger.info("Wrote %d ports to DuckDB", len(ports))
    else:
        print(TypeAdapter(list[Port]).dump_json(ports).decode())


if __name__ == "__main__":
    main()
