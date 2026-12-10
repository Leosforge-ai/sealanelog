import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.ingestion import digitraffic
from app.main import create_app
from app.schemas import Port

MMSI = 230031000
PORT = "UN:FIXYZ"


def test_digitraffic_engines_writer_and_api(tmp_path, monkeypatch):
    app = create_app(
        Settings(
            duckdb_path=tmp_path / "test.duckdb",
            enable_digitraffic=False,
            r2_account_id="",
        )
    )
    start = datetime.now(UTC) - timedelta(hours=8)

    def epoch(hours=0, minutes=0, millis=0):
        at = start + timedelta(hours=hours, minutes=minutes)
        return int(at.timestamp()) * 1_000 + millis

    def metadata(ts, imo):
        return {
            "timestamp": ts,
            "imo": imo,
            "name": "Wave Vessel",
            "shipType": 70,
            "refA": 210,
            "refB": 29,
            "refC": 16,
            "refD": 16,
            "destination": "HELSINKI",
        }

    def location(ts, lat, lon, sog):
        return {"timestampExternal": ts, "lat": lat, "lon": lon, "sog": sog}

    def rest_response(request):
        if request.url.path.endswith("/vessels"):
            payload = [{**metadata(epoch(), 9811000), "mmsi": MMSI}]
        else:
            payload = {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "mmsi": MMSI,
                        "geometry": {"type": "Point", "coordinates": [23, 58]},
                        "properties": {"timestampExternal": epoch(), "sog": 12},
                    }
                ],
            }
        return httpx.Response(200, json=payload)

    async def bootstrap():
        async with httpx.AsyncClient(
            base_url=digitraffic.API_URL,
            transport=httpx.MockTransport(rest_response),
        ) as client:
            for endpoint in ("locations", "vessels"):
                await digitraffic.bootstrap(client, app.state.store, endpoint)

    async def mqtt(*incoming):
        class Broker:
            def __init__(self, *args, **kwargs):
                self.messages = self.deliver()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def subscribe(self, topics):
                assert topics == digitraffic.TOPICS
                return [SimpleNamespace(is_failure=False) for _ in topics]

            async def deliver(self):
                for kind, body in incoming:
                    yield SimpleNamespace(
                        topic=f"vessels-v2/{MMSI}/{kind}",
                        payload=json.dumps(body).encode(),
                    )
                raise asyncio.CancelledError

        with monkeypatch.context() as patch:
            patch.setattr(digitraffic.aiomqtt, "Client", Broker)
            with pytest.raises(asyncio.CancelledError):
                await digitraffic.stream(app.state.store)

    approach = location(epoch(hours=7), 60, 25, 0)
    berth = location(epoch(hours=7, minutes=16), 60, 25, 0)
    departure = location(epoch(hours=7, minutes=19), 60, 27, 15)
    with TestClient(app) as client:
        client.portal.call(bootstrap)
        client.portal.call(
            mqtt,
            ("location", approach),
            ("location", berth),
            ("location", berth),
            ("metadata", metadata(epoch(hours=7, minutes=17), 9074729)),
            ("metadata", metadata(epoch(hours=7, minutes=17), 9811000)),
        )
        [vessel] = client.get("/api/vessels?category=Cargo").json()
        assert (vessel["lon"], vessel["lat"]) == (25, 60)
        assert vessel["flag_iso2"] == "FI"
        assert vessel["glec_vessel_class"] == "container_2000_8000_teu"
        assert vessel["port_state"] == "BERTHED"
        assert vessel["current_port_id"] == PORT
        assert vessel["imo"] == 9074729

    # Lifespan shutdown commits the same transaction used by the periodic writer.
    with TestClient(app) as client:
        [call] = client.get(f"/api/ports/{PORT}/calls").json()
        assert call["departure_ts"] is None
        assert call["imo"] == 9811000
        assert client.get("/api/vessels").json()[0] == vessel
        client.portal.call(mqtt, ("location", departure), ("location", approach))

    with TestClient(app) as client:
        db = app.state.store.writer.db
        assert read_rows(db, "SELECT count(*) AS n FROM ais_positions") == [{"n": 4}]
        assert read_rows(db, "SELECT flag_iso2, glec_vessel_class FROM vessels") == [
            {"flag_iso2": "FI", "glec_vessel_class": "container_2000_8000_teu"},
        ]
        [closed] = client.get(f"/api/ports/{PORT}/calls").json()
        assert closed["call_id"] == call["call_id"]
        assert closed["departure_ts"] is not None
        assert closed["dwell_hours"] == pytest.approx(19 / 60)
        assert client.get("/api/vessels").json()[0]["current_port_id"] is None
        assert client.get("/api/vessels").json()[0]["port_state"] == "UNDERWAY"
        assert {event["event_type"] for event in client.get("/api/anomalies").json()} == {
            "AIS_DARK_GAP",
            "IDENTITY_MISMATCH",
            "IMPOSSIBLE_SPEED",
            "SPOOF_JUMP",
        }


def test_lifespan_preserves_preseeded_local_registry(tmp_path):
    settings = Settings(
        duckdb_path=tmp_path / "test.duckdb",
        enable_digitraffic=False,
        r2_account_id="",
    )
    writer = BatchWriter.open(settings)
    try:
        writer.write_ports(
            [
                Port(
                    port_id="UN:FIHEL",
                    unlocode="FIHEL",
                    name="Helsinki",
                    country_code="FI",
                    latitude=60.16,
                    longitude=24.95,
                    source="UNLOCODE",
                ),
            ]
        )
    finally:
        writer.db.close()

    with TestClient(create_app(settings)) as client:
        [port] = client.get("/api/ports").json()
        assert port["port_id"] == "UN:FIHEL"
        assert port["source"] == "UNLOCODE"
