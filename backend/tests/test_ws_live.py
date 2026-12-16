import math
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.ws_live import MAX_VESSELS, Subscription, delta, viewport
from app.config import Settings
from app.main import create_app
from app.schemas import AISPosition, VesselLatestState, VesselStatic
from app.state.live_store import LiveStore

MMSI = 230031000
BBOX = [170, -10, -170, 10]


def test_websocket_snapshot_and_deltas(tmp_path):
    app = create_app(
        Settings(
            duckdb_path=tmp_path / "test.duckdb",
            enable_digitraffic=False,
            r2_account_id="",
            cors_origin_regex=r"https://[a-z]+\.pages\.dev",
        )
    )
    now = datetime.now(UTC)
    east = AISPosition(mmsi=MMSI, ts=now, longitude=175, latitude=1, source="digitraffic")
    west = east.model_copy(update={"mmsi": MMSI + 1, "longitude": -175})
    out_of_view = east.model_copy(update={"mmsi": MMSI + 2, "longitude": 0})

    with TestClient(app) as client:
        # Ship type 90 is "other"; a vessel without a ship type is held out of the API.
        for mmsi, ship_type in ((MMSI, 71), (MMSI + 1, 90), (MMSI + 2, 90)):
            client.portal.call(
                app.state.store.vessel,
                VesselStatic(mmsi=mmsi, ais_ship_type=ship_type, name="Test Ship"),
                None,
                None,
            )
        for point in (east, west, out_of_view):
            client.portal.call(app.state.store.position, point)

        response = client.get("/api/vessels", headers={"Origin": "https://preview.pages.dev"})
        assert response.headers["access-control-allow-origin"] == "https://preview.pages.dev"

        with client.websocket_connect(
            "/ws/live", headers={"Origin": "https://preview.pages.dev"}
        ) as ws:
            ws.send_json({"action": "subscribe", "bbox": BBOX, "categories": ["Cargo"]})
            frame = ws.receive_json()
            assert frame == {
                "type": "snapshot",
                "upserts": [
                    {
                        "mmsi": MMSI,
                        "latitude": 1.0,
                        "longitude": 175.0,
                        "sog": None,
                        "cog": None,
                        "heading": None,
                        "nav_status": None,
                        "ts": now.isoformat(),
                        "category": "Cargo",
                        "name": "Test Ship",
                        "imo": None,
                        "flag_iso2": "FI",
                        "glec_vessel_class": "general_cargo",
                        "port_state": "UNDERWAY",
                        "current_port_id": None,
                        "sanctioned": False,
                        "live_ttw_kg_co2_hr": None,
                        "live_ttw_kg_co2_nm": None,
                        "emissions_basis": None,
                        "stay_type": None,
                        "stay_latitude": None,
                        "stay_longitude": None,
                    }
                ],
                "removed": [],
            }
            assert ws.receive_json() == {"type": "delta", "upserts": [], "removed": []}

            ws.send_json({"action": "subscribe", "bbox": BBOX, "categories": ["Other"]})
            frame = ws.receive_json()
            assert frame["type"] == "delta"
            assert frame["removed"] == [MMSI]
            assert [v["mmsi"] for v in frame["upserts"]] == [MMSI + 1]
            assert frame["upserts"][0]["longitude"] == -175

            ws.send_json({"action": "subscribe", "bbox": BBOX, "categories": []})
            assert ws.receive_json() == {"type": "delta", "upserts": [], "removed": [MMSI + 1]}

            ws.send_json({"action": "subscribe", "bbox": [170, -10, -170, 91]})
            with pytest.raises(WebSocketDisconnect) as error:
                ws.receive_json()
            assert error.value.code == 1008

        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect("/ws/live", headers={"Origin": "https://elsewhere.test"}):
                pass
        assert error.value.code == 1008


def test_viewport_and_delta_cap():
    store = LiveStore(None)
    point = VesselLatestState(
        mmsi=MMSI, ts=datetime.now(UTC), latitude=5, longitude=175, source="digitraffic"
    )
    store.latest.update(
        (mmsi, point.model_copy(update={"mmsi": mmsi}))
        for mmsi in range(MMSI, MMSI + MAX_VESSELS + 1)
    )
    subscription = Subscription(action="subscribe", bbox=BBOX)
    current = viewport(store, subscription)
    assert len(current) == MAX_VESSELS
    previous = {mmsi + MAX_VESSELS: record for mmsi, record in current.items()}
    frame = delta(current, previous)
    assert frame["type"] == "snapshot"
    assert len(frame["upserts"]) == MAX_VESSELS
    assert frame["removed"] == []


@pytest.mark.parametrize(
    ("age", "update", "drawn"),
    [
        (timedelta(hours=23), {"sog_knots": 10.0}, True),
        (timedelta(hours=25), {"sog_knots": 10.0}, False),  # sailing, then unheard: gone
        (timedelta(hours=25), {"sog_knots": None}, False),
        (timedelta(days=6), {"sog_knots": 0.2}, True),  # stopped vessels stay longer
        (timedelta(days=6), {"sog_knots": 1.2, "nav_status": 1}, True),  # swinging at anchor
        (timedelta(days=6), {"sog_knots": 3.0, "port_state": "BERTHED"}, True),
        (timedelta(days=8), {"sog_knots": 0.0, "nav_status": 5}, False),
    ],
)
def test_long_unheard_vessels_leave_the_map(age, update, drawn):
    store = LiveStore(None)
    point = VesselLatestState(
        mmsi=MMSI, ts=datetime.now(UTC) - age, latitude=5, longitude=175, source="digitraffic"
    )
    store.latest[MMSI] = point.model_copy(update=update)
    current = viewport(store, Subscription(action="subscribe", bbox=BBOX))
    assert (MMSI in current) is drawn


def test_a_vessel_at_anchor_is_streamed_at_the_centre_of_its_stay():
    import duckdb

    from app.db.connection import migrate
    from app.db.writer import BatchWriter

    db = duckdb.connect(":memory:")
    migrate(db)
    store = LiveStore(BatchWriter(db))
    store.vessel(VesselStatic(mmsi=MMSI, ais_ship_type=80, length_m=180), None, None)
    start = datetime.now(UTC) - timedelta(hours=2)
    # Anchoring at 0.2 kn, then swinging 150 m round the anchor at 0.6 to 1.2 kn, reported at
    # anchor. The centre is built from the reports below 1 kn; faster ones are held.
    for minute in range(90):
        angle = 2 * math.pi * minute / 45  # two full turns
        store.position(AISPosition(
            mmsi=MMSI, ts=start + timedelta(minutes=minute), source="digitraffic",
            latitude=5 + 150 * math.cos(angle) / 111_195, longitude=175 + 150 * math.sin(angle)
            / 111_195, sog_knots=0.2 if minute < 20 else (0.6, 1.2)[minute % 2], nav_status=1,
        ))  # fmt: skip
    record = viewport(store, Subscription(action="subscribe", bbox=BBOX))[MMSI]
    assert record["stay_type"] == "anchorage"
    centre_m = math.hypot(record["stay_latitude"] - 5, record["stay_longitude"] - 175) * 111_195
    raw_m = math.hypot(record["latitude"] - 5, record["longitude"] - 175) * 111_195
    assert centre_m < 60 < raw_m
    track = store.cleaned_track(MMSI)
    assert len(track) == 2 and track[0][1:3] == track[1][1:3]  # one point per end of the stay
    db.close()
