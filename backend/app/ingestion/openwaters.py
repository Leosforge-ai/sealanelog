import asyncio
import json
import logging
import math
import time

import websockets

from app.config import Settings
from app.ingestion.presets import PRESETS
from app.privacy import CLASS_B_MESSAGES
from app.schemas import AISPosition, VesselStatic
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
POSITION_TYPES = {1, 2, 3, 18, 19}
USER_AGENT = "Sealanelog/1.0 (+https://sealanelog.leosforge.xyz; contact@leosforge.xyz)"


# The personal tier's area, used when no welcome frame arrives.
FALLBACK_AREA = 400
FALLBACK_RATE = 50
WELCOME_TIMEOUT = 10


def area_cap(settings: Settings, limits: dict | None) -> float | None:
    """Largest total box area to subscribe; ``None`` means unlimited.

    ``limits`` is the welcome frame's ``limits`` object, where an absent ``area`` is unlimited.
    Without a welcome frame, the personal tier keeps the fixed fallback.
    """
    if limits is None:
        return FALLBACK_AREA if settings.openwaters_tier == "personal" else None
    claim = limits.get("area")
    return claim


def subscription(settings: Settings, limits: dict | None = None) -> dict:
    if settings.openwaters_watchlist:
        return {"type": "subscribe", "mmsi": list(dict.fromkeys(settings.openwaters_watchlist))}
    configured = settings.openwaters_bbox
    if not configured:
        boxes = [list(box) for box in PRESETS[settings.openwaters_preset]]
    else:
        if isinstance(configured, tuple):
            configured = [configured]
        boxes = [list(box) if len(box) == 4 else [*box[0], *box[1]] for box in configured]
    area = []
    for south, west, north, east in boxes:
        if south >= north or west >= east:
            raise ValueError("OPENWATERS_BBOX needs south < north and west < east in each box")
        area.append((north - south) * (east - west))
    cap = area_cap(settings, limits)
    if cap is not None and math.fsum(area) > cap:
        raise ValueError(
            f"Open Waters boxes cover {math.fsum(area):g} square degrees, over the {cap:g} "
            "allowed. Shrink the boxes, clear OPENWATERS_BBOX for the preset, "
            "or set OPENWATERS_WATCHLIST."
        )
    return {"type": "subscribe", "bbox": boxes}


def welcome_limits(frame: dict) -> dict:
    """Log the tier a welcome frame states (never its ``sub``) and return its limits."""
    limits = frame.get("limits")
    if not isinstance(limits, dict):
        limits = {}
    logger.info(
        "Open Waters welcome: role=%s feeder=%s limits=%s",
        frame.get("role"), frame.get("feeder"), json.dumps(limits, sort_keys=True),
    )
    return limits


class RateWatch:
    """Warns once a minute when events reached the per-second cap, where Open Waters thins."""

    def __init__(self, rate: float, clock=time.monotonic, window: float = 60):
        self.rate, self.clock, self.window = rate, clock, window
        self.started = clock()
        self.second: int | None = None
        self.in_second = self.events = self.capped = 0

    def event(self) -> None:
        now = self.clock()
        if int(now) != self.second:
            self.capped += self.in_second >= self.rate
            self.second, self.in_second = int(now), 0
        self.in_second += 1
        self.events += 1
        if now - self.started >= self.window:
            if self.capped:
                logger.warning(
                    "Open Waters stream likely thinned: %d s of the last %.0f s reached the "
                    "%g msg/s cap (%.1f msg/s on average)",
                    self.capped, now - self.started, self.rate, self.events / (now - self.started),
                )
            self.started, self.events, self.capped = now, 0, 0


def _text(value: str | None) -> str | None:
    return value.strip(" @\0") or None if value else None


def _dimension(message: dict, first: str, second: str) -> float | None:
    dimension = message.get("Dimension") or {}
    return (dimension.get(first, 0) + dimension.get(second, 0)) or None


