import asyncio
import json
import logging
import math
import time
from collections import OrderedDict

import websockets

from app.config import Settings
from app.ingestion.presets import PRESET_WEIGHTS, PRESETS
from app.privacy import CLASS_B_MESSAGES
from app.schemas import AISPosition, VesselStatic
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
POSITION_TYPES = {1, 2, 3, 18, 19}
USER_AGENT = "Sealanelog/1.0 (+https://sealanelog.leosforge.xyz; contact@leosforge.xyz)"


# The personal tier's limits, used when no welcome frame arrives.
FALLBACK_AREA = 400
FALLBACK_RATE = 50
FALLBACK_CONNS = 2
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


def configured_boxes(settings: Settings) -> list[list[float]]:
    configured = settings.openwaters_bbox
    if not configured:
        boxes = [list(box) for box in PRESETS[settings.openwaters_preset]]
    else:
        if isinstance(configured, tuple):
            configured = [configured]
        boxes = [list(box) if len(box) == 4 else [*box[0], *box[1]] for box in configured]
    for south, west, north, east in boxes:
        if south >= north or west >= east:
            raise ValueError("OPENWATERS_BBOX needs south < north and west < east in each box")
    return boxes


def _area(boxes: list[list[float]]) -> float:
    return math.fsum((north - south) * (east - west) for south, west, north, east in boxes)


def split(boxes: list[list[float]], weights: list[float], streams: int) -> list[list[list[float]]]:
    """Share boxes among streams with about equal weight (largest first, to the lightest stream).

    Every box goes to exactly one stream, and each stream keeps the boxes in their given order.
    """
    order = sorted(range(len(boxes)), key=lambda i: (-weights[i], i))
    groups: list[list[int]] = [[] for _ in range(streams)]
    totals = [0.0] * streams
    for i in order:
        k = totals.index(min(totals))
        groups[k].append(i)
        totals[k] += weights[i]
    return [[boxes[i] for i in sorted(group)] for group in groups if group]


def plan(settings: Settings, limits: dict | None = None, streams: int = 1) -> list[dict]:
    """One subscribe request per stream.

    Preset boxes are balanced by their measured message share (``PRESET_WEIGHTS``), explicit
    boxes by area. Open Waters does not say whether ``area`` counts per connection or across
    the token, so the stricter reading holds: all streams together stay within the claim.
    """
    if settings.openwaters_watchlist:
        return [{"type": "subscribe", "mmsi": list(dict.fromkeys(settings.openwaters_watchlist))}]
    boxes = configured_boxes(settings)
    total = _area(boxes)
    cap = area_cap(settings, limits)
    if cap is not None and total > cap:
        raise ValueError(
            f"Open Waters boxes cover {total:g} square degrees, over the {cap:g} "
            "allowed. Shrink the boxes, clear OPENWATERS_BBOX for the preset, "
            "or set OPENWATERS_WATCHLIST."
        )
    weights = PRESET_WEIGHTS.get(settings.openwaters_preset)
    if settings.openwaters_bbox or not weights:
        weights = [_area([box]) for box in boxes]
    return [{"type": "subscribe", "bbox": group}
            for group in split(boxes, list(weights), max(1, streams))]


def subscription(settings: Settings, limits: dict | None = None) -> dict:
    return plan(settings, limits, 1)[0]


def stream_count(settings: Settings, limits: dict | None) -> int:
    """Streams to open: OPENWATERS_STREAMS, but never more than the token's ``conns`` claim."""
    if settings.openwaters_watchlist:
        return 1
    wanted = settings.openwaters_streams
    if limits is None:
        claim = FALLBACK_CONNS if settings.openwaters_tier == "personal" else None
    else:
        claim = limits.get("conns")
    if claim is not None and wanted > claim:
        logger.error(
            "Open Waters: refusing to open %d streams, the token allows %d connections",
            wanted, claim,
        )
        return max(1, int(claim))
    return wanted


def welcome_limits(frame: dict, label: str = "1/1") -> dict:
    """Log the tier a welcome frame states (never its ``sub``) and return its limits."""
    limits = frame.get("limits")
    if not isinstance(limits, dict):
        limits = {}
    logger.info(
        "Open Waters welcome (stream %s): role=%s feeder=%s limits=%s",
        label, frame.get("role"), frame.get("feeder"), json.dumps(limits, sort_keys=True),
    )
    return limits


class RateWatch:
    """Per-stream msg/s; warns once a minute when seconds reached the cap, where Open Waters
    thins. ``rate`` ``None`` only counts."""

    def __init__(self, rate: float | None, clock=time.monotonic, window: float = 60,
                 label: str = "1/1"):
        self.rate, self.clock, self.window, self.label = rate, clock, window, label
        self.started = clock()
        self.second: int | None = None
        self.in_second = self.events = self.capped = 0
        self.last_rate: float | None = None
        self.last_capped = 0

    def event(self) -> None:
        now = self.clock()
        if int(now) != self.second:
            self.capped += self.rate is not None and self.in_second >= self.rate
            self.second, self.in_second = int(now), 0
        self.in_second += 1
        self.events += 1
        if now - self.started >= self.window:
            elapsed = now - self.started
            self.last_rate, self.last_capped = self.events / elapsed, self.capped
            if self.capped:
                logger.warning(
                    "Open Waters stream %s likely thinned: %d s of the last %.0f s reached the "
                    "%g msg/s cap (%.1f msg/s on average)",
                    self.label, self.capped, elapsed, self.rate, self.last_rate,
                )
            self.started, self.events, self.capped = now, 0, 0


