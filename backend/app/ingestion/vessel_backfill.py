"""Weekly backfill of static vessel data (name, IMO, call sign, type, size) by MMSI.

Some vessels reach Gold with an MMSI only: an event whose ship never sent static data (a stub), or
a vessel row without a name or type. Once a week this asks an open, documented API for them. No
website is scraped: the only source is Digitraffic's AIS vessels endpoint, which the project
already uses and which is open under CC BY 4.0. The source is pluggable (``StaticSource``), so
another open API can be added after its terms are checked.

The pass is polite by design: small batches, a delay between requests, a timeout, a stop on any
rate limit or server error (nothing is retried before the next day), and no repeat of an MMSI inside
``ENRICH_BACKFILL_RETRY_DAYS``. Blocklisted vessels are never asked about. Results go through
``LiveStore.vessel``, so the privacy filter (Class B, leisure, military, non-vessels) and the single
writer apply exactly as for the live feeds.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Protocol

import duckdb
import httpx

from app.config import Settings
from app.db.gold import ensure_gold_schema
from app.ingestion.digitraffic import API_URL, USER_HEADER, vessel_metadata
from app.schemas import VesselStatic
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)
CHECK_MINUTES = 60
Static = tuple[VesselStatic, str | None, str | None]


class StaticSource(Protocol):
    name: str

    async def fetch(self, client: httpx.AsyncClient, mmsi: int) -> Static | None:
        """The vessel's static data, or None when the source does not know it."""


class RateLimited(Exception):
    """The source asked us to slow down or failed: stop this pass."""


class DigitrafficVessels:
    """``GET /api/ais/v1/vessels/{mmsi}`` of Fintraffic's open AIS API (CC BY 4.0)."""

    name = "digitraffic_vessels"

    async def fetch(self, client: httpx.AsyncClient, mmsi: int) -> Static | None:
        response = await client.get(f"{API_URL}vessels/{mmsi}")
        if response.status_code == 404:
            return None
        if response.status_code == 429 or response.status_code >= 500:
            raise RateLimited(f"HTTP {response.status_code}")
        response.raise_for_status()
        static = vessel_metadata(response.json())
        if static[0].mmsi != mmsi:
            raise ValueError("The source answered for another MMSI")
        return static


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def is_due(db: duckdb.DuckDBPyConnection, source: str, interval_days: int, now=None) -> bool:
    last = db.execute(
        "SELECT max(attempted_at) FROM enrichment_attempts WHERE source = ?", [source]
    ).fetchone()[0]
    return last is None or last <= (now or _now()) - timedelta(days=interval_days)


def candidates(
    db: duckdb.DuckDBPyConnection, source: str, limit: int, retry_days: int, now=None
) -> list[int]:
    """Vessels with an MMSI but missing static data, not blocklisted, not asked about lately."""
    rows = db.execute(
        """
        SELECT m FROM (
            SELECT mmsi AS m FROM vessel_history
            WHERE is_stub AND mmsi IS NOT NULL
              AND mmsi NOT IN (SELECT mmsi FROM vessels WHERE name IS NOT NULL
                               AND ais_ship_type IS NOT NULL)
            UNION
            SELECT mmsi FROM vessels WHERE name IS NULL OR ais_ship_type IS NULL
        )
        WHERE m NOT IN (SELECT mmsi FROM mmsi_blocklist)
          AND m NOT IN (SELECT mmsi FROM enrichment_attempts
                        WHERE source = ? AND attempted_at > ?)
        ORDER BY m LIMIT ?
        """,
        [source, (now or _now()) - timedelta(days=retry_days), limit],
    ).fetchall()
    return [row[0] for row in rows]


def _record(db: duckdb.DuckDBPyConnection, mmsi: int, source: str, outcome: str) -> None:
    db.execute(
        "INSERT OR REPLACE INTO enrichment_attempts VALUES (?, ?, ?, ?)",
        [mmsi, source, _now(), outcome],
    )


async def run_pass(
    store: LiveStore, settings: Settings, client: httpx.AsyncClient, source: StaticSource,
    *, sleep=asyncio.sleep,
) -> dict[str, int]:
    """One bounded pass over the candidates. Returns counts per outcome."""
    writer = store.writer
    await asyncio.to_thread(writer.serialized, ensure_gold_schema)
    todo = await asyncio.to_thread(
        writer.serialized,
        lambda db: candidates(
            db, source.name, settings.enrich_backfill_batch, settings.enrich_backfill_retry_days
        ),
    )
    counts = {"asked": 0, "filled": 0, "not_found": 0, "failed": 0}
    for mmsi in todo:
        if mmsi in store.privacy.blocked:
            continue
        try:
            result = await source.fetch(client, mmsi)
        except RateLimited as error:
            logger.warning("Vessel backfill stopped: %s", error)
            counts["failed"] += 1
            break
        except (httpx.HTTPError, ValueError, OverflowError) as error:
            logger.warning("Vessel backfill: %s failed: %s", source.name, type(error).__name__)
            counts["failed"] += 1
            outcome = "failed"
        else:
            counts["asked"] += 1
            if result is None:
                counts["not_found"] += 1
                outcome = "not_found"
            else:
                store.vessel(*result)  # the privacy filter and the single writer apply
                counts["filled"] += 1
                outcome = "filled"
        await asyncio.to_thread(
            writer.serialized, lambda db, m=mmsi, o=outcome: _record(db, m, source.name, o)
        )
        await sleep(settings.enrich_backfill_delay_s)
    return counts


async def run(
    store: LiveStore, settings: Settings, stop: asyncio.Event,
    source: StaticSource | None = None,
) -> None:
    """Check hourly whether the weekly pass is due and run it. Used when Silver/Gold are enabled."""
    source = source or DigitrafficVessels()
    async with httpx.AsyncClient(
        headers={**USER_HEADER, "Accept-Encoding": "gzip"}, timeout=8
    ) as client:
        while not stop.is_set():
            writer = store.writer
            await asyncio.to_thread(writer.serialized, ensure_gold_schema)
            due = await asyncio.to_thread(
                writer.serialized,
                lambda db: is_due(db, source.name, settings.enrich_backfill_interval_days),
            )
            if due:
                counts = await run_pass(store, settings, client, source)
                logger.info("Vessel backfill pass: %s", counts)
            try:
                await asyncio.wait_for(stop.wait(), timeout=CHECK_MINUTES * 60)
            except TimeoutError:
                pass
