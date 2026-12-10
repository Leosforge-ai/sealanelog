import asyncio
import json
import logging
import ssl
from datetime import UTC, datetime
from typing import Annotated, Literal

import aiomqtt
import httpx
from pydantic import AliasChoices, Field, TypeAdapter, ValidationError

from app.schemas import AISPosition, MaritimeModel, VesselStatic
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
HOST = "meri.digitraffic.fi"
USER_HEADER = {"Digitraffic-User": "OpenSeaWatch/1.0"}
API_URL = f"https://{HOST}/api/ais/v1/"
TOPICS = [("vessels-v2/+/location", 0), ("vessels-v2/+/metadata", 0)]
PositiveEpoch = Annotated[int, Field(strict=True, gt=0)]
Number = Annotated[float, Field(strict=True)]
Integer = Annotated[int, Field(strict=True)]


class LocationFields(MaritimeModel):
    sog: Number | None = None
    cog: Number | None = None
    heading: Number | None = None
    navStat: Integer | None = None


class MQTTLocation(LocationFields):
    lat: Number
    lon: Number
    time: PositiveEpoch = Field(validation_alias=AliasChoices("time", "timestampExternal"))


class RESTProperties(LocationFields):
    timestampExternal: PositiveEpoch


class Point(MaritimeModel):
    type: Literal["Point"]
    coordinates: tuple[Number, Number]


class Feature(MaritimeModel):
    type: Literal["Feature"]
    mmsi: Integer
    geometry: Point
    properties: RESTProperties


class FeatureCollection(MaritimeModel):
    type: Literal["FeatureCollection"]
    features: list


class Metadata(MaritimeModel):
    timestamp: PositiveEpoch
    name: str | None = None
    callSign: str | None = None
    imo: Integer | None = None
    ship_type: Integer | None = Field(
        default=None, validation_alias=AliasChoices("shipType", "type")
    )
    draught: Annotated[int, Field(strict=True, ge=0)] | None = None
    destination: str | None = None
    eta: Integer | None = None
    ref_a: Annotated[int, Field(strict=True, ge=0)] = Field(
        default=0,
        validation_alias=AliasChoices("referencePointA", "refA"),
    )
    ref_b: Annotated[int, Field(strict=True, ge=0)] = Field(
        default=0,
        validation_alias=AliasChoices("referencePointB", "refB"),
    )
    ref_c: Annotated[int, Field(strict=True, ge=0)] = Field(
        default=0,
        validation_alias=AliasChoices("referencePointC", "refC"),
    )
    ref_d: Annotated[int, Field(strict=True, ge=0)] = Field(
        default=0,
        validation_alias=AliasChoices("referencePointD", "refD"),
    )


class RESTMetadata(Metadata):
    mmsi: Integer


rest_metadata = TypeAdapter(list[object])


def _position(
    mmsi: int, ts: datetime, latitude: float, longitude: float, data: LocationFields
) -> AISPosition:
    return AISPosition(
        mmsi=mmsi,
        ts=ts,
        latitude=latitude,
        longitude=longitude,
        sog_knots=None if data.sog == 102.3 else data.sog,
        cog_deg=None if data.cog == 360 else data.cog,
        heading_deg=None if data.heading == 511 else data.heading,
        nav_status=data.navStat,
        source="digitraffic",
    )


def rest_position(raw: object) -> AISPosition:
    data = Feature.model_validate(raw)
    longitude, latitude = data.geometry.coordinates
    return _position(
        data.mmsi,
        datetime.fromtimestamp(data.properties.timestampExternal / 1000, UTC),
        latitude,
        longitude,
        data.properties,
    )


def mqtt_position(mmsi: int, raw: object) -> AISPosition:
    data = MQTTLocation.model_validate(raw)
    epoch = data.time / 1000 if data.time >= 100_000_000_000 else data.time
    return _position(mmsi, datetime.fromtimestamp(epoch, UTC), data.lat, data.lon, data)


def _ais_text(value: str | None) -> str | None:
    return (value.strip(" @") or None) if value else None


def vessel_metadata(
    raw: object, mmsi: int | None = None
) -> tuple[VesselStatic, str | None, str | None]:
    if mmsi is None:
        data = RESTMetadata.model_validate(raw)
        mmsi = data.mmsi
    else:
        data = Metadata.model_validate(raw)
    ts = datetime.fromtimestamp(data.timestamp / 1000, UTC)
    vessel = VesselStatic(
        mmsi=mmsi,
        imo=data.imo if data.imo and 1_000_000 <= data.imo <= 9_999_999 else None,
        name=_ais_text(data.name),
        callsign=_ais_text(data.callSign),
        ais_ship_type=data.ship_type if data.ship_type and 0 < data.ship_type <= 99 else None,
        length_m=(data.ref_a + data.ref_b) or None,
        beam_m=(data.ref_c + data.ref_d) or None,
        draught_m=data.draught / 10 if data.draught else None,
        first_seen_at=ts,
        last_updated_at=ts,
        data_sources="AIS",
    )
    return vessel, _ais_text(data.destination), str(data.eta) if data.eta is not None else None


