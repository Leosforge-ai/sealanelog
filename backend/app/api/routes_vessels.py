from asyncio import to_thread
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import TypeAdapter, ValidationError

from app.db.connection import read_rows
from app.db.legs import vessel_legs
from app.engines.track_window import WindowError, resolve_window, windowed_track
from app.schemas import (
    Latitude,
    Longitude,
    PortCall,
    VesselAnomaly,
    VesselEmissionsMRV,
    VesselStatic,
    as_utc,
)

router = APIRouter(prefix="/api/vessels")
bbox_adapter = TypeAdapter(tuple[Longitude, Latitude, Longitude, Latitude])


def _bbox(raw: str) -> tuple[float, float, float, float]:
    try:
        west, south, east, north = bbox_adapter.validate_python(raw.split(","))
    except ValidationError:
        raise HTTPException(422, "bbox must be minLon,minLat,maxLon,maxLat") from None
    if south > north:
        raise HTTPException(422, "bbox minLat must be less than or equal to maxLat")
    return west, south, east, north


@router.get("")
async def list_vessels(
    request: Request,
    bbox: str | None = None,
    category: str | None = None,
    search: str | None = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 2000,
) -> list[dict]:
    store = request.app.state.store
    west, south, east, north = _bbox(bbox) if bbox is not None else (-180, -90, 180, 90)
    term = search.strip().casefold() if search else ""
    results = []
    for mmsi, point in store.latest.items():
        if mmsi in store.privacy.blocked:
            continue
        in_longitude = (
            west <= point.longitude <= east
            if west <= east
            else point.longitude >= west or point.longitude <= east
        )
        if not (south <= point.latitude <= north and in_longitude):
            continue
        vessel = store.vessels.get(mmsi)
        if category and (vessel is None or vessel.vessel_category != category):
            continue
        name = vessel.name if vessel else None
        imo = vessel.imo if vessel else None
        if term and not any(
            term in text for text in (str(mmsi), str(imo or ""), (name or "").casefold())
        ):
            continue
        results.append(
            {
                "mmsi": mmsi,
                "imo": imo,
                "name": name,
                "lat": point.latitude,
                "lon": point.longitude,
                "sog": point.sog_knots,
                "cog": point.cog_deg,
                "heading": point.heading_deg,
                "nav_status": point.nav_status,
                "ts": point.ts.isoformat(),
                "category": vessel.vessel_category if vessel else None,
                "glec_vessel_class": vessel.glec_vessel_class if vessel else None,
                "flag_iso2": vessel.flag_iso2 if vessel else None,
                "sanctioned": vessel.sanctioned if vessel else False,
                "port_state": point.port_state,
                "current_port_id": point.current_port_id,
                "live_ttw_kg_co2_hr": point.live_ttw_kg_co2_hr,
                "live_ttw_kg_co2_nm": point.live_ttw_kg_co2_nm,
                "emissions_basis": point.emissions_basis,
                **store.stay(mmsi),
            }
        )
        if len(results) == limit:
            break
    return results


def _history(db, mmsi: int, imo: int | None) -> tuple[list, list, list]:
    calls = read_rows(
        db,
        """
        SELECT c.*, coalesce(p.parent_port_id, c.port_id) AS parent_port_id, p.link AS parent_link
        FROM port_calls c LEFT JOIN port_call_parents p USING (call_id) WHERE c.mmsi = ?
          AND c.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
          AND c.detection_source IN ('LOCAL_GEOFENCE', 'DIGITRAFFIC', 'HK_MARDEP')
        ORDER BY c.arrival_ts DESC LIMIT 20
    """,
        [mmsi],
    )
    port_ids = sorted({row[key] for row in calls for key in ("port_id", "parent_port_id")})
    ports = {
        row["port_id"]: row
        for row in read_rows(
            db,
            "SELECT port_id, name, country_code FROM ports "
            f"WHERE port_id IN ({','.join('?' * len(port_ids))})",
            port_ids,
        )
    } if port_ids else {}
    anomalies = read_rows(
        db,
        """
        SELECT * FROM vessel_anomalies WHERE mmsi = ? ORDER BY detected_ts DESC
    """,
        [mmsi],
    )
    mrv = (
        read_rows(
            db,
            """
        SELECT * FROM vessel_emissions_mrv WHERE imo = ? ORDER BY reporting_year DESC
    """,
            [imo],
        )
        if imo
        else []
    )
    return (
        [
            {
                **PortCall(**row).model_dump(mode="json"),
                "port_name": ports.get(row["port_id"], {}).get("name"),
                "port_country": ports.get(row["port_id"], {}).get("country_code"),
                # The main port a terminal belongs to (app/ingestion/port_parents.py); the
                # terminal itself when it has none.
                "parent_port_id": row["parent_port_id"],
                "parent_port_name": ports.get(row["parent_port_id"], {}).get("name"),
                "parent_link": row["parent_link"],
            }
            for row in calls
        ],
        [VesselAnomaly(**row).model_dump(mode="json") for row in anomalies],
        [VesselEmissionsMRV(**row).model_dump(mode="json") for row in mrv],
    )


