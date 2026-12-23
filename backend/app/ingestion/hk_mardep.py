"""Hong Kong Marine Department vessel arrivals and departures, via DATA.GOV.HK.

Three XML lists, refreshed by the Marine Department about every 20 minutes: vessels arrived in
the last 36 hours, vessels in port, and vessels departed in the last 36 hours. They name a
vessel by call sign (and IMO number in the in-port list) but carry no MMSI, so each vessel is
matched to a ``vessels`` row we already hold; unmatched or ambiguous vessels are skipped.
Every call is placed at Hong Kong (UN:HKHKG), stored with ``detection_source = HK_MARDEP``
and credited in ``port_call_provenance``. Agent names are never read.

    uv run python -m app.ingestion.hk_mardep --dry-run [--dir saved/xml/files]
"""

import argparse
import asyncio
import json
import logging
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import httpx

from app.config import Settings
from app.db.connection import read_rows
from app.db.writer import BatchWriter, write_imported_calls
from app.ingestion.historical_backfill import exclusion_reason
from app.ingestion.source_licenses import PORT_CALL_SOURCE_LICENCES
from app.schemas import Port, PortCall
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
SOURCE = "hk_mardep"
DETECTION_SOURCE = "HK_MARDEP"
LICENCE = PORT_CALL_SOURCE_LICENCES[SOURCE]
BASE_URL = "https://www.mardep.gov.hk/e_files/en/opendata/"
FEEDS = {"arrived": "RP05005i.XML", "in_port": "RP06005i.XML", "departed": "RP05505i.XML"}
# The owner's backfill rule: no call arriving before this instant is stored.
START = datetime(2026, 12, 1, tzinfo=UTC)
HKT = timezone(timedelta(hours=8))  # Hong Kong has kept UTC+8 without daylight saving since 1979
MAX_BYTES = 5_000_000
PORT = Port(
    port_id="UN:HKHKG",
    unlocode="HKHKG",
    name="Hong Kong",
    country_code="HK",
    latitude=22.266667,
    longitude=114.2,
    harbor_size="L",
    geofence_radius_m=8000,
    source="UNLOCODE+HK_MARDEP",
)
# Free-text ship types of craft the privacy rules leave out (leisure, sailing, military).
EXCLUDED_TYPE = re.compile(r"PLEASURE|YACHT|SAILING|MILITARY|NAVAL|WARSHIP", re.I)


@dataclass(frozen=True)
class Movement:
    call_sign: str
    arrival_ts: datetime | None = None
    departure_ts: datetime | None = None
    imo: int | None = None
    ship_type: str | None = None


def _text(row: ET.Element, tag: str) -> str:
    return (row.findtext(tag) or "").strip()


def _hkt(value: str, layout: str) -> datetime:
    return datetime.strptime(value, layout).replace(tzinfo=HKT).astimezone(UTC)


def _call_sign(value: str) -> str:
    return re.sub(r"\s+", "", value).upper()


def parse(kind: str, content: bytes) -> list[Movement]:
    """Movements of one feed; malformed records are dead-lettered (logged and skipped)."""
    root = ET.fromstring(content)
    movements, invalid = [], 0
    for row in root.iter("G_SQL1"):
        try:
            call_sign = _call_sign(_text(row, "CALL_SIGN"))
            if not call_sign:
                raise ValueError("no call sign")
            ship_type = _text(row, "SHIP_TYPE") or None
            if kind == "arrived":
                movement = Movement(
                    call_sign, arrival_ts=_hkt(_text(row, "ARRIVAL_TIME"), "%d-%b-%Y %H:%M"),
                    ship_type=ship_type,
                )
            elif kind == "in_port":
                imo = _text(row, "IMO_NO")
                movement = Movement(
                    call_sign, arrival_ts=_hkt(_text(row, "ARRIVAL_TIME"), "%Y/%m/%d %H:%M"),
                    imo=int(imo) if imo.isdigit() and 1_000_000 <= int(imo) <= 9_999_999
                    else None,
                    ship_type=ship_type,
                )
            elif kind == "departed":
                movement = Movement(
                    call_sign, departure_ts=_hkt(_text(row, "ATD_TIME"), "%Y/%m/%d %H:%M"),
                    ship_type=ship_type,
                )
            else:
                raise ValueError(f"unknown feed {kind}")
        except ValueError:
            invalid += 1
            continue
        movements.append(movement)
    if invalid:
        logger.warning("HK MARDEP dead letter: %d invalid %s records", invalid, kind)
    return movements