class Dedupe:
    """Recent event keys shared by the streams, so a report heard on two touching boxes is
    ingested once."""

    def __init__(self, size: int = 50_000):
        self.size = size
        self.keys: OrderedDict = OrderedDict()

    def seen(self, frame: dict) -> bool:
        message = frame.get("message") or {}
        key = frame.get("id") or (
            frame.get("mmsi"), frame.get("time"), message.get("MessageID"),
            message.get("Latitude"), message.get("Longitude"),
        )
        if key in self.keys:
            return True
        self.keys[key] = None
        if len(self.keys) > self.size:
            self.keys.popitem(last=False)
        return False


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


class _Shared:
    def __init__(self) -> None:
        self.requests: list[dict] | None = None
        self.ready = asyncio.Event()
        self.dedupe: Dedupe | None = None


def _mark_active(store: LiveStore) -> None:
    if any(stream["connected"] for stream in store.openwaters_streams.values()):
        store.active_feeds.add("openwaters")
    else:
        store.active_feeds.discard("openwaters")


async def _first_frame(socket) -> tuple[dict | None, str | None]:
    """The welcome frame's limits (``None`` without one) and any other first frame to replay."""
    try:
        first = await asyncio.wait_for(socket.recv(), timeout=WELCOME_TIMEOUT)
    except TimeoutError:
        return None, None
    try:
        frame = json.loads(first)
    except ValueError:
        return None, first
    if isinstance(frame, dict) and frame.get("type") == "welcome":
        return frame, None
    return None, first


async def _stream(index: int, store: LiveStore, settings: Settings, key: str,
                  shared: _Shared) -> None:
    label = f"{index + 1}/{settings.openwaters_streams}"
    if index:
        await shared.ready.wait()
        if shared.requests is None or index >= len(shared.requests):
            return
        label = f"{index + 1}/{len(shared.requests)}"
    state = store.openwaters_streams[label] = {
        "stream": label, "connected": False, "boxes": 0, "area_sq_deg": 0.0,
        "msg_per_s": None, "rate_limit": None, "capped_seconds": 0, "thinned": False,
        "duplicates_dropped": 0, "role": None, "feeder": None,
    }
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
                welcome, first = await _first_frame(socket)
                limits = None
                if welcome is not None:
                    limits = welcome_limits(welcome, label)
                    state.update(role=welcome.get("role"), feeder=welcome.get("feeder"))
                if shared.requests is None:
                    try:
                        count = stream_count(settings, limits)
                        shared.requests = plan(settings, limits, count)
                    except ValueError as exc:
                        logger.error("Open Waters stopped: %s", exc)
                        return
                    finally:
                        shared.ready.set()
                    if len(shared.requests) > 1:
                        shared.dedupe = Dedupe()
                    label = f"1/{len(shared.requests)}"
                    store.openwaters_streams.pop(state["stream"], None)
                    state["stream"] = label
                    store.openwaters_streams[label] = state
                conns = (limits or {}).get("conns")
                if conns is not None and index >= conns:
                    logger.error(
                        "Open Waters stream %s stopped: the token allows %d connections",
                        label, conns,
                    )
                    return
                request = shared.requests[index]
                if "bbox" in request:
                    try:
                        plan(settings, limits)
                    except ValueError as exc:
                        logger.error("Open Waters stream %s stopped: %s", label, exc)
                        return
                    state.update(boxes=len(request["bbox"]),
                                 area_sq_deg=round(_area(request["bbox"]), 4))
                rate = (limits or {}).get("rate")
                if limits is None and settings.openwaters_tier == "personal":
                    rate = FALLBACK_RATE
                watch = RateWatch(rate, label=label)
                state["rate_limit"] = rate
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
                            logger.warning(
                                "Open Waters stream %s rejected subscription or authentication: %s",
                                label, str(frame.get("error"))[:200],
                            )
                            break
                        if frame.get("type") == "event":
                            watch.event()
                            state.update(msg_per_s=watch.last_rate and round(watch.last_rate, 2),
                                         capped_seconds=watch.last_capped,
                                         thinned=watch.last_capped > 0)
                            if shared.dedupe is not None and shared.dedupe.seen(frame):
                                state["duplicates_dropped"] += 1
                                continue
                        if ingest(frame, store, settings):
                            if not state["connected"]:
                                state["connected"] = True
                                _mark_active(store)
                            backoff = 1
                    except (AttributeError, KeyError, TypeError, ValueError) as exc:
                        logger.warning("Open Waters dead letter (%s)", type(exc).__name__)
        except (OSError, TimeoutError, ValueError, websockets.WebSocketException) as exc:
            logger.warning(
                "Open Waters stream %s disconnected (%s), retrying", label, type(exc).__name__
            )
        finally:
            state["connected"] = False
            _mark_active(store)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 60)


async def run(store: LiveStore, settings: Settings) -> None:
    key = settings.openwaters_api_key.get_secret_value()
    if not key:
        logger.warning("Open Waters skipped because OPENWATERS_API_KEY is unset")
        return
    try:
        plan(settings, {}, settings.openwaters_streams)
    except ValueError as exc:
        logger.error("Open Waters skipped: %s", exc)
        return
    shared = _Shared()
    first = asyncio.create_task(_stream(0, store, settings, key, shared))
    ready = asyncio.create_task(shared.ready.wait())
    tasks = [first, ready]
    try:
        await asyncio.wait({first, ready}, return_when=asyncio.FIRST_COMPLETED)
        if not shared.ready.is_set():
            return await first
        count = len(shared.requests or ())
        tasks += [asyncio.create_task(_stream(i, store, settings, key, shared))
                  for i in range(1, count)]
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
