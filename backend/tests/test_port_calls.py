import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import duckdb
import httpx
import pytest

from app.config import Settings
from app.db.connection import migrate
from app.db.writer import BatchWriter
from app.engines.port_calls import PortCallDetector, PortIndex
from app.ingestion.ports_seeder import _parse_wpi, load_ports
from app.main import create_app
from app.schemas import AISPosition, Port
from app.state.live_store import LiveStore

MMSI = 230031000
START = datetime(2026, 12, 10, tzinfo=UTC)
FIXTURES = Path(__file__).parent / "fixtures/ports"
PORT = Port(
    port_id="UN:FITES",
    name="Test Bay",
    country_code="FI",
    unlocode="FITES",
    latitude=0,
    longitude=0,
    geofence_radius_m=2000,
    source="UNLOCODE",
)


def point(minute, longitude=0, sog=0.0, status=None, latitude=0):
    return AISPosition(
        mmsi=MMSI,
        ts=START + timedelta(minutes=minute),
        latitude=latitude,
        longitude=longitude,
        sog_knots=sog,
        nav_status=status,
        source="test",
    )


@pytest.fixture
def detector(monkeypatch):
    monkeypatch.setenv("PORT_CALL_MIN_DWELL_MIN", "15")
    return PortCallDetector([PORT])


@pytest.mark.parametrize("sog,status", [(1.0, None), (None, 1), (None, 5)])
def test_approach_berth_departure_and_dwell(detector, sog, status):
    underway, event = detector.observe(point(0, 0.1, 8))
    assert (underway.port_state, underway.current_port_id, event) == ("UNDERWAY", None, None)
    approaching, event = detector.observe(point(1, 0.01, 4))
    assert (approaching.port_state, approaching.current_port_id, event) == (
        "APPROACHING",
        PORT.port_id,
        None,
    )
    assert detector.observe(point(3, sog=sog, status=status))[1] is None
    assert detector.observe(point(17, sog=sog, status=status))[1] is None
    berthed, arrival = detector.observe(point(18, sog=sog, status=status), imo=9811000)
    assert (berthed.port_state, berthed.current_port_id) == ("BERTHED", PORT.port_id)
    assert arrival.arrival_ts == point(3).ts
    assert arrival.departure_ts is None
    assert arrival.imo == 9811000
    assert arrival.detection_source == "LOCAL_GEOFENCE"

    underway, departure = detector.observe(point(33, 0.03, 2.0))
    assert (underway.port_state, underway.current_port_id) == ("UNDERWAY", None)
    assert departure.call_id == arrival.call_id
    assert departure.departure_ts == point(33).ts
    assert departure.dwell_hours == 0.5
    assert detector.observe(point(33, 0.03, 2.0)) == (underway, None)


def test_transit_pass_by(detector):
    assert detector.observe(point(0, 0.01, 8))[0].port_state == "APPROACHING"
    assert detector.observe(point(10, 0, 6))[1] is None
    underway, event = detector.observe(point(25, 0.03, 8))
    assert underway.port_state == "UNDERWAY"
    assert event is None


def test_hysteresis_resets_approach_dwell_and_keeps_berth(detector):
    assert detector.observe(point(0))[0].port_state == "APPROACHING"
    # 0.020° is between the 2 km geofence and its 2.5 km exit threshold.
    jitter, event = detector.observe(point(14, 0.020))
    assert jitter.port_state == "APPROACHING"
    assert event is None
    assert detector.observe(point(15))[1] is None
    assert detector.observe(point(29))[1] is None
    assert detector.observe(point(30))[1].arrival_ts == point(15).ts
    assert detector.observe(point(31, 0.020, 3))[0].port_state == "BERTHED"
    assert detector.observe(point(32, 0.030, 1.99))[0].port_state == "BERTHED"
    assert detector.observe(point(33, 0.030, None))[0].port_state == "BERTHED"
    assert detector.observe(point(34, 0.030, 2))[0].port_state == "UNDERWAY"


def test_configured_dwell_and_hydrated_berth(monkeypatch):
    monkeypatch.setenv("PORT_CALL_MIN_DWELL_MIN", "2.5")
    detector = PortCallDetector([PORT])
    detector.observe(point(0))
    assert detector.observe(point(2))[1] is None
    berthed, arrival = detector.observe(point(2.5))

    restarted = PortCallDetector([PORT], latest=[berthed], open_calls=[arrival])
    assert restarted.observe(point(1, 1, 12)) == (berthed, None)
    state, departure = restarted.observe(point(5, 0.03, 2))
    assert state.port_state == "UNDERWAY"
    assert departure.arrival_ts == START
    assert departure.dwell_hours == pytest.approx(5 / 60)


def test_dwell_resets_at_speed_inside_geofence(detector):
    detector.observe(point(0))
    assert detector.observe(point(14, sog=1.1))[1] is None
    assert detector.observe(point(15))[1] is None
    assert detector.observe(point(29))[1] is None
    assert detector.observe(point(30))[1].arrival_ts == point(15).ts


