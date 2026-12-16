"""Legs between port calls: shifts inside overlapping port areas, labels, round trips."""

from datetime import datetime, timedelta

import duckdb
import pytest

from app.db.connection import migrate
from app.db.legs import classify_pending, eta_text, vessel_legs

MMSI = 230000001
T0 = datetime(2026, 12, 14, 12)
M_PER_DEG = 111_195.0
# Big port A and small port B 2 km apart (their 2 km areas overlap); C far away.
PORTS = {
    "UN:AAAAA": ("Alpha", 60.0, 24.0, "L"),
    "UN:BBBBB": ("Beta", 60.0 + 2000 / M_PER_DEG, 24.0, None),
    "UN:CCCCC": ("Gamma", 61.0, 24.0, "M"),
}


@pytest.fixture
def db():
    connection = duckdb.connect(":memory:")
    migrate(connection)
    for port_id, (name, lat, lon, size) in PORTS.items():
        connection.execute(
            "INSERT INTO ports (port_id, unlocode, name, country_code, latitude, longitude,"
            " harbor_size, geofence_radius_m, source)"
            " VALUES (?, ?, ?, 'FI', ?, ?, ?, 2000, 'UNLOCODE')",
            [port_id, port_id[3:], name, lat, lon, size],
        )
    yield connection
    connection.close()


def call(db, port, arrival, departure, mmsi=MMSI):
    call_id = f"{mmsi}:{port}:{arrival.isoformat()}"
    db.execute(
        "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, departure_ts,"
        " detection_source) VALUES (?, ?, ?, ?, ?, 'LOCAL_GEOFENCE')",
        [call_id, mmsi, port, arrival, departure],
    )
    return call_id


def leg(db, origin, dest, departure, arrival, nm, co2=1.0, mmsi=MMSI):
    voyage_id = f"{origin}>{dest}"
    db.execute(
        "INSERT INTO voyages (voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts,"
        " arrival_ts, actual_sailed_km, actual_sailed_nm, estimated_voyage_ttw_t_co2,"
        " intensity_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'AIS_PHYSICS')",
        [voyage_id, mmsi, origin.split(":")[1] + ":" + origin.split(":")[2],
         dest.split(":")[1] + ":" + dest.split(":")[2], departure, arrival, nm * 1.852, nm, co2],
    )  # fmt: skip
    return voyage_id


def positions(db, start, minutes, north_m, mmsi=MMSI):
    """One position a minute, moving north from port A to ``north_m`` metres and back."""
    rows = []
    for i in range(minutes + 1):
        north = north_m * (1 - abs(2 * i / minutes - 1))
        latitude = 60.0 + north / M_PER_DEG
        rows.append((mmsi, start + timedelta(minutes=i), latitude, 24.0, "digitraffic"))
    db.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, source) VALUES (?, ?, ?, ?, ?)",
        rows,
    )


def three_calls(db, hop_north_m):
    """C -> B, then B -> A (a hop that reaches ``hop_north_m`` north of A), then A -> C."""
    c1 = call(db, "UN:CCCCC", T0 - timedelta(hours=10), T0 - timedelta(hours=6))
    b = call(db, "UN:BBBBB", T0 - timedelta(hours=1), T0)
    a = call(db, "UN:AAAAA", T0 + timedelta(minutes=20), T0 + timedelta(hours=3))
    c2 = call(db, "UN:CCCCC", T0 + timedelta(hours=9), None)
    leg(db, c1, b, T0 - timedelta(hours=6), T0 - timedelta(hours=1), 60.0, co2=5.0)
    hop = leg(db, b, a, T0, T0 + timedelta(minutes=20), 1.5, co2=0.1)
    leg(db, a, c2, T0 + timedelta(hours=3), T0 + timedelta(hours=9), 60.0, co2=5.0)
    positions(db, T0, 20, hop_north_m)
    return hop


def test_a_hop_that_never_left_the_port_areas_is_a_shift_labelled_with_the_bigger_port(db):
    hop = three_calls(db, hop_north_m=2500)  # inside B's area, which reaches 4 km north of A
    assert classify_pending(db) == {"hot": 1, "lake": 0}
    legs = vessel_legs(db, MMSI)["legs"]
    assert [(x["kind"], x["from"]["port_id"], x["to"]["port_id"]) for x in legs] == [
        ("voyage", "UN:AAAAA", "UN:CCCCC"),
        ("shift", "UN:AAAAA", "UN:AAAAA"),
        ("voyage", "UN:CCCCC", "UN:AAAAA"),
    ]
    assert legs[1]["voyage_id"] == hop and legs[1]["shift_decided_by"] == "positions"
    assert legs[1]["from_original"]["name"] == "Beta" and legs[2]["to_original"]["name"] == "Beta"
    assert sum(x["ttw_t_co2"] for x in legs) == pytest.approx(10.1)  # the shift keeps its CO2


