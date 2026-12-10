import asyncio
import logging
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from app.ingestion.digitraffic import bootstrap, mqtt_position, rest_position, vessel_metadata

MMSI = 230031000
EPOCH = 1796912051


def feature(longitude=25.55, latitude=59.9):
    return {
        "mmsi": MMSI,
        "type": "Feature",
        "properties": {
            "timestampExternal": EPOCH * 1000 + 234,
            "timestamp": 10,
            "sog": 10.1,
            "cog": 360.0,
            "heading": 511,
            "navStat": 5,
        },
        "geometry": {"type": "Point", "coordinates": [longitude, latitude]},
    }


def test_normalize_rest_and_mqtt_positions():
    rest = rest_position(feature())
    assert rest.ts == datetime.fromtimestamp(EPOCH + 0.234, UTC)
    assert (rest.longitude, rest.latitude) == (25.55, 59.9)
    assert rest.mmsi == MMSI
    assert rest.sog_knots == 10.1
    assert rest.cog_deg is rest.heading_deg is None
    assert rest.nav_status == 5
    raw = {"time": EPOCH, "lat": 61.1, "lon": 21.4, "sog": 102.3, "cog": 83.1, "heading": 82}
    mqtt = mqtt_position(MMSI, raw)
    assert mqtt.ts == datetime.fromtimestamp(EPOCH, UTC)
    assert (mqtt.longitude, mqtt.latitude) == (21.4, 61.1)
    assert mqtt.sog_knots is None
    assert (mqtt.cog_deg, mqtt.heading_deg) == (83.1, 82)
    raw["timestampExternal"] = raw.pop("time") * 1000
    assert mqtt_position(MMSI, raw) == mqtt


@pytest.mark.parametrize(("longitude", "latitude"), [(181, 60), (25, 91), (float("nan"), 60)])
def test_coordinate_dead_letters(longitude, latitude):
    with pytest.raises(ValidationError):
        rest_position(feature(longitude, latitude))
    with pytest.raises(ValidationError):
        mqtt_position(MMSI, {"time": EPOCH, "lat": latitude, "lon": longitude})


def test_normalize_metadata():
    data = {
        "timestamp": EPOCH * 1000,
        "name": "FURUNOP@@",
        "callSign": "OJGJ",
        "destination": " HANKO ",
        "draught": 100,
        "eta": 558348,
        "imo": 0,
    }
    rest, destination, eta = vessel_metadata(
        {
            **data,
            "mmsi": MMSI,
            "shipType": 90,
            "referencePointA": 20,
            "referencePointB": 180,
            "referencePointC": 5,
            "referencePointD": 33,
        }
    )
    mqtt, _, _ = vessel_metadata(
        {
            **data,
            "type": 90,
            "refA": 20,
            "refB": 180,
            "refC": 5,
            "refD": 33,
        },
        MMSI,
    )
    assert mqtt == rest
    assert (rest.name, rest.callsign, rest.imo) == ("FURUNOP", "OJGJ", None)
    assert (rest.ais_ship_type, rest.length_m, rest.beam_m, rest.draught_m) == (90, 200, 38, 10)
    assert (destination, eta) == ("HANKO", "558348")


def test_bootstrap_logs_bad_rows_and_keeps_good_ones(caplog):
    class Store:
        active_feeds = set()
        positions = []

        def position(self, position):
            self.positions.append(position)

    async def run():
        def respond(request):
            return httpx.Response(
                200,
                json={
                    "type": "FeatureCollection",
                    "features": [feature(181), feature()],
                },
            )

        async with httpx.AsyncClient(
            base_url="https://test.invalid/", transport=httpx.MockTransport(respond)
        ) as client:
            store = Store()
            await bootstrap(client, store, "locations")
            assert store.active_feeds == {"digitraffic_rest"}
            assert [point.mmsi for point in store.positions] == [MMSI]

    with caplog.at_level(logging.WARNING):
        asyncio.run(run())
    assert "Digitraffic dead letter source=rest/locations mmsi=230031000" in caplog.text
