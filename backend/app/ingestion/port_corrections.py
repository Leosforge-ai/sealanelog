"""Corrections to the port registry, kept with their evidence.

Three kinds, applied to every seed (``ports_seeder.load_ports``) and, once per startup, to the
registry already in DuckDB (``correct_registry``), so a reseed cannot undo them:

- **Duplicates.** A WPI row and a UN/LOCODE row for the same port become one row under the
  UN/LOCODE id, as the seeder merges them (``pair_duplicates``). In DuckDB the WPI row is deleted
  only while no port call, voyage, stay or vessel state refers to it; a referenced one stays for
  those rows but is left out of port-call detection (``active_ports``).
- **Hand corrections** (``CORRECTIONS``): a port moved to where ships berth, with its evidence.
- **Inferred from berth stays** (``port_zones.json``, written by ``app.ingestion.port_berths``):
  a reference point moved to the berths ships use, or terminal zones added to a port. Each one
  carries its evidence, and the API shows it with the port, since it is not registry data.
"""

import json
import logging
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cache
from pathlib import Path
from unicodedata import normalize

from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.engines.port_calls import PortZone
from app.geo import distance_m
from app.schemas import Port

logger = logging.getLogger(__name__)
INFERRED_FILE = Path(__file__).with_name("port_zones.json")


@dataclass(frozen=True)
class Correction:
    port_id: str
    latitude: float
    longitude: float
    geofence_radius_m: float
    absorbs: tuple[str, ...] = ()
    evidence: str = ""


CORRECTIONS = (
    Correction(
        "UN:BRSSA", -12.9709, -38.5164, 3000, absorbs=("WPI:12770",),
        evidence=(
            "UN/LOCODE puts Salvador at 13°00'S 38°29'W, on land in Rio Vermelho, 4.8 km from the "
            "berths. The point is the median of the 42 stationary ships (SOG <= 0.5 kn) Open "
            "Waters last saw in the port of Salvador on 22-23 December 2026, all within 2.5 km. "
            "WPI 12770 'Port De Salvador' is the same port 0.5 km away; its WPI fields are kept."
        ),
    ),
)

# Where a port row can be referenced; an absorbed duplicate is deleted only if none refers to it.
REFERENCES = (
    ("port_calls", "port_id"), ("voyages", "origin_port_id"), ("voyages", "dest_port_id"),
    ("gold_stationary_stays", "port_id"), ("vessel_latest_state", "current_port_id"),
)
WPI_FIELDS = ("wpi_number", "harbor_size", "harbor_type", "max_vessel_draft_m")

# --- duplicates -----------------------------------------------------------------------------

NAME_MATCH_M = 15_000
NAME_SIMILARITY = 0.75
TOKEN_MATCH_M = 5_000
# Words that name the kind of place rather than the place: "Port De Salvador" is "Salvador".
GENERIC_WORDS = frozenset({
    "port", "porto", "puerto", "portu", "harbour", "harbor", "pt", "ko", "of", "the", "de", "da",
    "do", "dos", "das", "del", "la", "le", "el", "les", "los",
})  # fmt: skip


def normalized_name(text: str) -> str:
    return "".join(char for char in normalize("NFKD", text).casefold() if char.isalnum())


def name_tokens(text: str) -> frozenset[str]:
    words = re.split(r"[^a-z0-9]+", normalize("NFKD", text).casefold().encode("ascii", "ignore")
                     .decode())
    return frozenset(word for word in words if word and word not in GENERIC_WORDS)


def tokens_match(a: str, b: str) -> bool:
    """One name's distinctive words all appear in the other, and one of them is a real word:
    'Aratu' and 'Aratu Pt / Candeias', 'Port De Salvador' and 'Salvador'."""
    left, right = name_tokens(a), name_tokens(b)
    shared = left & right
    return bool(shared) and (left <= right or right <= left) and max(map(len, shared)) >= 4


@dataclass(frozen=True)
class DuplicatePair:
    wpi: Port
    locode: Port
    meters: float
    rule: str  # 'name' (similar names within 15 km) or 'tokens' (same words within 5 km)


