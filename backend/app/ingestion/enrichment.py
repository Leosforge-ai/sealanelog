import asyncio
import csv
import io
import json
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import TypeAdapter

from app.config import Settings
from app.schemas import AISPosition, PortCall, UtcTimestamp, VesselAnomaly, VesselStatic
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
GFW_BASE = "https://gateway.api.globalfishingwatch.org/v3"
utc_timestamp = TypeAdapter(UtcTimestamp)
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


def _entries(response: httpx.Response) -> tuple[dict, list[dict]]:
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
        raise ValueError("Expected a GFW result page")
    return payload, payload["entries"]


def _gfw_call(event: dict, vessel: VesselStatic, store: LiveStore) -> PortCall | None:
    if event["type"].lower() != "port_visit" or str(event["vessel"]["ssvid"]) != str(vessel.mmsi):
        return None
    visit = event["port_visit"]
    location = visit.get("startAnchorage") or event["position"]
    arrival = utc_timestamp.validate_python(event["start"])
    departure = utc_timestamp.validate_python(event["end"])
    if departure < arrival:
        raise ValueError("GFW port visit ends before it starts")
    point = AISPosition(
        mmsi=vessel.mmsi,
        ts=arrival,
        latitude=location["lat"],
        longitude=location["lon"],
        source="gfw_v3",
    )
    nearest = store.port_calls.index.nearest(point)
    if not nearest or nearest[1] > nearest[0].geofence_radius_m:
        return None
    return PortCall(
        call_id=f"gfw:{event['id']}",
        mmsi=vessel.mmsi,
        imo=vessel.imo,
        port_id=nearest[0].port_id,
        arrival_ts=arrival,
        departure_ts=departure,
        dwell_hours=(departure - arrival).total_seconds() / 3600,
        detection_source="GFW_V3",
        confidence=float(visit["confidence"]) / 4,
    )


async def _gfw_vessel(client: httpx.AsyncClient, store: LiveStore, mmsi: int) -> None:
    _, entries = _entries(
        await _get(
            client,
            f"{GFW_BASE}/vessels/search",
            {"datasets[0]": "public-global-vessel-identity:latest", "query": str(mmsi)},
        )
    )
    candidates = [
        identity
        for entry in entries
        for identity in entry.get("selfReportedInfo", [])
        if str(identity["ssvid"]) == str(mmsi)
    ]
    if not candidates:
        return
    identity = max(
        candidates,
        key=lambda row: (bool(row.get("latestVesselInfo")), row.get("transmissionDateTo") or ""),
    )
    vessel = store.vessels[mmsi]
    updates = {}
    if not vessel.imo and (imos := _ids(str(identity.get("imo") or ""), 7)):
        updates["imo"] = imos[0]
    for field, remote in (("name", "shipname"), ("callsign", "callsign")):
        if not getattr(vessel, field) and isinstance(identity.get(remote), str):
            updates[field] = identity[remote]
    if not vessel.flag_iso2 and re.fullmatch(r"[A-Z]{2}", identity.get("flag") or ""):
        updates["flag_iso2"] = identity["flag"]
    if not vessel.ais_ship_type and identity.get("aisShipType") is not None:
        updates["ais_ship_type"] = identity["aisShipType"]
        # Reuse the same category/class mapping as live AIS static reports.
        classified = store._recognize(
            VesselStatic.model_validate(vessel.model_dump() | updates), reclassify=True
        )
        updates.update(
            vessel_category=classified.vessel_category,
            glec_vessel_class=classified.glec_vessel_class,
        )
    if updates:
        _save(store, vessel, "GFW", updates)
        vessel = store.vessels[mmsi]

    now = datetime.now(UTC).date()
    params = {
        "datasets[0]": "public-global-port-visits-events:latest",
        "vessels[0]": identity["id"],
        "start-date": (now - timedelta(days=30)).isoformat(),
        "end-date": now.isoformat(),
        "limit": 100,
        "offset": 0,
    }
    while True:
        page, events = _entries(await _get(client, f"{GFW_BASE}/events", params))
        for event in events:
            try:
                if call := _gfw_call(event, vessel, store):
                    store.writer.call(call)
            except (KeyError, AttributeError, ValueError, TypeError) as exc:
                logger.warning("GFW port visit dead letter (%s)", type(exc).__name__)
        offset = page.get("nextOffset")
        if not isinstance(offset, int) or offset <= params["offset"]:
            break
        params["offset"] = offset


async def run_gfw(store: LiveStore, settings: Settings) -> None:
    token = settings.gfw_api_token.get_secret_value()
    if not token:
        logger.info("GFW enrichment skipped because GFW_API_TOKEN is unset")
        return
    checked: dict[int, float] = {}
    loop = asyncio.get_running_loop()
    async with httpx.AsyncClient(
        timeout=15, headers={"Authorization": f"Bearer {token}"}
    ) as client:
        while True:
            mmsi = min(store.vessels, key=lambda key: checked.get(key, 0), default=None)
            if mmsi is not None and loop.time() >= checked.get(mmsi, 0):
                checked[mmsi] = loop.time() + 86400
                try:
                    await _gfw_vessel(client, store, mmsi)
                except (httpx.HTTPError, KeyError, AttributeError, ValueError, TypeError) as exc:
                    logger.warning(
                        "GFW enrichment dead letter for MMSI %s (%s)", mmsi, type(exc).__name__
                    )
                    checked[mmsi] = loop.time() + 300
            await asyncio.sleep(60)
