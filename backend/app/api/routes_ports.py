from asyncio import to_thread
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.api.routes_vessels import _bbox
from app.db.connection import read_rows
from app.ingestion.port_corrections import inferred_for
from app.schemas import Port, PortCall

router = APIRouter(prefix="/api/ports")


class PortInference(BaseModel):
    """A value filled in from AIS berth stays, not taken from UN/LOCODE or WPI."""

    kind: Literal["reference", "terminal"]
    zone: str
    latitude: float
    longitude: float
    radius_m: float
    registry_latitude: float | None = None  # where UN/LOCODE or WPI put a moved port
    registry_longitude: float | None = None
    registry_radius_m: float | None = None
    stays: int
    ships: int
    first_day: str
    last_day: str


class PortSummary(Port):
    berthed_vessel_count: int = Field(ge=0)
    inferred: list[PortInference] = []
    # The main port this terminal-level port belongs to (app/ingestion/port_parents.py); 'hand'
    # links are checked by hand, 'inferred' ones are not registry data.
    parent_port_id: str | None = None
    parent_name: str | None = None
    parent_link: Literal["hand", "inferred"] | None = None
    terminal_count: int = Field(default=0, ge=0)


def _inferences(port_id: str) -> list[PortInference]:
    found = []
    for zone in inferred_for(port_id):
        registry = zone["from"] or {}
        found.append(PortInference(
            kind=zone["kind"], zone=zone["zone"], latitude=zone["latitude"],
            longitude=zone["longitude"], radius_m=zone["radius_m"],
            registry_latitude=registry.get("latitude"),
            registry_longitude=registry.get("longitude"),
            registry_radius_m=registry.get("radius_m"),
            **{key: zone["evidence"][key] for key in ("stays", "ships", "first_day", "last_day")},
        ))
    return found


class PortCallResponse(PortCall):
    port_name: str | None = None  # the terminal, when the call was at one of the port's terminals
    parent_port_id: str | None = None


# The map asks for at most 500 ports per view. When more lie in the view, ports with port calls in
# the last ACTIVITY_DAYS come first, then larger WPI harbours (L, M, S, V), then the rest by name.
ACTIVITY_DAYS = 30


@router.get("")
async def list_ports(
    request: Request,
    bbox: str | None = None,
    search: str = "",
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
) -> list[PortSummary]:
    west, south, east, north = _bbox(bbox) if bbox is not None else (-180, -90, 180, 90)
    term = search.strip().lower()
    recent = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=ACTIVITY_DAYS)
    rows = await to_thread(
        read_rows,
        request.app.state.store.writer.db,
        """
        WITH activity AS (
            SELECT port_id, count(*) AS recent_calls FROM port_calls
            WHERE arrival_ts >= ? GROUP BY port_id
        )
        SELECT p.*,
            (SELECT count(DISTINCT mmsi) FROM port_calls c
             WHERE (c.port_id = p.port_id OR c.port_id = ('WPI:' || p.wpi_number)
                    AND p.port_id NOT LIKE 'WPI:%') AND c.departure_ts IS NULL
               AND c.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
               AND c.detection_source IN ('LOCAL_GEOFENCE', 'DIGITRAFFIC')) AS berthed_vessel_count,
            pp.parent_port_id, parent.name AS parent_name, pp.link AS parent_link,
            (SELECT count(*) FROM port_parents t WHERE t.parent_port_id = p.port_id)
                AS terminal_count
        FROM ports p LEFT JOIN activity a USING (port_id)
        LEFT JOIN port_parents pp USING (port_id)
        LEFT JOIN ports parent ON parent.port_id = pp.parent_port_id
        WHERE p.latitude BETWEEN ? AND ?
          AND NOT (p.port_id LIKE 'WPI:%' AND EXISTS (
              SELECT 1 FROM ports m WHERE m.wpi_number = p.wpi_number
                AND m.port_id NOT LIKE 'WPI:%'))  -- merged duplicates, kept for references
          AND CASE WHEN ? THEN p.longitude BETWEEN ? AND ? ELSE p.longitude >= ? OR p.longitude <= ?
              END
          AND (contains(lower(p.name), ?) OR contains(lower(coalesce(p.unlocode, '')), ?))
        ORDER BY coalesce(a.recent_calls, 0) DESC,
            CASE p.harbor_size WHEN 'L' THEN 0 WHEN 'M' THEN 1 WHEN 'S' THEN 2
                WHEN 'V' THEN 3 ELSE 4 END,
            p.name, p.port_id
        LIMIT ?
        """,
        [recent, south, north, west <= east, west, east, west, east, term, term, limit],
    )
    return [PortSummary.model_validate(row | {"inferred": _inferences(row["port_id"])})
            for row in rows]


@router.get("/{port_id}/calls")
async def list_port_calls(
    request: Request,
    port_id: str,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[PortCallResponse]:
    db = request.app.state.store.writer.db
    if not await to_thread(read_rows, db, "SELECT 1 FROM ports WHERE port_id = ?", [port_id]):
        raise HTTPException(404, "Port not found")
    rows = await to_thread(
        read_rows,
        db,
        """
        SELECT c.*, t.name AS port_name, coalesce(pp.parent_port_id, c.port_id) AS parent_port_id
        FROM port_calls c JOIN ports t ON t.port_id = c.port_id
        LEFT JOIN port_call_parents pp USING (call_id)
        WHERE (c.port_id = ? OR pp.parent_port_id = ? OR c.port_id IN (
                   SELECT 'WPI:' || wpi_number FROM ports WHERE port_id = ?
                   AND port_id NOT LIKE 'WPI:%'))
          AND c.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
          AND c.detection_source IN ('LOCAL_GEOFENCE', 'DIGITRAFFIC', 'HK_MARDEP')
        ORDER BY (c.departure_ts IS NULL) DESC, c.arrival_ts DESC, c.call_id
        LIMIT ?
        """,
        [port_id, port_id, port_id, limit],
    )
    return [PortCallResponse.model_validate(row) for row in rows]