@dataclass(frozen=True)
class Identity:
    mmsi: int
    imo: int | None


def identities(db: duckdb.DuckDBPyConnection) -> tuple[dict[int, Identity], dict[str, Identity]]:
    """Vessels we hold, by IMO and by call sign. A key shared by two MMSIs is left out."""
    by_imo: dict[int, set[Identity]] = defaultdict(set)
    by_call_sign: dict[str, set[Identity]] = defaultdict(set)
    for row in read_rows(
        db,
        """SELECT mmsi, imo, callsign, ais_ship_type FROM vessels
           WHERE mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)""",
    ):
        if exclusion_reason(ship_type=row["ais_ship_type"], mmsi=row["mmsi"]):
            continue
        identity = Identity(row["mmsi"], row["imo"])
        if row["imo"]:
            by_imo[row["imo"]].add(identity)
        if row["callsign"] and (call_sign := _call_sign(row["callsign"])):
            by_call_sign[call_sign].add(identity)
    return (
        {key: next(iter(ids)) for key, ids in by_imo.items() if len(ids) == 1},
        {key: next(iter(ids)) for key, ids in by_call_sign.items() if len(ids) == 1},
    )


def build_calls(
    feeds: dict[str, list[Movement]],
    by_imo: dict[int, Identity],
    by_call_sign: dict[str, Identity],
    open_calls: dict[int, list[PortCall]] | None = None,
) -> tuple[list[PortCall], Counter]:
    """Port calls from one poll of the three feeds; ``open_calls`` are HK calls stored earlier
    without a departure, by MMSI. Returns the calls and counts of skipped movements."""
    skipped: Counter[str] = Counter()
    calls: dict[tuple[int, datetime], PortCall] = {}
    for movement in feeds.get("in_port", []) + feeds.get("arrived", []):
        if movement.ship_type and EXCLUDED_TYPE.search(movement.ship_type):
            skipped["excluded_type"] += 1
            continue
        identity = by_imo.get(movement.imo) if movement.imo else None
        identity = identity or by_call_sign.get(movement.call_sign)
        if identity is None:
            skipped["no_mmsi_match"] += 1
            continue
        if movement.imo and identity.imo and movement.imo != identity.imo:
            skipped["imo_mismatch"] += 1
            continue
        assert movement.arrival_ts is not None
        if movement.arrival_ts < START:
            skipped["before_start"] += 1
            continue
        key = (identity.mmsi, movement.arrival_ts)
        if key not in calls:
            calls[key] = PortCall(
                call_id=f"{DETECTION_SOURCE}:{identity.mmsi}:{movement.arrival_ts.isoformat()}",
                mmsi=identity.mmsi,
                imo=movement.imo or identity.imo,
                port_id=PORT.port_id,
                arrival_ts=movement.arrival_ts,
                detection_source=DETECTION_SOURCE,
            )
    by_mmsi: dict[int, list[PortCall]] = defaultdict(list)
    for call in calls.values():
        by_mmsi[call.mmsi].append(call)
    for mmsi, stored in (open_calls or {}).items():
        known = {call.call_id for call in by_mmsi[mmsi]}
        by_mmsi[mmsi] += [call for call in stored if call.call_id not in known]
    for movement in feeds.get("departed", []):
        identity = by_call_sign.get(movement.call_sign)
        if identity is None:
            skipped["no_mmsi_match"] += 1
            continue
        assert movement.departure_ts is not None
        # The departure closes the latest arrival before it.
        earlier = [c for c in by_mmsi[identity.mmsi] if c.arrival_ts < movement.departure_ts]
        if not earlier:
            skipped["departure_without_arrival"] += 1
            continue
        call = max(earlier, key=lambda c: c.arrival_ts)
        if call.departure_ts is None:
            closed = call.model_copy(update={
                "departure_ts": movement.departure_ts,
                "dwell_hours": (movement.departure_ts - call.arrival_ts).total_seconds() / 3600,
            })
            by_mmsi[identity.mmsi][by_mmsi[identity.mmsi].index(call)] = closed
    result = sorted(
        (call for group in by_mmsi.values() for call in group), key=lambda c: c.arrival_ts
    )
    return result, skipped


