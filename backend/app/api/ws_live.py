import asyncio
import re
from typing import Annotated, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError, model_validator

from app.schemas import Latitude, Longitude
from app.state.live_store import LiveStore

router = APIRouter()
MAX_VESSELS = 5_000
TICK_SECONDS = 1.0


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


AIS_CATEGORIES = {
    **dict.fromkeys(range(70, 80), "Cargo"),
    **dict.fromkeys(range(80, 90), "Tanker"),
    **dict.fromkeys(range(60, 70), "Passenger"),
    **dict.fromkeys(range(40, 50), "HighSpeed"),
    **dict.fromkeys((31, 32, 52), "Tug"),
    **dict.fromkeys((36, 37), "Pleasure"),
    30: "Fishing",
    35: "Military",
}


def viewport(store: LiveStore, sub: Subscription) -> dict[int, dict]:
    west, south, east, north = sub.bbox
    results = {}
    if sub.categories == set():
        return results

    for mmsi, point in store.latest.items():
        latitude, longitude = point.latitude, point.longitude
        if not south <= latitude <= north:
            continue
        if west <= east:
            if not west <= longitude <= east:
                continue
        elif east < longitude < west:  # Viewport crosses the antimeridian.
            continue

        vessel = store.vessels.get(mmsi)
        # shortcut: use AIS codes until recognition populates the registry category.
        category = (
            vessel.vessel_category or AIS_CATEGORIES.get(vessel.ais_ship_type, "Other")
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
            "category": category,
            "name": vessel.name if vessel else None,
            "imo": vessel.imo if vessel else None,
            "sanctioned": vessel.sanctioned if vessel else False,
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