def ingest(frame: dict, store: LiveStore, settings: Settings) -> bool:
    if frame.get("type") != "event":
        return False

    message = frame["message"]
    if message.get("Valid") is False:
        raise ValueError("Invalid decoded AIS payload")
    kind = message["MessageID"]
    mmsi = frame["mmsi"]
    if message.get("UserID", mmsi) != mmsi:
        raise ValueError("Inconsistent MMSI in AIS frame")
    timestamp = frame["time"]
    source = f"openwaters_{settings.openwaters_tier}"
    if kind in POSITION_TYPES:
        sog, cog, heading = message.get("Sog"), message.get("Cog"), message.get("TrueHeading")
        store.position(
            AISPosition(
                mmsi=mmsi,
                ts=timestamp,
                latitude=message.get("Latitude", frame.get("lat")),
                longitude=message.get("Longitude", frame.get("lon")),
                sog_knots=None if sog == 102.3 else sog,
                cog_deg=None if cog == 360 else cog,
                heading_deg=None if heading == 511 else heading,
                nav_status=message.get("NavigationalStatus"),
                source=source,
            ),
            class_b=kind in CLASS_B_MESSAGES,
        )
        return True

    if kind not in {5, 24}:
        return False
    if kind == 24:
        part = message["PartNumber"]
        if part not in {0, 1}:
            raise ValueError("Invalid AIS static report part")
        message = message["ReportA" if part == 0 else "ReportB"]
        destination, eta = store.navigation.get(mmsi, (None, None))
    else:
        destination = _text(message.get("Destination"))
        eta = json.dumps(message["Eta"]) if message.get("Eta") else None
    store.vessel(
        VesselStatic(
            mmsi=mmsi,
            imo=message.get("ImoNumber") or None,
            name=_text(message.get("Name")),
            callsign=_text(message.get("CallSign")),
            ais_ship_type=message.get("Type") or None,
            length_m=_dimension(message, "A", "B"),
            beam_m=_dimension(message, "C", "D"),
            draught_m=message.get("MaximumStaticDraught") or None,
            data_sources=source,
            first_seen_at=timestamp,
            last_updated_at=timestamp,
        ),
        destination,
        eta,
        class_b=kind in CLASS_B_MESSAGES,
    )
    return True


async def run(store: LiveStore, settings: Settings) -> None:
    key = settings.openwaters_api_key.get_secret_value()
    if not key:
        logger.warning("Open Waters skipped because OPENWATERS_API_KEY is unset")
        return
    try:
        subscription(settings, {})
    except ValueError as exc:
        logger.error("Open Waters skipped: %s", exc)
        return
    backoff = 1
    while True:
        try:
            async with websockets.connect(
                settings.openwaters_ws_url,
                additional_headers={"Authorization": f"Bearer {key}"},
                user_agent_header=USER_AGENT,
                open_timeout=10,
                close_timeout=5,
                ping_interval=20,
                ping_timeout=20,
            ) as socket:
                try:
                    first = await asyncio.wait_for(socket.recv(), timeout=WELCOME_TIMEOUT)
                except TimeoutError:
                    first = None
                try:
                    frame = json.loads(first) if first is not None else None
                except ValueError:
                    frame = None
                limits = None
                if isinstance(frame, dict) and frame.get("type") == "welcome":
                    limits, first = welcome_limits(frame), None
                try:
                    request = subscription(settings, limits)
                except ValueError as exc:
                    logger.error("Open Waters stopped: %s", exc)
                    return
                rate = (limits or {}).get("rate")
                if limits is None and settings.openwaters_tier == "personal":
                    rate = FALLBACK_RATE
                watch = RateWatch(rate) if rate else None
                await socket.send(json.dumps(request))
                while True:
                    if first is not None:
                        raw, first = first, None
                    else:
                        raw = await asyncio.wait_for(socket.recv(), timeout=120)
                    try:
                        frame = json.loads(raw)
                        if not isinstance(frame, dict):
                            raise ValueError("Expected an object")
                        if frame.get("type") == "error":
                            logger.warning("Open Waters rejected subscription or authentication")
                            break
                        if watch and frame.get("type") == "event":
                            watch.event()
                        if ingest(frame, store, settings):
                            store.active_feeds.add("openwaters")
                            backoff = 1
                    except (AttributeError, KeyError, TypeError, ValueError) as exc:
                        logger.warning("Open Waters dead letter (%s)", type(exc).__name__)
        except (OSError, TimeoutError, ValueError, websockets.WebSocketException) as exc:
            logger.warning("Open Waters disconnected (%s), retrying", type(exc).__name__)
        finally:
            store.active_feeds.discard("openwaters")
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 60)
