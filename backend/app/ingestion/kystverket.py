"""Raw AIS from the Norwegian Coastal Administration (Kystverket): NMEA over TCP, NLOD 2.0.

The open stream (153.44.253.27:5631, no sign-up) carries the same receivers as BarentsWatch;
``LiveStore`` drops a report that the other feed already delivered. Lines may start with an
IEC 62320-1 tag block (``\\s:station,c:unix-seconds*hh\\``) whose ``c`` field is the receive
time. Class B messages (18, 19, 24) are passed to the privacy filter flagged as Class B so the
MMSI is dropped and remembered; static reports (5) carry the ship type the filter needs.
"""

import asyncio
import json
import logging
from datetime import UTC, datetime

from pyais import decode
from pyais.exceptions import InvalidNMEAMessageException, MissingMultipartMessageException
from pyais.messages import NMEAMessage
from pydantic import ValidationError

from app.config import Settings
from app.privacy import CLASS_B_MESSAGES
from app.schemas import AISPosition, VesselStatic
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
SOURCE = "kystverket"
POSITION_MESSAGES = frozenset({1, 2, 3, 18, 19})
CONNECT_TIMEOUT = 30
READ_TIMEOUT = 120  # the stream sends many lines a second; silence this long means a dead link
MAX_LINE = 1024
MAX_PENDING = 1000  # unfinished multi-part messages kept at once


def _checksum(text: str) -> int:
    value = 0
    for char in text:
        value ^= ord(char)
    return value


def split_tag_block(line: str) -> tuple[datetime | None, str]:
    """The tag block receive time (None if absent or invalid) and the NMEA sentence."""
    if not line.startswith("\\"):
        return None, line
    end = line.find("\\", 1)
    if end < 0:
        raise ValueError("unterminated tag block")
    tag, sentence = line[1:end], line[end + 1:]
    fields, _, checksum = tag.partition("*")
    if checksum and int(checksum, 16) != _checksum(fields):
        return None, sentence
    for field in fields.split(","):
        key, _, value = field.partition(":")
        if key == "c" and value.isdigit():
            seconds = int(value)
            # Some stations send milliseconds.
            return datetime.fromtimestamp(
                seconds / 1000 if seconds > 10_000_000_000 else seconds, UTC
            ), sentence
    return None, sentence


def _text(value) -> str | None:
    return (str(value).strip(" @") or None) if value else None


def _number(value, unavailable: float) -> float | None:
    return None if value is None or float(value) == unavailable else float(value)


class Decoder:
    """Turn stream lines into decoded AIS messages, joining multi-part sentences."""

    def __init__(self) -> None:
        self.pending: dict[tuple[str, int | None, str], list[NMEAMessage]] = {}
        self.invalid = 0

    def feed(self, line: str, received: datetime) -> tuple[dict, datetime] | None:
        """The decoded message and its receive time, or None while a message is incomplete."""
        stamped, sentence = split_tag_block(line.strip())
        message = NMEAMessage.from_bytes(sentence.encode("ascii"))
        if not message.is_valid:
            raise ValueError("NMEA checksum mismatch")
        parts = [message]
        if message.frag_cnt > 1:
            key = (message.talker_id, message.seq_id, message.channel)
            parts = self.pending.setdefault(key, [])
            if message.frag_num == 1:
                parts.clear()
            parts.append(message)
            if len(parts) < message.frag_cnt:
                if len(self.pending) > MAX_PENDING:
                    del self.pending[next(iter(self.pending))]
                return None
            del self.pending[key]
            if [part.frag_num for part in parts] != list(range(1, message.frag_cnt + 1)):
                raise ValueError("multi-part message out of order")
        decoded = decode(*(part.raw for part in parts)).asdict()
        return decoded, stamped or received