def test_port_index_resolves_nearest_across_antimeridian_near_pole():
    near = PORT.model_copy(update={"longitude": -179.95, "latitude": 89.9})
    far = near.model_copy(update={"port_id": "WPI:2", "latitude": 89.89})
    index = PortIndex([far, near])
    winner, distance = index.nearest(point(0, 179.95, latitude=89.9))
    assert winner == near
    assert distance == pytest.approx(19.4, abs=0.1)
    assert index.nearest(point(0)) is None


def test_seeder_deduplicates_names_by_country_and_distance(caplog):
    ports = {
        port.port_id: port
        for port in load_ports([FIXTURES / "locode.csv"], wpi_file=FIXTURES / "wpi.csv")
    }
    assert set(ports) == {
        "UN:FIXYZ",
        "UN:GHTMS",
        "UN:STALT",
        "UN:STRMT",
        "UN:STTMS",
        "WPI:2",
        "WPI:3",
        "WPI:4",
        "WPI:6",
    }
    merged = ports["UN:STTMS"]
    assert merged.source == "WPI+UNLOCODE"
    assert merged.wpi_number == 1
    assert merged.unlocode == "STTMS"
    assert merged.latitude == 0.34
    assert merged.max_vessel_draft_m == 9.2
    assert merged.geofence_radius_m == 8000
    assert ports["WPI:2"].country_code == "ST"
    assert ports["WPI:2"].unlocode is None
    assert [ports[f"WPI:{i}"].geofence_radius_m for i in [2, 3, 4, 6]] == [5000, 3000, 2000, 2000]
    assert ports["UN:GHTMS"].source == "UNLOCODE"
    assert ports["UN:GHTMS"].geofence_radius_m == 2000
    assert "WPI dead letter" in caplog.text
    assert "UN/LOCODE dead letter" in caplog.text


OFFICIAL_WPI_HEADER = (
    "OID_,World Port Index Number,Main Port Name,UN/LOCODE,Country Code,Latitude,Longitude,"
    "Maximum Vessel Draft (m),Harbor Size,Harbor Type\n"
)
OFFICIAL_WPI_ROWS = (
    "2114.0,28190.0,Helsinki,FI HEL,Finland,60.166666999999997,24.966667000000001,0.0,"
    "Large,Coastal (Breakwater)\n"
    "2412.0,31140.0,Rotterdam,NL RTM,Netherlands,51.899999999999999,4.483333000000000,0.0,"
    "Large,River (Basins)\n"
    "3514.0,50000.0,Keppel - (East Singapore),SGKEP,Singapore,1.283333000000000,"
    "103.849999999999994,0.0,Large,Coastal (Natural)\n"
    "69.0,46870.0,Maputo,MZ MPM,Mozambique,-25.962777778000000,32.544722221999997,12.9,"
    "Medium,Canal or Lake\n"
)


def test_official_nga_wpi_decimal_numbers_and_oid_column():
    ports = {
        port.wpi_number: port
        for port in _parse_wpi(
            OFFICIAL_WPI_HEADER + OFFICIAL_WPI_ROWS, {"finland": "FI", "netherlands": "NL"}
        )
        if port.wpi_number
    }
    assert set(ports) == {28190, 31140, 50000, 46870}
    helsinki = ports[28190]
    assert (helsinki.port_id, helsinki.name) == ("WPI:28190", "Helsinki")
    assert helsinki.country_code == "FI"
    assert helsinki.latitude == pytest.approx(60.166667)
    assert helsinki.longitude == pytest.approx(24.966667)
    assert (helsinki.harbor_size, helsinki.geofence_radius_m) == ("L", 8000)
    assert helsinki.max_vessel_draft_m is None
    assert ports[31140].country_code == "NL"
    assert ports[50000].name == "Keppel - (East Singapore)"
    assert ports[46870].max_vessel_draft_m == 12.9
    assert ports[46870].harbor_size == "M"


@pytest.mark.parametrize("number", ["8225.5", "", "abc", "0.0", "-5.0", "nan", "inf"])
def test_wpi_rejects_non_integral_or_invalid_numbers(number, caplog):
    row = f"1.0,{number},Bad,,Finland,60.1,24.9,0.0,Large,x\n"
    good = "2.0,8225.0,Good,,Finland,60.2,25.0,0.0,Small,x\n"
    ports = _parse_wpi(OFFICIAL_WPI_HEADER + row + good, {"finland": "FI"})
    assert [port.wpi_number for port in ports] == [8225]
    assert "WPI dead letter at CSV row 2" in caplog.text


