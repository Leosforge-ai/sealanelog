import asyncio
import threading
from contextlib import asynccontextmanager, suppress

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import TypeAdapter

from app.api.routes_analysis import router as analysis_router
from app.api.routes_events import router as events_router
from app.api.routes_ports import router as ports_router
from app.api.routes_recognize import router as recognize_router
from app.api.routes_replay import router as replay_router
from app.api.routes_vessels import router as vessels_router
from app.api.routes_voyages import router as voyages_router
from app.api.ws_live import router as live_router
from app.blocklist import sync as sync_blocklist
from app.config import Settings
from app.db.connection import read_rows
from app.db.gold import PRUNE_INTERVAL_MIN, make_silver_gold_job, make_silver_prune_job
from app.db.lake_flusher import LakeFlusher, run_periodic
from app.db.writer import BatchWriter
from app.engines import sea_gap
from app.ingestion import (
    barentswatch,
    digitraffic,
    enrichment,
    hk_mardep,
    openwaters,
)
from app.ingestion.port_corrections import correct_registry
from app.ingestion.port_parents import refresh_parents
from app.ingestion.ports_seeder import seed_sample_if_empty
from app.ingestion.replay import Replay
from app.ingestion.supervisor import supervise
from app.logging_config import configure_logging
from app.schemas import UtcTimestamp
from app.state.live_store import LiveStore

utc_timestamp = TypeAdapter(UtcTimestamp)


def periodic_jobs(writer, settings: Settings, lake, halt: threading.Event) -> list:
    """The periodic operations and their intervals in minutes. The Silver prune has its own
    schedule, also when the Silver/Gold job is on, so a long method run never delays the 90-day
    delete."""
    jobs = [(lake.flush, settings.lake_flush_interval_min),
            (lake.snapshot, settings.snapshot_interval_min)]
    if settings.lake_compaction_enabled:
        jobs.append((lake.compact_niced, settings.lake_compaction_interval_min))
    if settings.silver_gold_enabled:
        jobs.append((make_silver_gold_job(writer, settings, halt),
                     settings.silver_gold_interval_min))
    jobs.append((make_silver_prune_job(writer, settings), PRUNE_INTERVAL_MIN))
    if settings.route_repair_idle_release_min > 0:
        def release_route_repair_memory() -> None:
            sea_gap.release_idle(settings.route_repair_idle_release_min)

        jobs.append((release_route_repair_memory, 2))
    return jobs


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        writer = await asyncio.to_thread(BatchWriter.open, settings)
        try:
            await asyncio.to_thread(seed_sample_if_empty, writer)
            await asyncio.to_thread(correct_registry, writer)
            await asyncio.to_thread(refresh_parents, writer)
            store = LiveStore(writer)
            await asyncio.to_thread(store.hydrate)
            app.state.store = store
            lake = app.state.lake = LakeFlusher(writer, settings)
            replay = app.state.replay = Replay(settings.replay_file, store)
            if settings.route_repair_preload:
                # Before the writer runs: a finished leg's repair never waits for the first load.
                await asyncio.to_thread(sea_gap.preload)
            stop = asyncio.Event()
            halt = threading.Event()  # stops a long Silver/Gold step (a method run) at shutdown
            batch_task = asyncio.create_task(writer.run(stop))
            lake_tasks = [asyncio.create_task(sync_blocklist(store, settings, stop))]
            lake_tasks += [asyncio.create_task(run_periodic(operation, stop, interval))
                           for operation, interval in periodic_jobs(writer, settings, lake, halt)]
            feeds = [
                asyncio.create_task(
                    supervise("openwaters", lambda: openwaters.run(store, settings))
                ),
                asyncio.create_task(
                    supervise("barentswatch", lambda: barentswatch.run(store, settings))
                ),
                asyncio.create_task(
                    supervise("sanctions", lambda: enrichment.run_sanctions(store, settings))
                ),
                asyncio.create_task(supervise("replay", replay.run)),
                asyncio.create_task(
                    supervise("hk_mardep", lambda: hk_mardep.run(store, settings))
                ),
            ]
            if settings.enable_digitraffic:
                feeds.append(
                    asyncio.create_task(supervise("digitraffic", lambda: digitraffic.run(store)))
                )
            try:
                yield
            finally:
                try:
                    for task in feeds:
                        task.cancel()
                    for task in feeds:
                        with suppress(asyncio.CancelledError):
                            await task
                finally:
                    stop.set()
                    halt.set()
                    lake.closing.set()
                    finished, _ = await asyncio.wait([batch_task, *lake_tasks])
                    for task in finished:
                        task.result()
                    await asyncio.to_thread(lake.flush)
        finally:
            await asyncio.to_thread(writer.db.close)

    app = FastAPI(title="SeaLaneLog", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()
        ],
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=[
            "CF-Access-Client-Id",
            "CF-Access-Client-Secret",
            "CF-Access-Jwt-Assertion",
        ],
    )
    app.include_router(vessels_router)
    app.include_router(voyages_router)
    app.include_router(ports_router)
    app.include_router(events_router)
    app.include_router(recognize_router)
    app.include_router(replay_router)
    app.include_router(live_router)
    app.include_router(analysis_router)

    @app.get("/api/health")
    async def health(request: Request) -> dict:
        store = request.app.state.store
        [counts] = await asyncio.to_thread(
            read_rows,
            store.writer.db,
            """
            SELECT (SELECT count(*) FROM ports) AS port_count,
                   (SELECT count(DISTINCT imo) FROM vessel_emissions_mrv) AS mrv_vessel_count,
                   (SELECT max(updated_at) FROM lake_watermarks
                     WHERE starts_with(dataset, 'ais_positions/dt=')
                       AND starts_with(last_flush_uri, ?)) AS last_lake_flush_ts
            """,
            [f"{settings.lake_base_uri}/ais/"],
        )
        if ts := counts["last_lake_flush_ts"]:
            counts["last_lake_flush_ts"] = (
                utc_timestamp.validate_python(ts).isoformat().replace("+00:00", "Z")
            )
        return {
            "status": "ok",
            "lake_mode": "r2" if settings.r2_enabled else "local",
            "lake_base_uri": settings.lake_base_uri,
            "live_vessel_count": len(store.latest),
            "active_feeds": sorted(store.active_feeds),
            "openwaters_streams": list(store.openwaters_streams.values()),
            "privacy_dropped": store.privacy.metrics(),
            **counts,
        }

    return app


app = create_app()

if __name__ == "__main__":
    uvicorn.run(
        app, host=app.state.settings.api_host, port=app.state.settings.api_port, access_log=False
    )