@router.get("/{mmsi}")
async def vessel_detail(
    request: Request,
    mmsi: Annotated[int, Path(ge=100_000_000, le=999_999_999)],
    replay: bool = False,
) -> dict:
    store = request.app.state.store
    if replay and request.app.state.replay.active:
        store = request.app.state.replay.store
    vessel = store.vessels.get(mmsi)
    latest = store.latest.get(mmsi)
    if mmsi in store.privacy.blocked or (vessel is None and latest is None):
        raise HTTPException(404, "Vessel not found")
    if vessel is None:
        vessel = VesselStatic(mmsi=mmsi, first_seen_at=latest.ts)
    if latest and mmsi in store.navigation:
        latest = latest.model_copy(update={"destination": store.navigation[mmsi][0]})
    track = [
        [
            point.longitude,
            point.latitude,
            point.ts.isoformat().replace("+00:00", "Z"),
            point.sog_knots,
        ]
        for point in store.track(mmsi)
    ]
    # The same track as the map draws it: jumps dropped, each stay at its centre.
    cleaned = [
        [point.longitude, point.latitude, point.ts.isoformat().replace("+00:00", "Z"),
         point.sog_knots]
        for point in store.cleaned_track(mmsi)
    ]  # fmt: skip
    calls, anomalies, mrv = await to_thread(_history, store.writer.db, mmsi, vessel.imo)
    live_fields = {"live_ttw_kg_co2_hr", "live_ttw_kg_co2_nm", "emissions_basis"}
    return {
        **vessel.model_dump(mode="json"),
        "latest_position": latest.model_dump(mode="json") if latest else None,
        "track": track,
        "cleaned_track": cleaned,
        "port_calls": calls,
        "anomalies": anomalies,
        "emissions": {
            "live_estimate": (
                latest.model_dump(mode="json", include=live_fields)
                if latest and latest.emissions_basis
                else None
            ),
            "verified_mrv": mrv,
        },
    }


@router.get("/{mmsi}/track")
async def vessel_track(
    request: Request,
    mmsi: Annotated[int, Path(ge=100_000_000, le=999_999_999)],
    hours: Annotated[float, Query(gt=0, le=24 * 366 * 100)] = 24,
) -> list[list]:
    state = request.app.state
    if mmsi in state.store.privacy.blocked:
        return []
    start = datetime.now(UTC) - timedelta(hours=hours)
    recent = {
        (point.longitude, point.latitude, point.ts, point.sog_knots)
        for point in state.store.track(mmsi)
        if point.ts >= start
    }
    persisted = await to_thread(
        state.lake.track,
        mmsi,
        start,
        include_lake=hours > state.settings.hot_buffer_retention_hours,
    )
    recent.update((lon, lat, as_utc(ts), sog) for lon, lat, ts, sog in persisted)
    ordered = sorted(recent, key=lambda row: (row[2], row[0], row[1], row[3] or 0))
    return [[lon, lat, ts.isoformat().replace("+00:00", "Z"), sog] for lon, lat, ts, sog in ordered]


def _iso(ts: datetime | None) -> str | None:
    return ts.isoformat().replace("+00:00", "Z") if ts else None


@router.get("/{mmsi}/history")
async def vessel_history(
    request: Request,
    mmsi: Annotated[int, Path(ge=100_000_000, le=999_999_999)],
    hours: Annotated[float | None, Query(gt=0, le=720)] = None,
    start: Annotated[datetime | None, Query(alias="from")] = None,
    end: Annotated[datetime | None, Query(alias="to")] = None,
) -> dict:
    """The track over the last ``hours`` or from ``from`` to ``to`` (ISO 8601), at most the
    last 30 days, cleaned like ``cleaned_track`` and simplified for drawing; see
    ``app.engines.track_window``. The 24 h panel default stays on ``/api/vessels/{mmsi}``."""
    state = request.app.state
    store = state.store
    if mmsi in store.privacy.blocked:
        raise HTTPException(404, "Vessel not found")
    try:
        start, end = resolve_window(datetime.now(UTC), hours=hours, start=start, end=end)
    except WindowError as error:
        raise HTTPException(422, str(error)) from None
    retained = datetime.now(UTC) - timedelta(hours=state.settings.hot_buffer_retention_hours)
    rows = await to_thread(state.lake.history, mmsi, start, end, include_lake=start < retained)
    vessel = store.vessels.get(mmsi)
    summary = await to_thread(
        windowed_track, rows, store.drift_config,
        vessel.length_m if vessel else None, vessel.ais_ship_type if vessel else None,
    )  # fmt: skip
    return {
        "mmsi": mmsi,
        "from": _iso(start),
        "to": _iso(end),
        "positions": summary["positions"],
        "first_ts": _iso(summary["first_ts"]),
        "last_ts": _iso(summary["last_ts"]),
        "distance_km": summary["distance_km"],
        "cleaned_track": [
            [round(lon, 6), round(lat, 6), _iso(ts), None if sog is None else round(sog, 1)]
            for ts, lat, lon, sog in summary["cleaned_track"]
        ],
    }


@router.get("/{mmsi}/legs")
async def vessel_legs_route(
    request: Request,
    mmsi: Annotated[int, Path(ge=100_000_000, le=999_999_999)],
    replay: bool = False,
) -> dict:
    """Legs between port calls, newest first: shifts inside overlapping port areas are labelled
    with the more important port; see ``app.db.legs``."""
    store = request.app.state.store
    if replay and request.app.state.replay.active:
        store = request.app.state.replay.store
    if mmsi in store.privacy.blocked:
        return {"legs": [], "under_way": None}
    return await to_thread(
        vessel_legs, store.writer.db, mmsi, navigation=store.navigation.get(mmsi)
    )