def _open_calls(db: duckdb.DuckDBPyConnection) -> dict[int, list[PortCall]]:
    rows = read_rows(
        db,
        "SELECT * FROM port_calls WHERE detection_source = ? AND departure_ts IS NULL",
        [DETECTION_SOURCE],
    )
    calls: dict[int, list[PortCall]] = defaultdict(list)
    for row in rows:
        calls[row["mmsi"]].append(PortCall.model_validate(row))
    return calls


def import_feeds(
    db: duckdb.DuckDBPyConnection, contents: dict[str, bytes], *, run_id: str,
    dry_run: bool = False,
) -> dict:
    """Parse the three feeds and write their calls in one transaction (rolled back if dry)."""
    feeds = {kind: parse(kind, content) for kind, content in contents.items()}
    by_imo, by_call_sign = identities(db)
    calls, skipped = build_calls(feeds, by_imo, by_call_sign, _open_calls(db))
    result = write_imported_calls(
        db, calls, source=SOURCE, source_file=",".join(FEEDS[k] for k in sorted(contents)),
        licence=LICENCE, run_id=run_id, ports=[PORT], dry_run=dry_run,
    )
    return result | {"unmatched": dict(skipped)}


async def fetch(client: httpx.AsyncClient) -> dict[str, bytes]:
    contents = {}
    for kind, name in FEEDS.items():
        response = await client.get(BASE_URL + name)
        response.raise_for_status()
        if len(response.content) > MAX_BYTES:
            raise ValueError(f"HK MARDEP {name} is larger than {MAX_BYTES} bytes")
        contents[kind] = response.content
    return contents


async def run(store: LiveStore, settings: Settings) -> None:
    """Poll the feeds every ``hk_mardep_interval_min``; failures retry with backoff.

    The source is listed in ``store.active_feeds`` while its last poll succeeded.
    """
    if not settings.hk_mardep_enable:
        return
    interval = settings.hk_mardep_interval_min * 60
    backoff = 30.0
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30), trust_env=False) as client:
            while True:
                try:
                    contents = await fetch(client)
                    run_id = datetime.now(UTC).strftime("hk-%Y%m%dT%H%M%SZ")
                    result = await asyncio.to_thread(
                        store.writer.serialized,
                        lambda db: import_feeds(db, contents, run_id=run_id),
                    )
                except (httpx.HTTPError, ET.ParseError, ValueError, duckdb.Error) as exc:
                    store.active_feeds.discard(SOURCE)
                    logger.warning(
                        "HK MARDEP poll failed (%s), retrying in %ds", type(exc).__name__, backoff
                    )
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, interval)
                    continue
                store.active_feeds.add(SOURCE)
                logger.info("HK MARDEP import: %s", json.dumps(result))
                backoff = 30.0
                await asyncio.sleep(interval)
    finally:
        store.active_feeds.discard(SOURCE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="count only, write nothing")
    parser.add_argument("--dir", type=Path, help="read saved RP*.XML files instead of fetching")
    parser.add_argument("--database", type=Path, help="a copy of the hot buffer, for --dry-run")
    args = parser.parse_args()
    if args.dir:
        contents = {kind: (args.dir / name).read_bytes() for kind, name in FEEDS.items()}
    else:
        async def download():
            async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
                return await fetch(client)
        contents = asyncio.run(download())
    run_id = datetime.now(UTC).strftime("hk-cli-%Y%m%dT%H%M%SZ")
    if args.database:
        if not args.dry_run:
            parser.error("--database is for dry runs on a copy; real writes use the writer")
        with duckdb.connect(str(args.database)) as db:
            result = import_feeds(db, contents, run_id=run_id, dry_run=True)
    else:
        writer = BatchWriter.open(Settings())
        try:
            result = writer.serialized(
                lambda db: import_feeds(db, contents, run_id=run_id, dry_run=args.dry_run)
            )
        finally:
            writer.db.close()
    print(json.dumps(result | {"dry_run": args.dry_run}))


if __name__ == "__main__":
    main()