def pair_duplicates(wpi: list[Port], locodes: list[Port]) -> list[DuplicatePair]:
    """WPI and UN/LOCODE rows that are the same port, each row in at most one pair.

    First the seeder's original rule (names over 0.75 similar within 15 km, most similar first),
    then, among the rows left, the same distinctive name words within 5 km, nearest first.
    """
    by_country: dict[str, list[Port]] = {}
    for port in locodes:
        by_country.setdefault(port.country_code, []).append(port)
    name_candidates, token_candidates = [], []
    for port in wpi:
        wpi_name = normalized_name(port.name)
        for locode in by_country.get(port.country_code, ()):
            if abs(port.latitude - locode.latitude) > 0.135:
                continue
            meters = distance_m(port, locode)
            if meters >= NAME_MATCH_M:
                continue
            similarity = SequenceMatcher(None, wpi_name, normalized_name(locode.name)).ratio()
            if similarity > NAME_SIMILARITY:
                name_candidates.append((-similarity, meters, port.port_id, locode.port_id))
            elif meters <= TOKEN_MATCH_M and tokens_match(port.name, locode.name):
                token_candidates.append((meters, meters, port.port_id, locode.port_id))
    ports = {port.port_id: port for port in [*wpi, *locodes]}
    pairs, used = [], set()
    for rule, candidates in (("name", name_candidates), ("tokens", token_candidates)):
        for _, meters, wpi_id, un_id in sorted(candidates):
            if wpi_id in used or un_id in used:
                continue
            used.update((wpi_id, un_id))
            pairs.append(DuplicatePair(ports[wpi_id], ports[un_id], meters, rule))
    return pairs


def merged_port(wpi: Port, locode: Port, rule: str = "name", choice: dict | None = None) -> Port:
    """The one row a WPI/UN/LOCODE pair becomes: the WPI row under the UN/LOCODE id.

    A pair matched by name words ('Keppel - (East Singapore)', 'Singapore') keeps the UN/LOCODE
    name, and the point of the two around which more port calls were detected (``choice``, from
    ``port_zones.json``; the UN/LOCODE point without one), with the larger of the two radii.
    The seeder's original name rule keeps the WPI point as it always has, unless chosen.
    """
    update = {"port_id": locode.port_id, "unlocode": locode.unlocode, "source": "WPI+UNLOCODE"}
    if rule == "tokens":
        update.update(name=locode.name, latitude=locode.latitude, longitude=locode.longitude,
                      geofence_radius_m=max(wpi.geofence_radius_m, locode.geofence_radius_m))
    if choice and choice["absorbs"] == wpi.port_id:
        update.update(latitude=choice["latitude"], longitude=choice["longitude"],
                      geofence_radius_m=choice["radius_m"])
    return wpi.model_copy(update=update)


def merge_duplicates(ports: list[Port], inferred: Path | dict = INFERRED_FILE) -> list[Port]:
    """The registry as ``merge_registry_duplicates`` leaves it, in memory. ``inferred`` gives
    the merge choices: a file, or the choices themselves by UN/LOCODE port id."""
    choices = inferred if isinstance(inferred, dict) else merge_choices(inferred)
    ports = active_ports(ports)  # a WPI row already merged and kept for its rows pairs no more
    wpi = [p for p in ports if p.port_id.startswith("WPI:") and p.source == "WPI"]
    locodes = [p for p in ports if p.port_id.startswith("UN:") and p.wpi_number is None]
    by_id = {port.port_id: port for port in ports}
    for pair in pair_duplicates(wpi, locodes):
        del by_id[pair.wpi.port_id]
        by_id[pair.locode.port_id] = merged_port(pair.wpi, pair.locode, pair.rule,
                                                 choices.get(pair.locode.port_id))
    return active_ports(sorted(by_id.values(), key=lambda port: port.port_id))