def _dead_letter(source: str, mmsi: object, error: Exception) -> None:
    if isinstance(error, ValidationError):
        error = error.errors(include_url=False, include_context=False, include_input=False)
    logger.warning("Digitraffic dead letter source=%s mmsi=%r reason=%s", source, mmsi, error)


async def bootstrap(client: httpx.AsyncClient, store: LiveStore, endpoint: str) -> None:
    delay = 1
    while True:
        try:
            async with asyncio.timeout(8):
                response = await client.get(endpoint)
                response.raise_for_status()
                raw = response.json()
                rows = (
                    FeatureCollection.model_validate(raw).features
                    if endpoint == "locations"
                    else rest_metadata.validate_python(raw)
                )
        except (httpx.HTTPError, TimeoutError, ValueError) as error:
            _dead_letter(f"rest/{endpoint}", None, error)
        else:
            accepted = 0
            for row in rows:
                try:
                    if endpoint == "locations":
                        store.position(rest_position(row))
                    else:
                        store.vessel(*vessel_metadata(row))
                except (ValueError, OverflowError, OSError) as error:
                    mmsi = row.get("mmsi") if isinstance(row, dict) else None
                    _dead_letter(f"rest/{endpoint}", mmsi, error)
                else:
                    accepted += 1
            logger.info(
                "Digitraffic REST /%s HTTP %d accepted=%d total=%d",
                endpoint,
                response.status_code,
                accepted,
                len(rows),
            )
            if accepted:
                if endpoint == "locations":
                    store.active_feeds.add("digitraffic_rest")
                return
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)


async def stream(store: LiveStore) -> None:
    delay = 1
    tls_context = ssl.create_default_context()
    while True:
        try:
            async with aiomqtt.Client(
                HOST,
                port=443,
                transport="websockets",
                websocket_path="/mqtt",
                websocket_headers=USER_HEADER,
                tls_context=tls_context,
                timeout=8,
                keepalive=20,
                max_queued_incoming_messages=10_000,
            ) as client:
                granted = await client.subscribe(TOPICS)
                if len(granted) != len(TOPICS) or any(code.is_failure for code in granted):
                    raise aiomqtt.MqttError(f"broker rejected subscriptions: {granted}")
                logger.info("Digitraffic MQTT subscribed to location and metadata: %s", granted)
                seen = set()
                messages = client.messages
                while True:
                    message = await asyncio.wait_for(anext(messages), timeout=45)
                    topic = str(message.topic)
                    try:
                        _, topic_mmsi, kind = topic.split("/")
                        mmsi = int(topic_mmsi)
                        raw = json.loads(message.payload)
                        if kind == "location":
                            position = mqtt_position(mmsi, raw)
                            store.position(position)
                            event_ts = position.ts
                            store.active_feeds.add("digitraffic_mqtt")
                        elif kind == "metadata":
                            vessel, destination, eta = vessel_metadata(raw, mmsi)
                            store.vessel(vessel, destination, eta)
                            event_ts = vessel.last_updated_at
                        else:
                            raise ValueError(f"unexpected message kind {kind!r}")
                    except (ValueError, TypeError, OverflowError, OSError) as error:
                        _dead_letter(topic, None, error)
                    else:
                        delay = 1
                        if kind not in seen:
                            logger.info(
                                "Digitraffic MQTT accepted %s mmsi=%d ts=%s", kind, mmsi, event_ts
                            )
                            seen.add(kind)
        except (aiomqtt.MqttError, OSError, TimeoutError) as error:
            logger.warning("Digitraffic MQTT disconnected, retrying in %ds: %r", delay, error)
        finally:
            store.active_feeds.discard("digitraffic_mqtt")
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)


async def run(store: LiveStore) -> None:
    async with (
        httpx.AsyncClient(
            base_url=API_URL,
            headers={**USER_HEADER, "Accept-Encoding": "gzip"},
            timeout=5,
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        tasks.create_task(bootstrap(client, store, "locations"))
        tasks.create_task(bootstrap(client, store, "vessels"))
        tasks.create_task(stream(store))
