import asyncio
import logging
from contextlib import asynccontextmanager, suppress

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import TypeAdapter

from app.api.routes_events import router as events_router
from app.api.routes_ports import router as ports_router
from app.api.routes_recognize import router as recognize_router
from app.api.routes_vessels import router as vessels_router
from app.api.routes_voyages import router as voyages_router
from app.api.ws_live import router as live_router
from app.config import Settings
from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.ingestion import digitraffic
from app.ingestion.ports_seeder import seed_sample_if_empty
from app.schemas import UtcTimestamp
from app.state.live_store import LiveStore

utc_timestamp = TypeAdapter(UtcTimestamp)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        writer = await asyncio.to_thread(BatchWriter.open, settings)
        try:
            await asyncio.to_thread(seed_sample_if_empty, writer)
            store = LiveStore(writer)
            await asyncio.to_thread(store.hydrate)
            app.state.store = store
            stop = asyncio.Event()
            batch_task = asyncio.create_task(writer.run(stop))
            feed_task = (
                asyncio.create_task(digitraffic.run(store)) if settings.enable_digitraffic else None
            )
            try:
                yield
            finally:
                try:
                    if feed_task:
                        feed_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await feed_task
                finally:
                    stop.set()
                    await batch_task
        finally:
            await asyncio.to_thread(writer.db.close)

    app = FastAPI(title="OpenSeaWatch", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()
        ],
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_methods=["GET", "POST"],
    )
    app.include_router(vessels_router)
    app.include_router(voyages_router)
    app.include_router(ports_router)
    app.include_router(events_router)
    app.include_router(recognize_router)
    app.include_router(live_router)

    @app.get("/api/health")
    async def health(request: Request) -> dict:
        store = request.app.state.store
        [counts] = await asyncio.to_thread(
            read_rows,
            store.writer.db,
            """
            SELECT (SELECT count(*) FROM ports) AS port_count,
                   (SELECT count(DISTINCT imo) FROM vessel_emissions_mrv) AS mrv_vessel_count,
                   (SELECT max(last_flushed_ts) FROM lake_watermarks) AS last_lake_flush_ts
            """,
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
            **counts,
        }

    return app


app = create_app()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host=app.state.settings.api_host, port=app.state.settings.api_port)
