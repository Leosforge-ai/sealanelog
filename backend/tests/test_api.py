import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx

from app.config import Settings
from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.ingestion.port_parents import refresh_parents
from app.main import create_app
from app.schemas import AISPosition, VesselLatestState, VesselStatic

MMSI = 230031000


@asynccontextmanager
async def api(settings):
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client, app.state.store


def position(ts):
    return AISPosition(
        mmsi=MMSI,
        ts=ts,
        latitude=59.9,
        longitude=25.55,
        sog_knots=5,
        source="digitraffic",
    )


def test_api_serves_live_before_flush_and_hydrates_after_restart(tmp_path):
    settings = Settings(
        duckdb_path=tmp_path / "test.duckdb", enable_digitraffic=False, r2_account_id=""
    )
    ts = datetime.now(UTC)

    async def run():
        async with api(settings) as (client, store):
            store.vessel(
                VesselStatic(
                    mmsi=MMSI,
                    name="Test Vessel",
                    ais_ship_type=70,
                    imo=9811000,
                    vessel_category="Cargo",
                    first_seen_at=ts,
                    last_updated_at=ts,
                ),
                "HANKO",
                None,
            )
            store.position(position(ts))
            store.position(position(ts - timedelta(minutes=5)))
            store.position(position(ts))
            store.position(position(ts - timedelta(hours=25)))

            store.openwaters_streams["1/2"] = {"stream": "1/2", "msg_per_s": 49.9, "thinned": True}
            health = await client.get("/api/health", headers={"Origin": "http://localhost:5173"})
            assert health.headers["access-control-allow-origin"] == "http://localhost:5173"
            assert health.json() == {
                "status": "ok",
                "lake_mode": "local",
                "lake_base_uri": settings.lake_base_uri,
                "live_vessel_count": 1,
                "active_feeds": [],
                "openwaters_streams": [{"stream": "1/2", "msg_per_s": 49.9, "thinned": True}],
                "port_count": 9,
                "privacy_dropped": {
                    "blocklist": 0, "not_a_vessel": 0, "class_b": 0, "military": 0, "leisure": 0,
                    "held_unknown_type": 0,
                },
                "mrv_vessel_count": 0,
                "last_lake_flush_ts": None,
            }
            result = (
                await client.get(
                    "/api/vessels",
                    params={
                        "bbox": "25,59,26,60",
                        "category": "Cargo",
                        "search": "test vessel",
                    },
                )
            ).json()
            assert len(result) == 1
            assert (result[0]["mmsi"], result[0]["lon"], result[0]["lat"]) == (MMSI, 25.55, 59.9)
            assert (
                await client.get("/api/vessels", params={"bbox": "170,-90,-170,90"})
            ).json() == []
            assert (
                await client.get("/api/vessels", params={"bbox": "25,60,26,59"})
            ).status_code == 422
            assert (await client.get("/api/vessels/999999999")).status_code == 404

            detail = (await client.get(f"/api/vessels/{MMSI}")).json()
            assert detail["latest_position"]["destination"] == "HANKO"
            assert detail["latest_position"]["ts"] == ts.isoformat().replace("+00:00", "Z")
            assert detail["latest_position"]["longitude"] == 25.55
            assert len(detail["track"]) == 2
            assert detail["track"][0][2] < detail["track"][1][2]
            assert detail["track"][0][:2] == [25.55, 59.9]
            assert detail["port_calls"] == detail["anomalies"] == []
            live = detail["emissions"]["live_estimate"]
            assert live["emissions_basis"] == "AIS_PHYSICS"
            assert live["live_ttw_kg_co2_hr"] == result[0]["live_ttw_kg_co2_hr"] > 0
            assert detail["emissions"]["verified_mrv"] == []

        async with api(settings) as (client, store):
            assert (await client.get("/api/vessels", params={"search": "9811000"})).json()[0][
                "mmsi"
            ] == MMSI
            assert (await client.get(f"/api/vessels/{MMSI}")).json()["track"] == detail["track"]
            assert read_rows(store.writer.db, "SELECT count(*) AS n FROM ais_positions") == [
                {"n": 3}
            ]

    asyncio.run(run())


def test_batch_deduplication_and_monotonic_latest(tmp_path):
    ts = datetime.now(UTC)
    older = ts - timedelta(hours=1)
    writer = BatchWriter.open(Settings(duckdb_path=tmp_path / "test.duckdb", r2_account_id=""))
    try:

        async def run():
            writer.position(position(ts))
            writer.snapshot(VesselLatestState.model_validate(position(ts).model_dump()))
            await writer._flush()
            writer.position(position(ts))
            writer.position(position(older))
            writer.snapshot(VesselLatestState.model_validate(position(older).model_dump()))
            await writer._flush()

        asyncio.run(run())
        assert read_rows(writer.db, "SELECT ts FROM ais_positions ORDER BY ts") == [
            {"ts": older.replace(tzinfo=None)},
            {"ts": ts.replace(tzinfo=None)},
        ]
        assert read_rows(writer.db, "SELECT ts FROM vessel_latest_state") == [
            {"ts": ts.replace(tzinfo=None)}
        ]
    finally:
        writer.db.close()