def retired_aliases(ports: list[Port]) -> dict[str, str]:
    """WPI rows merged into another row but kept for the rows referring to them, and that row."""
    merged = {port.wpi_number: port.port_id for port in ports
              if not port.port_id.startswith("WPI:") and port.wpi_number is not None}
    return {port.port_id: merged[port.wpi_number] for port in ports
            if port.port_id.startswith("WPI:") and port.wpi_number in merged}


def active_ports(ports: list[Port]) -> list[Port]:
    """Leave out WPI rows merged into another row that were kept for the rows referring to
    them: their WPI number is on the merged row."""
    merged = {port.wpi_number for port in ports if not port.port_id.startswith("WPI:")}
    return [
        port for port in ports
        if not (port.port_id.startswith("WPI:") and port.wpi_number in merged)
    ]


# --- inferred from berth stays --------------------------------------------------------------


@cache
def _inferred(path: Path) -> dict:
    return json.loads(path.read_text()) if path.is_file() else {}


def reload_inferred() -> None:
    """Read port_zones.json again on next use (it is cached)."""
    _inferred.cache_clear()


def inferred_zones(path: Path = INFERRED_FILE) -> tuple[dict, ...]:
    return tuple(_inferred(path).get("zones", ()))


def merge_choices(path: Path = INFERRED_FILE) -> dict[str, dict]:
    """The point kept for each merged pair, by UN/LOCODE port id (see ``merged_port``)."""
    return {merge["port_id"]: merge for merge in _inferred(path).get("merges", ())}


def terminal_zones(path: Path = INFERRED_FILE) -> list[PortZone]:
    """The extra zones of port areas: inferred terminals, and the registry geofence of a port
    whose point moved, so that no stop there stops making a call."""
    zones = []
    for zone in inferred_zones(path):
        place = zone if zone["kind"] == "terminal" else zone["from"]
        zones.append(PortZone(zone["port_id"], place["latitude"], place["longitude"],
                              place["radius_m"]))
    return zones


def inferred_for(port_id: str, path: Path = INFERRED_FILE) -> list[dict]:
    return [zone for zone in inferred_zones(path) if zone["port_id"] == port_id]


def _same_place(port: Port, place: dict) -> bool:
    return (
        abs(port.latitude - place["latitude"]) < 1e-6
        and abs(port.longitude - place["longitude"]) < 1e-6
        and abs(port.geofence_radius_m - place["radius_m"]) < 1e-3
    )


def _moved(port: Port, path: Path) -> Port:
    """The port at its inferred reference point, if one was inferred from where it is now."""
    for zone in inferred_for(port.port_id, path):
        if zone["kind"] != "reference" or not _same_place(port, zone["from"]):
            continue
        return port.model_copy(update={
            "latitude": zone["latitude"], "longitude": zone["longitude"],
            "geofence_radius_m": zone["radius_m"],
        })
    return port


# --- applying them --------------------------------------------------------------------------


def _corrected(port: Port, correction: Correction, absorbed: list[Port]) -> Port:
    update = {
        "latitude": correction.latitude, "longitude": correction.longitude,
        "geofence_radius_m": correction.geofence_radius_m,
    }
    for other in absorbed:
        update.update({field: getattr(other, field) for field in WPI_FIELDS
                       if getattr(port, field) is None and getattr(other, field) is not None})
        if "WPI" in other.source and "WPI" not in port.source:
            update["source"] = f"WPI+{port.source}"
    return port.model_copy(update=update)


def apply_corrections(ports: list[Port], inferred: Path = INFERRED_FILE) -> list[Port]:
    by_id = {port.port_id: port for port in ports}
    for correction in CORRECTIONS:
        if (port := by_id.get(correction.port_id)) is None:
            continue
        absorbed = [by_id.pop(other) for other in correction.absorbs if other in by_id]
        by_id[correction.port_id] = _corrected(port, correction, absorbed)
    return sorted((_moved(port, inferred) for port in by_id.values()),
                  key=lambda port: port.port_id)