def ingest(message: dict, ts: datetime, store: LiveStore) -> bool:
    """Hand one decoded message to the store; False if it is a type we do not use."""
    kind = message.get("msg_type")
    mmsi = message.get("mmsi")
    class_b = kind in CLASS_B_MESSAGES
    if kind in POSITION_MESSAGES:
        lat, lon = message.get("lat"), message.get("lon")
        if lat is None or lon is None or lat == 91 or lon == 181:
            return False
        position = AISPosition(
            mmsi=mmsi,
            ts=ts,
            latitude=lat,
            longitude=lon,
            sog_knots=_number(message.get("speed"), 102.3),
            cog_deg=_number(message.get("course"), 360),
            heading_deg=_number(message.get("heading"), 511),
            nav_status=None if class_b or message.get("status") is None
            else int(message["status"]),
            source=SOURCE,
        )
        store.position(position, class_b=class_b)
        return True
    if kind == 24:
        store.vessel(VesselStatic(mmsi=mmsi, data_sources=SOURCE), None, None, class_b=True)
        return True
    if kind == 5:
        imo = message.get("imo")
        ship_type = int(message["ship_type"]) if message.get("ship_type") is not None else None
        draught = message.get("draught")
        eta = {
            "Month": message.get("month"), "Day": message.get("day"),
            "Hour": message.get("hour"), "Minute": message.get("minute"),
        }
        vessel = VesselStatic(
            mmsi=mmsi,
            imo=imo if imo and 1_000_000 <= imo <= 9_999_999 else None,
            name=_text(message.get("shipname")),
            callsign=_text(message.get("callsign")),
            ais_ship_type=ship_type if ship_type and 0 < ship_type <= 99 else None,
            length_m=(message.get("to_bow", 0) + message.get("to_stern", 0)) or None,
            beam_m=(message.get("to_port", 0) + message.get("to_starboard", 0)) or None,
            draught_m=draught or None,
            data_sources=SOURCE,
            first_seen_at=ts,
            last_updated_at=ts,
        )
        store.vessel(
            vessel, _text(message.get("destination")),
            json.dumps(eta) if eta["Month"] else None,
        )
        return True
    return False


def accept(decoder: Decoder, line: str, received: datetime, store: LiveStore) -> bool:
    """Decode and store one line; malformed lines are dead-lettered and counted."""
    try:
        result = decoder.feed(line, received)
        return result is not None and ingest(*result, store)
    except (
        InvalidNMEAMessageException, MissingMultipartMessageException, ValidationError,
        ValueError, TypeError, KeyError, UnicodeError,
    ):
        decoder.invalid += 1
        if decoder.invalid % 1000 == 1:
            logger.warning("Kystverket dead letter: invalid NMEA line (%d so far)", decoder.invalid)
        return False


async def run(store: LiveStore, settings: Settings) -> None:
    if not settings.kystverket_enable:
        return
    backoff = 1
    decoder = Decoder()
    try:
        while True:
            writer = None
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(
                        settings.kystverket_host, settings.kystverket_port, limit=MAX_LINE * 4
                    ),
                    CONNECT_TIMEOUT,
                )
                logger.info("Kystverket stream connected")
                while True:
                    raw = await asyncio.wait_for(reader.readline(), READ_TIMEOUT)
                    if not raw:
                        break
                    if len(raw) > MAX_LINE:
                        decoder.invalid += 1
                        continue
                    if accept(decoder, raw.decode("ascii", "replace"), datetime.now(UTC), store):
                        store.active_feeds.add(SOURCE)
                        backoff = 1
                logger.warning("Kystverket stream ended, retrying in %ds", backoff)
            except (OSError, TimeoutError, asyncio.LimitOverrunError, ValueError) as exc:
                logger.warning(
                    "Kystverket stream failed (%s), retrying in %ds", type(exc).__name__, backoff
                )
            finally:
                if writer is not None:
                    writer.close()
            store.active_feeds.discard(SOURCE)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)
    finally:
        store.active_feeds.discard(SOURCE)