def test_a_hop_that_left_both_port_areas_stays_a_voyage(db):
    three_calls(db, hop_north_m=6000)  # beyond both 2 km areas
    classify_pending(db)
    legs = vessel_legs(db, MMSI)["legs"]
    assert [x["kind"] for x in legs] == ["voyage", "voyage", "voyage"]
    assert legs[1]["from"]["port_id"] == "UN:BBBBB" and legs[1]["from_original"] is None


@pytest.mark.parametrize(("nm", "kind"), [(0.3, "shift"), (1.5, "voyage")])
def test_without_positions_a_short_hop_between_overlapping_areas_is_a_shift(db, nm, kind):
    b = call(db, "UN:BBBBB", T0 - timedelta(hours=1), T0)
    a = call(db, "UN:AAAAA", T0 + timedelta(minutes=5), None)
    leg(db, b, a, T0, T0 + timedelta(minutes=5), nm)
    assert classify_pending(db) == {"hot": 0, "lake": 0}  # no Bronze at all
    (only,) = vessel_legs(db, MMSI)["legs"]
    assert only["kind"] == kind
    assert only["shift_decided_by"] == ("distance" if kind == "shift" else None)


def test_a_leg_back_to_the_same_port_is_a_round_trip_and_under_way_is_reported(db):
    a1 = call(db, "UN:AAAAA", T0 - timedelta(hours=5), T0 - timedelta(hours=4))
    a2 = call(db, "UN:AAAAA", T0, T0 + timedelta(hours=1))
    leg(db, a1, a2, T0 - timedelta(hours=4), T0, 20.0)
    result = vessel_legs(db, MMSI, navigation=("SEGOT", "817664"))
    assert result["legs"][0]["kind"] == "round_trip"
    assert result["legs"][0]["elapsed_s"] == 4 * 3600
    assert result["under_way"] == {
        "from": {"port_id": "UN:AAAAA", "unlocode": "AAAAA", "name": "Alpha", "country_code": "FI"},
        "from_original": None, "departed": "2026-12-14T13:00:00Z",
        "destination_declared": "SEGOT", "eta_declared": "12-15 08:00",
    }  # fmt: skip


def test_legs_older_than_the_hot_buffer_are_read_from_recorded_lake_hours(db, tmp_path):
    three_calls(db, hop_north_m=2500)
    hour = T0.replace(minute=0)
    path = tmp_path / "hour.parquet"
    db.execute(f"COPY (SELECT * FROM ais_positions) TO '{path}'")
    db.execute("DELETE FROM ais_positions")
    later = T0 + timedelta(hours=20)  # the hot buffer now starts after the legs
    db.execute("INSERT INTO ais_positions (mmsi, ts, latitude, longitude, source)"
               " VALUES (?, ?, 61.0, 24.0, 'digitraffic')", [MMSI, later])  # fmt: skip
    db.execute("INSERT INTO lake_watermarks (dataset, last_flushed_ts, last_flush_uri)"
               " VALUES ('ais_positions/dt=2026-12-14/hour=12', ?, ?)",
               [hour + timedelta(hours=1), str(path)])  # fmt: skip
    assert classify_pending(db)["lake"] == 1
    assert vessel_legs(db, MMSI)["legs"][1]["kind"] == "shift"


@pytest.mark.parametrize(("raw", "text"), [
    ("817664", "12-15 08:00"),  # Digitraffic, packed
    ('{"Month": 12, "Day": 16, "Hour": 12, "Minute": 0}', "12-16 12:00"),  # Open Waters
    ('{"Month": 0, "Day": 0, "Hour": 0, "Minute": 44}', None),  # not available
    (str(24 << 6 | 60), None),  # packed: month 0, hour 24, minute 60
    ("not an eta", None), (None, None),
])
def test_declared_etas_from_every_feed_read_the_same(raw, text):
    assert eta_text(raw) == text
