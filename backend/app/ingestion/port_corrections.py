"""Hand corrections to the port registry, kept with their evidence.

They are applied to every seed (``ports_seeder.load_ports``) and, once per startup, to the
registry already in DuckDB (``correct_registry``), so a reseed cannot undo them. A correction
moves a port's reference point and geofence to where ships actually berth. It can also absorb
a duplicate row that the WPI/UN/LOCODE name match missed; the duplicate is deleted from DuckDB
only while no port call, voyage, stay or vessel state refers to it.
"""

import logging
from dataclasses import dataclass

from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.schemas import Port

logger = logging.getLogger(__name__)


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


def apply_corrections(ports: list[Port]) -> list[Port]:
    by_id = {port.port_id: port for port in ports}
    for correction in CORRECTIONS:
        if (port := by_id.get(correction.port_id)) is None:
            continue
        absorbed = [by_id.pop(other) for other in correction.absorbs if other in by_id]
        by_id[correction.port_id] = _corrected(port, correction, absorbed)
    return sorted(by_id.values(), key=lambda port: port.port_id)


def correct_registry(writer: BatchWriter) -> None:
    """Apply CORRECTIONS to the ports table; a no-op once applied."""
    for correction in CORRECTIONS:
        ids = [correction.port_id, *correction.absorbs]
        rows = {row["port_id"]: Port.model_validate(row) for row in read_rows(
            writer.db, "SELECT * FROM ports WHERE port_id IN (SELECT unnest(?::VARCHAR[]))", [ids]
        )}
        if (port := rows.get(correction.port_id)) is None:
            continue
        absorbed = [rows[other] for other in correction.absorbs if other in rows]
        fixed = _corrected(port, correction, absorbed)
        if fixed.model_dump(exclude={"updated_at"}) != port.model_dump(exclude={"updated_at"}):
            writer.write_ports([fixed])
            logger.warning(
                "Port registry: %s moved to %.4f, %.4f with a %g m geofence",
                fixed.port_id, fixed.latitude, fixed.longitude, fixed.geofence_radius_m,
            )
        tables = {row["table_name"] for row in read_rows(
            writer.db, "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'main'")}
        for other in absorbed:
            used = any(read_rows(writer.db, f"SELECT 1 FROM {table} WHERE {column} = ? LIMIT 1",
                                 [other.port_id])
                       for table, column in REFERENCES if table in tables)
            if used:
                logger.warning("Port registry: %s kept, it is still referenced", other.port_id)
                continue
            writer.serialized(lambda db, pid=other.port_id: db.execute(
                "DELETE FROM ports WHERE port_id = ?", [pid]))
            logger.warning("Port registry: %s merged into %s", other.port_id, fixed.port_id)
