import asyncio
import csv
import io
import json
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime

import httpx

from app.config import Settings
from app.schemas import VesselAnomaly, VesselStatic
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
SanctionsIndex = dict[tuple[str, int], set[str]]


def _ids(value: str, digits: int) -> list[int]:
    return [
        int(match[1])
        for token in re.split(r"[,;|]", value)
        if (match := re.fullmatch(rf"(?:IMO\s*)?([1-9]\d{{{digits - 1}}})", token.strip(), re.I))
    ]


def parse_sanctions(contents: str) -> SanctionsIndex:
    rows = csv.DictReader(io.StringIO(contents.lstrip("\ufeff")))
    if not set(rows.fieldnames or ()) & {"imo", "imoNumber", "mmsi"}:
        raise ValueError("OpenSanctions CSV lacks IMO and MMSI columns")
    index = defaultdict(set)
    for row in rows:
        kind = (row.get("type") or row.get("schema") or "VESSEL").upper()
        risk = re.split(r"[,;|]", row.get("risk") or row.get("topics") or "")
        if kind != "VESSEL" or ({"risk", "topics"} & row.keys() and "sanction" not in risk):
            continue
        identifiers = [
            ("imo", _ids(row.get("imo") or row.get("imoNumber") or "", 7)),
            ("mmsi", _ids(row.get("mmsi") or "", 9)),
        ]
        datasets = {
            name.strip() for name in re.split(r"[,;|]", row.get("datasets") or "") if name.strip()
        } or {"maritime"}
        for label, numbers in identifiers:
            for number in numbers:
                index[label, number].update(datasets)
    return dict(index)


def _save(store: LiveStore, vessel: VesselStatic, source: str, updates: dict) -> None:
    sources = (vessel.data_sources or "").split(",")
    updates["data_sources"] = ",".join(dict.fromkeys([s for s in sources if s] + [source]))
    enriched = VesselStatic.model_validate(vessel.model_dump() | updates)
    store.vessels[vessel.mmsi] = enriched
    store.writer.vessel(enriched)


def apply_sanctions(store: LiveStore, index: SanctionsIndex) -> None:
    now = datetime.now(UTC)
    for vessel in store.vessels.values():
        hits = index.get(("mmsi", vessel.mmsi), set()) | index.get(("imo", vessel.imo), set())
        if not hits:
            continue
        datasets = ",".join(sorted(hits))
        if vessel.sanctioned and vessel.sanction_datasets == datasets:
            continue
        _save(store, vessel, "OPENSANCTIONS", {"sanctioned": True, "sanction_datasets": datasets})
        point = store.latest.get(vessel.mmsi)
        store.writer.anomaly(
            VesselAnomaly(
                event_id=f"opensanctions:{vessel.mmsi}:{datasets}",
                mmsi=vessel.mmsi,
                event_type="SANCTIONED_MATCH",
                severity="HIGH",
                detected_ts=now,
                latitude=point.latitude if point else None,
                longitude=point.longitude if point else None,
                details_json=json.dumps({"datasets": sorted(hits), "imo": vessel.imo}),
            )
        )


async def _get(client: httpx.AsyncClient, url: str, params: dict | None = None) -> httpx.Response:
    for attempt in range(3):
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if attempt == 2 or (status < 500 and status != 429):
                raise
        except httpx.RequestError:
            if attempt == 2:
                raise
        await asyncio.sleep(2**attempt)
    raise AssertionError("unreachable")


async def run_sanctions(store: LiveStore, settings: Settings) -> None:
    if not settings.opensanctions_csv_url:
        logger.info("OpenSanctions skipped because OPENSANCTIONS_CSV_URL is unset")
        return
    index: SanctionsIndex = {}
    refresh = 0.0
    loop = asyncio.get_running_loop()
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
        while True:
            if loop.time() >= refresh:
                try:
                    response = await _get(client, settings.opensanctions_csv_url)
                    index = await asyncio.to_thread(parse_sanctions, response.text)
                    refresh = loop.time() + 86400
                except (httpx.HTTPError, ValueError, csv.Error) as exc:
                    logger.warning("OpenSanctions dead letter (%s)", type(exc).__name__)
                    refresh = loop.time() + 300
            apply_sanctions(store, index)
            await asyncio.sleep(60)