def _referenced(writer: BatchWriter, port_id: str) -> bool:
    tables = {row["table_name"] for row in read_rows(
        writer.db, "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'main'")}
    return any(read_rows(writer.db, f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1",
                         [port_id])
               for table, column in REFERENCES if table in tables)


def _absorb(writer: BatchWriter, other: Port, into: str) -> None:
    if _referenced(writer, other.port_id):
        logger.warning("Port registry: %s kept, it is still referenced", other.port_id)
        return
    writer.serialized(lambda db, pid=other.port_id: db.execute(
        "DELETE FROM ports WHERE port_id = ?", [pid]))
    logger.warning("Port registry: %s merged into %s", other.port_id, into)


def _write_if_changed(writer: BatchWriter, before: Port, after: Port) -> bool:
    if after.model_dump(exclude={"updated_at"}) == before.model_dump(exclude={"updated_at"}):
        return False
    writer.write_ports([after])
    return True


def merge_registry_duplicates(writer: BatchWriter,
                              inferred: Path = INFERRED_FILE) -> list[DuplicatePair]:
    """Merge WPI-only rows into the UN/LOCODE-only rows they duplicate, as a reseed would."""
    choices = merge_choices(inferred)
    # A WPI row already merged and kept for its rows carries the merged row's WPI number.
    rows = [Port.model_validate(row) for row in read_rows(
        writer.db, """SELECT * FROM ports p WHERE ((port_id LIKE 'WPI:%' AND source = 'WPI')
                      OR (port_id LIKE 'UN:%' AND wpi_number IS NULL))
                      AND NOT (port_id LIKE 'WPI:%' AND EXISTS (
                          SELECT 1 FROM ports m WHERE m.wpi_number = p.wpi_number
                            AND m.port_id NOT LIKE 'WPI:%'))""")]
    pairs = pair_duplicates([p for p in rows if p.port_id.startswith("WPI:")],
                            [p for p in rows if p.port_id.startswith("UN:")])
    for pair in pairs:
        merged = merged_port(pair.wpi, pair.locode, pair.rule, choices.get(pair.locode.port_id))
        if _write_if_changed(writer, pair.locode, merged):
            logger.warning("Port registry: %s and %s are one port (%s, %.0f m)",
                           pair.locode.port_id, pair.wpi.port_id, pair.rule, pair.meters)
        _absorb(writer, pair.wpi, pair.locode.port_id)
    return pairs


def correct_registry(writer: BatchWriter, inferred: Path = INFERRED_FILE) -> None:
    """Merge duplicates, then apply CORRECTIONS and the inferred reference points to the ports
    table; a no-op once applied."""
    merge_registry_duplicates(writer, inferred)
    for correction in CORRECTIONS:
        ids = [correction.port_id, *correction.absorbs]
        rows = {row["port_id"]: Port.model_validate(row) for row in read_rows(
            writer.db, "SELECT * FROM ports WHERE port_id IN (SELECT unnest(?::VARCHAR[]))", [ids]
        )}
        if (port := rows.get(correction.port_id)) is None:
            continue
        absorbed = [rows[other] for other in correction.absorbs if other in rows]
        fixed = _corrected(port, correction, absorbed)
        if _write_if_changed(writer, port, fixed):
            logger.warning(
                "Port registry: %s moved to %.4f, %.4f with a %g m geofence",
                fixed.port_id, fixed.latitude, fixed.longitude, fixed.geofence_radius_m,
            )
        for other in absorbed:
            _absorb(writer, other, fixed.port_id)
    ids = sorted({zone["port_id"] for zone in inferred_zones(inferred)
                  if zone["kind"] == "reference"})
    for row in read_rows(
        writer.db, "SELECT * FROM ports WHERE port_id IN (SELECT unnest(?::VARCHAR[]))", [ids]
    ):
        port = Port.model_validate(row)
        if _write_if_changed(writer, port, moved := _moved(port, inferred)):
            logger.warning(
                "Port registry: %s moved to %.4f, %.4f with a %g m geofence (inferred)",
                moved.port_id, moved.latitude, moved.longitude, moved.geofence_radius_m,
            )
