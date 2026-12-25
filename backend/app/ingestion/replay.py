"""Play timestamped DMA CSV or NOAA GeoParquet through the AIS intake."""

import argparse
import asyncio
import logging
from bisect import bisect_right
from collections.abc import Iterator
from datetime import datetime, timedelta
from itertools import islice
from math import isfinite
from pathlib import Path
from typing import Annotated, Literal

import duckdb
from pydantic import BaseModel, Field, ValidationError

from app.config import ROOT, Settings
from app.db.connection import duckdb_config
from app.db.lake_flusher import LakeFlusher
from app.db.writer import BatchWriter
from app.engines.port_calls import PortCallDetector
from app.ingestion.historical_backfill import EXCLUDED_DMA_TYPES
from app.ingestion.ports_seeder import seed_sample_if_empty
from app.schemas import AISPosition, UtcTimestamp
from app.state.live_store import LiveStore

logger = logging.getLogger(__name__)


def positions(path: Path, settings: Settings | None = None) -> Iterator[AISPosition]:
    parquet = path.suffix.lower() in {".parquet", ".geoparquet"}
    if not parquet and path.suffix.lower() != ".csv":
        raise ValueError("Replay expects a DMA .csv or NOAA .parquet/.geoparquet file")
    if not path.is_file():
        raise ValueError("Replay file is missing")
    with duckdb.connect(config=duckdb_config(settings)) as db:
        if parquet:
            db.execute("INSTALL spatial")
            db.execute("LOAD spatial")
        source = "read_parquet(?)" if parquet else "read_csv_auto(?, all_varchar = true)"
        columns = {
            "".join(c for c in name.lower() if c.isalnum()): (name, dtype)
            for name, dtype, *_ in db.execute(f"DESCRIBE FROM {source}", [str(path)]).fetchall()
        }

        def column(*names: str) -> str:
            for name in names:
                if name in columns:
                    escaped = columns[name][0].replace('"', '""')
                    return f'"{escaped}"'
            return "NULL"

        mmsi = column("mmsi")
        ts = column("basedatetime", "timestamp", "datetime", "datetimeutc", "time", "ts")
        lat, lon = column("latitude", "lat"), column("longitude", "lon", "long")
        if parquet and (lat == "NULL" or lon == "NULL"):
            geometry = column("geometry", "geom")
            if geometry != "NULL":
                kind = (columns.get("geometry") or columns["geom"])[1]
                if kind == "BLOB":
                    geometry = f"ST_GeomFromWKB({geometry})"
                lat, lon = f"TRY(ST_Y({geometry}))", f"TRY(ST_X({geometry}))"
        if "NULL" in {mmsi, ts, lat, lon}:
            raise ValueError("Replay requires MMSI, a timestamp, and coordinates or point geometry")
        database_ts = f"TRY_CAST({ts} AS TIMESTAMPTZ)"
        if not parquet:
            database_ts = f"""
                COALESCE(try_strptime({ts}, ['%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M:%S.%f'])
                         ::TIMESTAMPTZ, {database_ts})
            """
        nav = column("navigationalstatus", "navstatus", "status")
        sog, cog, heading = column("sog"), column("cog"), column("heading", "trueheading")
        destination = column("destination")
        # Same exclusions as the live feeds: Class B, military, sailing and leisure craft.
        keep = ["TRUE"]
        if (mobile := column("typeofmobile")) != "NULL":
            keep.append(f"coalesce(nullif(trim({mobile}), ''), 'Class A') = 'Class A'")
        if (kind := column("shiptype", "vesseltype")) != "NULL":
            labels = ", ".join(f"'{label}'" for label in sorted(EXCLUDED_DMA_TYPES))
            keep.append(
                f"coalesce(TRY_CAST({kind} AS INTEGER), 0) NOT IN (35, 36, 37) "
                f"AND coalesce(trim({kind}::VARCHAR), '') NOT IN ({labels})"
            )
        db.execute(
            f"""
            SELECT {mmsi} AS mmsi, CAST({database_ts} AS TIMESTAMP) AS ts,
                   {lat} AS latitude, {lon} AS longitude,
                   nullif(nullif(TRY_CAST({sog} AS DOUBLE), 102.3), 102.4) AS sog_knots,
                   nullif(TRY_CAST({cog} AS DOUBLE), 360) AS cog_deg,
                   nullif(TRY_CAST({heading} AS DOUBLE), 511) AS heading_deg,
                   COALESCE(TRY_CAST({nav} AS INTEGER), CASE lower(trim({nav}::VARCHAR))
                       WHEN 'moored' THEN 5 WHEN 'at anchor' THEN 1 END) AS nav_status,
                   {destination} AS destination
            FROM {source} WHERE {' AND '.join(keep)} ORDER BY ts, mmsi
            """,
            [str(path)],
        )
        fields = [item[0] for item in db.description]
        skipped, accepted = 0, 0
        while rows := db.fetchmany(2048):
            for row in rows:
                try:
                    point = AISPosition(
                        **dict(zip(fields, row, strict=True)),
                        source="noaa_replay" if parquet else "dma_replay",
                    )
                except ValidationError:
                    skipped += 1
                else:
                    accepted += 1
                    yield point
        if skipped:
            logger.warning("Replay dead letters: discarded %d invalid AIS rows", skipped)
        if not accepted:
            raise ValueError("Replay file contained no valid AIS positions")