def test_vessel_detail_reports_port_calls_with_port_names(tmp_path):
    settings = Settings(
        duckdb_path=tmp_path / "test.duckdb", enable_digitraffic=False, r2_account_id=""
    )
    start = datetime.now(UTC) - timedelta(hours=1)

    async def run():
        async with api(settings) as (client, store):
            port = next(iter(store.port_calls.index.by_id.values()))
            store.vessel(VesselStatic(mmsi=MMSI, ais_ship_type=70), None, None)
            for minute in range(0, 40, 5):
                store.position(
                    AISPosition(
                        mmsi=MMSI,
                        ts=start + timedelta(minutes=minute),
                        latitude=port.latitude,
                        longitude=port.longitude,
                        sog_knots=0.1,
                        source="digitraffic",
                    )
                )
            await store.writer._flush()
            calls = (await client.get(f"/api/vessels/{MMSI}")).json()["port_calls"]
            assert [(c["port_id"], c["departure_ts"]) for c in calls] == [(port.port_id, None)]
            assert calls[0]["port_name"] == port.name
            assert calls[0]["port_country"] == port.country_code
            # Stored with its terminal and main port as it was written.
            link = read_rows(store.writer.db, "SELECT parent_port_id FROM port_parents"
                             " WHERE port_id = ?", [port.port_id])
            parent = link[0]["parent_port_id"] if link else port.port_id
            assert calls[0]["parent_port_id"] == parent
            assert read_rows(store.writer.db, "SELECT port_id, parent_port_id"
                             " FROM port_call_parents") == [
                {"port_id": port.port_id, "parent_port_id": parent}]

    asyncio.run(run())



def test_ports_in_a_crowded_view_put_active_and_large_harbours_first(tmp_path):
    settings = Settings(
        duckdb_path=tmp_path / "test.duckdb", enable_digitraffic=False, r2_account_id=""
    )
    recent = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)

    def seed(db):
        db.execute("DELETE FROM ports")
        rows = [(f"P{i:03d}", f"Aaa {i:03d}", None) for i in range(10)]
        rows += [("BIG", "Zzz Large", "L"), ("BUSY", "Zzz Busy", None)]
        db.executemany(
            "INSERT INTO ports (port_id, name, country_code, latitude, longitude, harbor_size, "
            "source) VALUES (?, ?, 'FI', 60.0, 24.0, ?, 'TEST')", rows,
        )
        db.execute(
            "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, departure_ts, "
            "detection_source) VALUES ('c1', 230000001, 'BUSY', ?, ?, 'LOCAL_GEOFENCE')",
            [recent, recent + timedelta(hours=3)],
        )

    async def run():
        async with api(settings) as (client, store):
            store.writer.serialized(seed)
            ports = (await client.get("/api/ports?bbox=23,59,25,61&limit=3")).json()
            # Activity first, then harbour size, then name (it used to be name only).
            assert [p["port_id"] for p in ports] == ["BUSY", "BIG", "P000"]

    asyncio.run(run())


def test_a_terminal_shows_its_main_port_and_the_main_port_its_terminals_calls(tmp_path):
    settings = Settings(
        duckdb_path=tmp_path / "test.duckdb", enable_digitraffic=False, r2_account_id=""
    )
    recent = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)

    def seed(db):
        db.execute("DELETE FROM ports")
        db.executemany(
            "INSERT INTO ports (port_id, name, country_code, latitude, longitude, harbor_size, "
            "geofence_radius_m, source) VALUES (?, ?, 'BE', ?, 4.4, ?, ?, 'TEST')",
            [("UN:BEANR", "Antwerpen", 51.2167, "L", 8000),
             ("UN:BEDEL", "Doel", 51.3167, None, 2000)],
        )
        db.execute(
            "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, departure_ts, "
            "detection_source) VALUES ('c1', 230000001, 'UN:BEDEL', ?, ?, 'LOCAL_GEOFENCE')",
            [recent, recent + timedelta(hours=3)],
        )

    async def run():
        async with api(settings) as (client, store):
            store.writer.serialized(seed)
            refresh_parents(store.writer)
            ports = {p["port_id"]: p for p in
                     (await client.get("/api/ports?bbox=3,50,6,52")).json()}
            assert (ports["UN:BEDEL"]["parent_name"], ports["UN:BEDEL"]["parent_link"]) == (
                "Antwerpen", "hand")
            assert ports["UN:BEANR"]["terminal_count"] == 1
            [call] = (await client.get("/api/ports/UN:BEANR/calls")).json()
            assert (call["port_id"], call["port_name"], call["parent_port_id"]) == (
                "UN:BEDEL", "Doel", "UN:BEANR")

    asyncio.run(run())


def test_a_merged_duplicate_is_hidden_and_its_calls_count_for_the_merged_port(tmp_path):
    settings = Settings(
        duckdb_path=tmp_path / "test.duckdb", enable_digitraffic=False, r2_account_id=""
    )
    recent = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=5)

    def seed(db):
        db.execute("DELETE FROM ports")
        db.executemany(
            "INSERT INTO ports (port_id, wpi_number, name, country_code, latitude, longitude,"
            " harbor_size, geofence_radius_m, source) VALUES (?, 50000, ?, 'SG', 1.2833, 103.85,"
            " 'L', 8000, ?)",
            [("UN:SGSIN", "Singapore", "WPI+UNLOCODE"),
             ("WPI:50000", "Keppel - (East Singapore)", "WPI")],
        )
        db.execute(
            "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, detection_source)"
            " VALUES ('c1', 563000001, 'WPI:50000', ?, 'LOCAL_GEOFENCE')", [recent])

    async def run():
        async with api(settings) as (client, store):
            store.writer.serialized(seed)
            ports = (await client.get("/api/ports?bbox=103,1,105,2")).json()
            assert [(p["port_id"], p["berthed_vessel_count"]) for p in ports] == [
                ("UN:SGSIN", 1)]
            [call] = (await client.get("/api/ports/UN:SGSIN/calls")).json()
            assert call["call_id"] == "c1"

    asyncio.run(run())
