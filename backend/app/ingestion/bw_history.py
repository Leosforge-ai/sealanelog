"""Stage BarentsWatch Historic AIS tracks for vessels seen near Norwegian ports.

Only vessels found by ``mmsiinarea`` around the ports are fetched. Positions are staged in a
local Parquet directory outside the production tables; the backfill derives port calls from it.
"""

import argparse
import asyncio
import json
import logging
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import httpx

from app.config import Settings
from app.db.connection import duckdb_config
from app.ingestion.barentswatch import TokenCache, configured

logger = logging.getLogger(__name__)
BASE = "https://historic.ais.barentswatch.no/v1/historic"
MAX_WINDOW = timedelta(days=7)
CONCURRENCY = 6


def circle(latitude: float, longitude: float, radius_m: float, points: int = 16) -> dict:
    """GeoJSON polygon, [longitude, latitude] order."""
    ring = [
        [
            longitude + radius_m * math.sin(a) / (111_320 * math.cos(math.radians(latitude))),
            latitude + radius_m * math.cos(a) / 110_540,
        ]
        for a in (2 * math.pi * i / points for i in range(points))
    ]
    return {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}


def windows(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    out = []
    while start < end:
        out.append((start, min(start + MAX_WINDOW, end)))
        start += MAX_WINDOW
    return out


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


TRACK_SQL = """
COPY (
    SELECT mmsi::BIGINT AS mmsi, timezone('UTC', msgtime::TIMESTAMPTZ)::TIMESTAMP AS ts,
           latitude, longitude,
           CASE WHEN speedOverGround = 102.3 THEN NULL ELSE speedOverGround END AS sog_knots,
           CASE WHEN courseOverGround >= 360 THEN NULL ELSE courseOverGround END AS cog_deg,
           CASE WHEN trueHeading > 359 THEN NULL ELSE trueHeading END AS heading_deg,
           navigationalStatus AS nav_status, shipType AS ship_type, name
    FROM read_json(?, format = 'array', columns = {
        mmsi: 'BIGINT', msgtime: 'VARCHAR', latitude: 'DOUBLE', longitude: 'DOUBLE',
        speedOverGround: 'DOUBLE', courseOverGround: 'DOUBLE', trueHeading: 'INTEGER',
        navigationalStatus: 'INTEGER', shipType: 'INTEGER', name: 'VARCHAR'})
    WHERE latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
      AND latitude <> 91 AND longitude <> 181
      AND timezone('UTC', msgtime::TIMESTAMPTZ)::TIMESTAMP >= ?
      AND timezone('UTC', msgtime::TIMESTAMPTZ)::TIMESTAMP < ?
    ORDER BY ts
) TO '{target}' (FORMAT PARQUET, COMPRESSION ZSTD)
"""


def _to_parquet(raw: Path, target: Path, start: datetime, end: datetime) -> int:
    with duckdb.connect(config=duckdb_config()) as db:
        db.execute(
            TRACK_SQL.replace("{target}", str(target)),
            [str(raw), start.replace(tzinfo=None), end.replace(tzinfo=None)],
        )
        return db.execute("SELECT count(*) FROM read_parquet(?)", [str(target)]).fetchone()[0]


async def _request(client: httpx.AsyncClient, auth: TokenCache, method: str, url: str, **kw):
    backoff = 2
    for attempt in range(6):
        try:
            response = await client.request(method, url, headers=await auth.headers(), **kw)
            if response.status_code == 401:
                auth.refresh_at = 0
            elif response.status_code in (408, 429, 500, 502, 503, 504):
                logger.warning(
                    "BarentsWatch history HTTP %d, retry %d", response.status_code, attempt
                )
            else:
                response.raise_for_status()
                return response
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            logger.warning("BarentsWatch history %s, retry %d", type(exc).__name__, attempt)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 60)
    raise RuntimeError(f"BarentsWatch history request failed: {method} {url.rsplit('/', 3)[-3:]}")


async def stage(settings: Settings, ports: list[tuple], start: datetime, end: datetime, out: Path):
    """ports: (port_id, latitude, longitude, geofence_radius_m)."""
    if not configured(settings):
        raise SystemExit("BarentsWatch credentials are not configured")
    out.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=180), trust_env=False) as client:
        auth = TokenCache(client, settings)

        async def in_area(port, a, b):
            _, lat, lon, radius = port
            async with sem:
                response = await _request(
                    client,
                    auth,
                    "POST",
                    f"{BASE}/mmsiinarea",
                    json={
                        "polygon": circle(lat, lon, radius * 1.25),
                        "msgTimeFrom": iso(a),
                        "msgTimeTo": iso(b),
                    },
                )
            return response.json()

        cache = out / "_vessels.json"
        found: set[int] = set(json.loads(cache.read_text())) if cache.exists() else set()
        jobs = [(port, a, b) for port in ports for a, b in windows(start, end)]
        for index in range(0, 0 if found else len(jobs), 100):
            for ids in await asyncio.gather(*(in_area(*job) for job in jobs[index : index + 100])):
                found.update(i for i in ids if 100_000_000 <= i <= 999_999_999)
            logger.info(
                "area queries %d/%d, %d vessels", min(index + 100, len(jobs)), len(jobs), len(found)
            )

        cache.write_text(json.dumps(sorted(found)))
        done = {int(p.stem) for p in out.glob("[0-9]*.parquet")}
        todo = sorted(found - done)

        async def track(mmsi: int) -> int:
            async with sem:
                response = await _request(
                    client,
                    auth,
                    "GET",
                    f"{BASE}/tracks/{mmsi}/{iso(start)}/{iso(end)}",
                    params={"modelFormat": "Json"},
                )
            raw = out / f"_{mmsi}.json"
            raw.write_bytes(response.content)
            try:
                target = out / f"{mmsi}.parquet"
                return await asyncio.to_thread(_to_parquet, raw, target, start, end)
            finally:
                raw.unlink(missing_ok=True)

        total = 0
        for index in range(0, len(todo), 120):
            results = await asyncio.gather(
                *(track(m) for m in todo[index : index + 120]), return_exceptions=True
            )
            failed = [r for r in results if isinstance(r, Exception)]
            if failed:
                logger.warning("%d track fetches failed; rerun resumes them", len(failed))
            total += sum(r for r in results if isinstance(r, int))
            logger.info("tracks %d/%d, %d positions", min(index + 120, len(todo)), len(todo), total)
        return len(found), total


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ports-db", required=True, help="read-only copy of the hot buffer")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--countries", default="NO,SJ")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    countries = args.countries.split(",")
    with duckdb.connect(args.ports_db, read_only=True, config=duckdb_config()) as db:
        ports = db.execute(
            "SELECT port_id, latitude, longitude, geofence_radius_m FROM ports "
            f"WHERE country_code IN ({','.join('?' * len(countries))}) ORDER BY port_id",
            countries,
        ).fetchall()
    start = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    end = datetime.fromisoformat(args.end).replace(tzinfo=UTC)
    vessels, positions = asyncio.run(stage(Settings(), ports, start, end, args.out))
    print(f"ports={len(ports)} vessels={vessels} positions_this_run={positions}")


if __name__ == "__main__":
    main()
