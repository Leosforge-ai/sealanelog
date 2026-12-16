import asyncio
import re
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError, model_validator

from app.engines.recognition import ais_category
from app.schemas import Latitude, Longitude, VesselLatestState
from app.state.live_store import LiveStore

router = APIRouter()
MAX_VESSELS = 5_000
TICK_SECONDS = 1.0
# A vessel unheard for longer than this is left off the live map: it has left receiver
# coverage or switched AIS off, and its last position says less with every hour. Search and
# the vessel panel still find it. Vessels last seen at anchor, moored or stopped barely move
# while unheard, so they stay longer. The map fades vessels after 3 hours (frontend).
HIDE_MOVING_AFTER = timedelta(hours=24)
HIDE_STATIONARY_AFTER = timedelta(days=7)
STATIONARY_SOG_KN = 0.5
HELD_NAV_STATUS = (1, 5)  # at anchor, moored


def shown(point: VesselLatestState, now: datetime) -> bool:
    stationary = (
        point.nav_status in HELD_NAV_STATUS
        or point.port_state == "BERTHED"
        or (point.sog_knots is not None and point.sog_knots <= STATIONARY_SOG_KN)
    )
    return now - point.ts <= (HIDE_STATIONARY_AFTER if stationary else HIDE_MOVING_AFTER)


class Subscription(BaseModel):
    action: Literal["subscribe"]
    bbox: tuple[Longitude, Latitude, Longitude, Latitude]
    categories: set[Annotated[str, Field(min_length=1, max_length=32)]] | None = Field(
        default=None, max_length=32
    )

    @model_validator(mode="after")
    def ordered_latitudes(self):
        if self.bbox[1] > self.bbox[3]:
            raise ValueError("bbox south must be less than or equal to north")
        return self


def viewport(store: LiveStore, sub: Subscription) -> dict[int, dict]:
    west, south, east, north = sub.bbox
    results = {}
    if sub.categories == set():
        return results

    now = store.now()
    for mmsi, point in store.latest.items():
        if mmsi in store.privacy.blocked or not shown(point, now):
            continue
        latitude, longitude = point.latitude, point.longitude
        if not south <= latitude <= north:
            continue
        if west <= east:
            if not west <= longitude <= east:
                continue
        elif east < longitude < west:  # Viewport crosses the antimeridian.
            continue

        vessel = store.vessels.get(mmsi)
        category = (
            vessel.vessel_category or ais_category(vessel.ais_ship_type)
            if vessel
            else "Other"
        )
        if sub.categories is not None and category not in sub.categories:
            continue
        results[mmsi] = {
            "mmsi": mmsi,
            "latitude": round(latitude, 6),
            "longitude": round(longitude, 6),
            "sog": point.sog_knots,
            "cog": point.cog_deg,
            "heading": point.heading_deg,
            "nav_status": point.nav_status,
            "ts": point.ts.isoformat(),
            "category": category,
            "name": vessel.name if vessel else None,
            "imo": vessel.imo if vessel else None,
            "flag_iso2": vessel.flag_iso2 if vessel else None,
            "glec_vessel_class": vessel.glec_vessel_class if vessel else None,
            "port_state": point.port_state,
            "current_port_id": point.current_port_id,
            "sanctioned": vessel.sanctioned if vessel else False,
            "live_ttw_kg_co2_hr": point.live_ttw_kg_co2_hr,
            "live_ttw_kg_co2_nm": point.live_ttw_kg_co2_nm,
            "emissions_basis": point.emissions_basis,
            **store.stay(mmsi),
        }
        if len(results) == MAX_VESSELS:
            break

    return results


def delta(current: dict[int, dict], previous: dict[int, dict] | None) -> dict:
    if previous is not None:
        updates = [record for mmsi, record in current.items() if previous.get(mmsi) != record]
        removals = list(previous.keys() - current.keys())
        if len(updates) + len(removals) <= MAX_VESSELS:
            return {"type": "delta", "upserts": updates, "removed": removals}
    return {"type": "snapshot", "upserts": list(current.values()), "removed": []}


@router.websocket("/ws/live")
async def live(websocket: WebSocket) -> None:
    origin = websocket.headers.get("origin")
    settings = websocket.app.state.settings
    allowed = {value.strip() for value in settings.cors_origins.split(",")}
    if origin and not (
        "*" in allowed
        or origin in allowed
        or (settings.cors_origin_regex and re.fullmatch(settings.cors_origin_regex, origin))
    ):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    store = websocket.app.state.store
    loop = asyncio.get_running_loop()
    subscription = None
    previous = None
    next_tick = loop.time() + TICK_SECONDS
    try:
        while True:
            if loop.time() >= next_tick:
                if subscription is not None:
                    current = viewport(store, subscription)
                    await websocket.send_json(delta(current, previous))
                    previous = current
                next_tick = loop.time() + TICK_SECONDS

            try:
                async with asyncio.timeout_at(next_tick):
                    message = await websocket.receive()
            except TimeoutError:
                continue
            if message["type"] == "websocket.disconnect":
                return
            raw = message.get("text")
            if raw is None or len(raw) > 4096:
                await websocket.close(code=1008)
                return
            try:
                subscription = Subscription.model_validate_json(raw)
            except ValidationError:
                await websocket.close(code=1008)
                return
    except WebSocketDisconnect:
        return