def replay_store(live: LiveStore) -> LiveStore:
    store = LiveStore(live.writer, historical=True, privacy=live.privacy)
    store.vessels = live.vessels
    store.port_calls = PortCallDetector(())
    store.port_calls.index = live.port_calls.index
    return store


class ReplayControl(BaseModel):
    action: Literal["play", "pause", "seek", "live"]
    speed: Annotated[float, Field(gt=0, le=3600, allow_inf_nan=False)] = 60
    timestamp: UtcTimestamp | None = None


class Replay:
    """One operator-controlled replay of the configured server-side extract."""

    def __init__(self, path: Path | None, live: LiveStore):
        self.path = ROOT / path if path else None
        self.live = live
        self.store = replay_store(live) if self.path else None
        self.points: list[AISPosition] = []
        self.times: list[datetime] = []
        self.cursor = 0
        self.timestamp: datetime | None = None
        self.target: datetime | None = None
        self.active = False
        self.playing = False
        self.speed = 60.0
        self.error: str | None = None

    def control(self, command: ReplayControl) -> None:
        if command.action == "live":
            self.active = self.playing = False
        elif command.action == "pause":
            self.playing = False
        elif command.action == "seek":
            if not self.times or command.timestamp is None:
                raise ValueError("Seek requires a timestamp and a loaded replay")
            self.active = True
            self.playing = False
            self.target = min(max(command.timestamp, self.times[0]), self.times[-1])
        else:
            if not self.times:
                raise ValueError("Replay is unavailable or still loading")
            self.active = self.playing = True
            self.speed = command.speed
            if self.cursor == len(self.points):
                self.target = self.times[0]

    async def run(self) -> None:
        if not self.path:
            return
        try:
            self.points = await asyncio.to_thread(
                lambda: list(positions(self.path, self.live.writer.settings))
            )
        except (duckdb.Error, OSError, ValueError):
            logger.exception("Could not load configured replay file")
            self.error = "Could not read the replay file"
            return
        self.times = [point.ts for point in self.points]
        self.timestamp = self.times[0]
        loop = asyncio.get_running_loop()
        previous = loop.time()
        while True:
            await asyncio.sleep(0.1)
            now = loop.time()
            if self.active:
                if self.target is not None:
                    if self.target <= self.timestamp:
                        self.store = replay_store(self.live)
                        self.cursor = 0
                    self.timestamp, self.target = self.target, None
                elif self.playing:
                    elapsed = timedelta(seconds=(now - previous) * self.speed)
                    self.timestamp = min(self.times[-1], self.timestamp + elapsed)
                end = bisect_right(self.times, self.timestamp, lo=self.cursor)
                # Catch up in bounded batches so seeking leaves the service responsive.
                for point in self.points[self.cursor : min(self.cursor + 512, end)]:
                    self.store.position(point)
                    self.cursor += 1
                if self.cursor == len(self.points):
                    self.playing = False
            previous = now


async def run_file(path: Path, speed: float, store: LiveStore) -> None:
    stream = positions(path, store.writer.settings)
    loop = asyncio.get_running_loop()
    origin = None
    clock = loop.time()
    try:
        # Keep DuckDB scans and sorts off the event loop, and stream large CLI extracts.
        while chunk := await asyncio.to_thread(lambda: list(islice(stream, 2048))):
            for point in chunk:
                if origin is None:
                    origin = point.ts
                    clock = loop.time()
                delay = (point.ts - origin).total_seconds() / speed - (loop.time() - clock)
                if delay > 0:
                    await asyncio.sleep(delay)
                store.position(point)
    finally:
        if not stream.gi_running:
            stream.close()


async def _cli(path: Path, speed: float) -> None:
    settings = Settings()
    writer = BatchWriter.open(settings)
    try:
        seed_sample_if_empty(writer)
        live = LiveStore(writer)
        live.hydrate()
        stop = asyncio.Event()
        batch = asyncio.create_task(writer.run(stop))
        try:
            await run_file(path, speed, replay_store(live))
        finally:
            stop.set()
            await batch
            await asyncio.to_thread(LakeFlusher(writer, settings).flush)
    finally:
        writer.db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--speed", type=float, default=60)
    args = parser.parse_args()
    if not isfinite(args.speed) or args.speed <= 0:
        parser.error("--speed must be a positive finite multiplier")
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(_cli(args.file, args.speed))
    except (duckdb.Error, OSError, ValueError) as exc:
        parser.exit(1, f"Replay failed: {exc}\n")


if __name__ == "__main__":
    main()