def test_wpi_country_inferred_by_clear_majority_despite_stray_locode():
    rows = "".join(
        f"{i}.0,{i + 10}.0,Port {i},US ABC,United States,40.{i},-70.1,0.0,Small,x\n"
        for i in range(1, 6)
    ) + "9.0,99.0,Stray,RU LED,United States,40.9,-70.2,0.0,Small,x\n"
    ports = _parse_wpi(OFFICIAL_WPI_HEADER + rows, {})
    assert len(ports) == 6
    assert {port.country_code for port in ports} == {"US"}


def test_wpi_country_left_unresolved_when_locode_prefixes_tie(caplog):
    rows = (
        "1.0,11.0,A,US ABC,Atlantis,40.1,-70.1,0.0,Small,x\n"
        "2.0,12.0,B,RU LED,Atlantis,40.2,-70.2,0.0,Small,x\n"
        "3.0,13.0,C,,Atlantis,40.3,-70.3,0.0,Small,x\n"
    )
    with pytest.raises(ValueError, match="no valid ports"):
        _parse_wpi(OFFICIAL_WPI_HEADER + rows, {})
    assert caplog.text.count("unresolved country code") == 3


def test_wpi_plain_integer_numbers_still_parse():
    row = "1,8225,Good,,Finland,60.2,25.0,0.0,Small,x\n"
    [port] = _parse_wpi(OFFICIAL_WPI_HEADER + row, {"finland": "FI"})
    assert port.wpi_number == 8225


def test_seeder_retries_remote_then_uses_local(monkeypatch):
    monkeypatch.setattr("app.ingestion.ports_seeder.WPI_FILE", FIXTURES / "wpi.csv")
    with (
        patch("app.ingestion.ports_seeder.sleep") as sleep,
        patch.object(httpx.Client, "get") as get,
    ):
        request = httpx.Request("GET", "https://example.test/ports.csv")
        get.return_value = httpx.Response(503, request=request)
        assert load_ports([FIXTURES / "locode.csv"], wpi_url=str(request.url))
        assert get.call_count == 3
        assert [call.args[0] for call in sleep.call_args_list] == [1, 2]


def test_seeder_download_and_headered_locode(tmp_path):
    locodes = tmp_path / "locodes.csv"
    locodes.write_text(
        "Country,Code,Name,Function,Coordinates\n"
        "GB,,United Kingdom,,\n"
        "GB,ABC,Test Port,1-------,5006N 00119W\n"
    )
    request = httpx.Request("GET", "https://example.test/ports.csv")
    response = httpx.Response(
        200,
        request=request,
        text=(
            "WPI Number,Main Port Name,Country Code,Latitude,Longitude,Harbor Size\n"
            "1,Test Port,United Kingdom,50.1,-1.31667,S\n"
        ),
    )
    with patch.object(httpx.Client, "get", return_value=response):
        [port] = load_ports([locodes], wpi_url=str(request.url))
    assert (port.port_id, port.source, port.geofence_radius_m) == ("UN:GBABC", "WPI+UNLOCODE", 3000)


def test_ports_routes():
    async def run(db):
        app = create_app(Settings(enable_digitraffic=False, api_port=8002))
        app.state.store = LiveStore(BatchWriter(db))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(
                "/api/ports", params={"bbox": "170,-10,-170,10", "search": "FITES", "limit": 1}
            )
            assert response.status_code == 200
            [port] = response.json()
            assert port["unlocode"] == "FITES"
            assert port["berthed_vessel_count"] == 1
            assert port["longitude"] == 179
            assert (await client.get("/api/ports", params={"bbox": "0,2,1,1"})).status_code == 422
            assert (await client.get("/api/ports", params={"limit": 501})).status_code == 422
            assert (await client.get("/api/ports/unknown/calls")).status_code == 404
            assert (await client.get("/api/ports/WPI:2/calls")).json() == []
            result = await client.get("/api/ports/UN:FITES/calls")
            assert result.status_code == 200
            active, closed = result.json()
            assert active["departure_ts"] is None
            assert active["arrival_ts"] == "2026-12-10T00:00:00Z"
            assert closed["dwell_hours"] == 1.0
            limited = await client.get("/api/ports/UN:FITES/calls", params={"limit": 1})
            assert limited.json() == [active]

    with duckdb.connect(":memory:") as db:
        migrate(db)
        db.execute(
            """
            INSERT INTO ports (port_id, unlocode, name, country_code, latitude, longitude, source)
            VALUES ('UN:FITES', 'FITES', 'Test Bay', 'FI', 0, 179, 'UNLOCODE'),
                   ('WPI:2', NULL, 'West Port', 'FI', 0, 0, 'WPI');
            INSERT INTO port_calls
                (call_id, mmsi, port_id, arrival_ts, departure_ts, dwell_hours,
                 detection_source)
            VALUES ('open', 230031000, 'UN:FITES', '2026-12-10', NULL, NULL, 'LOCAL_GEOFENCE'),
                   ('closed', 230031001, 'UN:FITES', '2026-12-09', '2026-12-09 01:00:00',
                    1, 'LOCAL_GEOFENCE');
            """
        )
        asyncio.run(run(db))
